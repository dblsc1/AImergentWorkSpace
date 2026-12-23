"""auth.gate.v1.10 占位实现：真起进程、真发 HTTP，按契约逐条核对。"""

from __future__ import annotations

import http.client
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

STUB = Path(__file__).resolve().parents[1] / "stub" / "auth_stub.py"
PW = "correct-horse-1"


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _cli(env: dict, *args: str, password: str = PW) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(STUB), *args], input=password + "\n",
                          env={**os.environ, **env}, capture_output=True, text=True)


class Stub:
    def __init__(self, env: dict):
        self.port = _port()
        self.env = {**env, "AUTH_BIND": f"127.0.0.1:{self.port}", "AUTH_COOKIE_SECURE": "false",
                    "AUTH_SECRET": "s" * 32}
        self.proc = subprocess.Popen([sys.executable, str(STUB)], env={**os.environ, **self.env},
                                     stderr=subprocess.PIPE, text=True)
        for _ in range(100):
            try:
                if self.req("GET", "/api/auth/health")[0] == 200:
                    return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError(self.proc.stderr.read())

    def req(self, method, path, body=None, cookie="", headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Cookie": cookie, **(headers or {})} if cookie else dict(headers or {})
        if body is not None:
            h["Content-Type"] = "application/json"
            body = json.dumps(body)
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        # 同名响应头取第一条：开了团队功能时登录 / 登出回两条 Set-Cookie，会话那条在前
        return r.status, {k: v for k, v in reversed(r.getheaders())}, data

    def login(self, **body):
        status, h, _ = self.req("POST", "/api/auth/login", body)
        cookie = h.get("Set-Cookie", "").split(";")[0]
        return status, cookie

    def stop(self):
        self.proc.terminate()
        self.proc.wait(5)


@pytest.fixture
def users(tmp_path):
    env = {"AUTH_USERS_FILE": str(tmp_path / "users.json")}
    assert _cli(env, "adduser", "alice").returncode == 0
    assert _cli(env, "adduser", "bob", "--id", "u_local").returncode == 0
    return env


@pytest.fixture
def stub(users):
    s = Stub(users)
    yield s
    s.stop()


def test_refuses_to_start_without_any_login(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("AUTH_")}
    r = subprocess.run([sys.executable, str(STUB)], env=env, capture_output=True, text=True, timeout=10)
    assert r.returncode != 0 and "拒绝启动" in r.stderr
    # 账号文件设了但是空的：一样进不去，一样拒绝启动
    r = subprocess.run([sys.executable, str(STUB)], env={**env, "AUTH_USERS_FILE": str(tmp_path / "u.json")},
                       capture_output=True, text=True, timeout=10)
    assert r.returncode != 0 and "拒绝启动" in r.stderr


def test_account_login_verify_carries_tenant_and_me_shape(stub, users):
    alice = json.loads(Path(users["AUTH_USERS_FILE"]).read_text())["users"]["alice"]["id"]
    status, cookie = stub.login(username="Alice", password=PW)
    assert status == 204 and cookie
    status, h, body = stub.req("GET", "/api/auth/verify", cookie=cookie)
    assert (status, h.get("X-Nexus-Tenant"), body) == (204, alice, b"")
    status, _, body = stub.req("GET", "/api/auth/me", cookie=cookie)
    assert status == 200 and json.loads(body) == {"ok": True, "user": {"id": alice, "name": "alice"}}


def test_wrong_password_and_unknown_user_are_both_401(stub):
    assert stub.login(username="alice", password="nope-nope")[0] == 401
    assert stub.login(username="nobody", password=PW)[0] == 401
    assert stub.login(password=PW)[0] == 401  # 没开共享口令


def test_not_logged_in(stub):
    assert stub.req("GET", "/api/auth/verify")[0] == 401
    status, _, body = stub.req("GET", "/api/auth/me")
    assert status == 401 and json.loads(body)["ok"] is False


def test_forged_tenant_in_cookie_is_rejected(stub):
    _, cookie = stub.login(username="alice", password=PW)
    name, _, token = cookie.partition("=")
    ts, _, rest = token.partition(".")
    forged = f"{name}={ts}.u_local.{rest.rpartition('.')[2]}"
    assert stub.req("GET", "/api/auth/verify", cookie=forged)[0] == 401


def test_passwd_and_deluser_revoke_sessions(stub, users):
    _, a = stub.login(username="alice", password=PW)
    _, b = stub.login(username="bob", password=PW)
    assert _cli(users, "passwd", "alice", password="another-pass-2").returncode == 0
    assert _cli(users, "deluser", "bob").returncode == 0
    time.sleep(2.6)
    assert stub.req("GET", "/api/auth/verify", cookie=a)[0] == 401
    assert stub.req("GET", "/api/auth/verify", cookie=b)[0] == 401
    assert stub.login(username="alice", password="another-pass-2")[0] == 204


def test_shared_password_mode_gives_no_tenant(tmp_path):
    s = Stub({"AUTH_PASSWORD": PW})
    try:
        status, cookie = s.login(password=PW)
        assert status == 204
        status, h, _ = s.req("GET", "/api/auth/verify", cookie=cookie)
        assert status == 204 and "X-Nexus-Tenant" not in h
        assert json.loads(s.req("GET", "/api/auth/me", cookie=cookie)[2])["user"]["id"] == "u_local"
        health = json.loads(s.req("GET", "/api/auth/health")[2])
        assert health == {"status": "ok", "accounts": False, "sharedPassword": True, "anonymousReport": True}
    finally:
        s.stop()


def test_login_failures_are_rate_limited_per_forwarded_ip(stub):
    spoof = {"X-Forwarded-For": "1.2.3.4, 10.0.0.9"}  # 最后一个是网关看到的真对端
    for _ in range(10):
        status, _, _ = stub.req("POST", "/api/auth/login", {"username": "alice", "password": "x"}, headers=spoof)
        assert status == 401
    blocked = stub.req("POST", "/api/auth/login", {"username": "alice", "password": PW}, headers=spoof)
    assert blocked[0] == 429 and blocked[1].get("Retry-After")
    other = {"X-Forwarded-For": "1.2.3.4, 10.0.0.10"}  # 换真对端才算另一个 IP
    assert stub.req("POST", "/api/auth/login", {"username": "alice", "password": PW}, headers=other)[0] == 204


def test_users_file_is_private_and_holds_no_plaintext(users):
    p = Path(users["AUTH_USERS_FILE"])
    assert p.stat().st_mode & 0o077 == 0
    assert PW not in p.read_text()


def test_cli_rejects_bad_names_short_passwords_and_duplicate_ids(users):
    assert _cli(users, "adduser", "Bad Name").returncode != 0
    assert _cli(users, "adduser", "carol", password="short").returncode != 0
    assert _cli(users, "adduser", "dave", "--id", "u_local").returncode != 0
    assert _cli(users, "adduser", "alice").returncode != 0


def test_concurrent_account_commands_do_not_lose_updates(users):
    """账号命令读—改—写持锁：并发 adduser 一个都不能丢（Codex 审核）。"""
    names = [f"user{i}" for i in range(8)]
    procs = [subprocess.Popen([sys.executable, str(STUB), "adduser", n], stdin=subprocess.PIPE,
                              env={**os.environ, **users}, text=True, stdout=subprocess.DEVNULL)
             for n in names]
    for p in procs:  # 先把密码全喂进去，让它们真的同时跑到读—改—写
        p.stdin.write(PW + "\n")
        p.stdin.close()
    for p in procs:
        p.wait(30)
    listed = _cli(users, "users").stdout
    assert all(n in listed for n in names), listed


def test_cookie_path_follows_base_path(tmp_path):
    s = Stub({"AUTH_PASSWORD": PW, "AUTH_BASE_PATH": "/Cockpit/"})
    try:
        _, h, _ = s.req("POST", "/api/auth/login", {"password": PW})
        assert "Path=/Cockpit/;" in h["Set-Cookie"]
    finally:
        s.stop()
    env = {**os.environ, "AUTH_PASSWORD": PW, "AUTH_BASE_PATH": "Cockpit"}
    r = subprocess.run([sys.executable, str(STUB)], env=env, capture_output=True, text=True, timeout=10)
    assert r.returncode != 0 and "AUTH_BASE_PATH" in r.stderr


# ── 设备令牌（v1.2）────────────────────────────────────────────────

SECRET_ENV = {"AUTH_SECRET": "s" * 32}  # 与 Stub 同一把密钥：命令行签的令牌服务端才认
API = {"X-Original-URI": "/api/core/views/tree"}


def _bearer(token: str, uri: str | None = "/api/core/views/tree") -> dict:
    h = {"Authorization": f"Bearer {token}"}
    if uri is not None:
        h["X-Original-URI"] = uri
    return h


def _token_cli(env: dict, *args: str) -> str:
    r = _cli({**env, **SECRET_ENV}, "token", *args)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _http_token(stub, cookie: str, body: dict | None = None):
    status, _, data = stub.req("POST", "/api/auth/tokens", body if body is not None else {}, cookie=cookie)
    return status, (json.loads(data) if data else None)


def test_bearer_opens_api_with_tenant_but_never_pages(stub, users):
    alice = json.loads(Path(users["AUTH_USERS_FILE"]).read_text())["users"]["alice"]["id"]
    tok = _token_cli(users, "alice")
    time.sleep(2.6)  # 第一个令牌顺带建出令牌文件，服务端 RELOAD_EVERY 内读到
    status, h, body = stub.req("GET", "/api/auth/verify", headers=_bearer(tok))
    assert (status, h.get("X-Nexus-Tenant"), body) == (204, alice, b"")
    for uri in ("/hive/", "/login/", "/api/auth/me", "/api/core/%2e%2e/hive/", "/api/core/../hive/",
                "/api/core/..%2Fhive/", "/api/core/%2e%2e/%2E%2E/hive/", "/api/corex/", None):
        assert stub.req("GET", "/api/auth/verify", headers=_bearer(tok, uri))[0] == 401, uri
    assert stub.req("GET", "/api/auth/verify", headers=_bearer(tok, "/api/core/x?y=../../hive"))[0] == 204


def test_bearer_opens_mcp_but_not_agent(stub, users):
    """v1.3：令牌也认只读的 <前缀>api/mcp/；api/agent/（聊天后端）与形似的前缀照旧 401。"""
    tok = _token_cli(users, "alice")
    time.sleep(2.6)
    for uri in ("/api/mcp/", "/api/mcp/?x=1"):
        assert stub.req("GET", "/api/auth/verify", headers=_bearer(tok, uri))[0] == 204, uri
    for uri in ("/api/agent/", "/api/agent/sessions", "/api/mcp", "/api/mcpx/", "/api/mcp/%2e%2e/%2e%2e/hive/",
                "/api/mcp/../agent/", "/api/mcp/..%2F..%2Fhive/", "/api/mcp/%5c..%5chive/"):
        assert stub.req("GET", "/api/auth/verify", headers=_bearer(tok, uri))[0] == 401, uri


def test_bearer_follows_base_path(tmp_path):
    env = {"AUTH_PASSWORD": PW, "AUTH_BASE_PATH": "/Cockpit/", "AUTH_TOKENS_FILE": str(tmp_path / "t.json")}
    tok = _token_cli(env)
    s = Stub(env)
    try:
        assert s.req("GET", "/api/auth/verify", headers=_bearer(tok, "/Cockpit/api/core/views/tree"))[0] == 204
        assert s.req("GET", "/api/auth/verify", headers=_bearer(tok, "/api/core/views/tree"))[0] == 401
        assert s.req("GET", "/api/auth/verify", headers=_bearer(tok, "/Cockpit/api/mcp/"))[0] == 204
        assert s.req("GET", "/api/auth/verify", headers=_bearer(tok, "/api/mcp/"))[0] == 401
    finally:
        s.stop()


def test_token_and_cookie_domains_are_separate(stub, users):
    tok = _token_cli(users, "alice")
    _, cookie = stub.login(username="alice", password=PW)
    assert stub.req("GET", "/api/auth/verify", cookie=f"cockpit_session={tok}")[0] == 401
    assert stub.req("GET", "/api/auth/verify", headers=_bearer(cookie.partition("=")[2]))[0] == 401
    # 带了 Bearer 就只看令牌，不回落到 cookie
    assert stub.req("GET", "/api/auth/verify", cookie=cookie, headers=_bearer("garbage"))[0] == 401


def test_garbage_and_huge_authorization_is_401(stub):
    for auth in ("Bearer", "Bearer ", "Bearer hct1", "Bearer hct1....", "Bearer hct1.x.y.z.w",
                 "bearer hct1.1.0..deadbeef", "Bearer " + "é" * 50, "Bearer " + "a." * 8000):
        assert stub.req("GET", "/api/auth/verify", headers={**API, "Authorization": auth})[0] == 401, auth[:30]


def test_http_issue_and_revoke(stub, users):
    _, cookie = stub.login(username="alice", password=PW)
    status, body = _http_token(stub, cookie, {"label": "laptop"})
    assert status == 201 and {"token", "tenant", "expiresAt"} <= set(body) and body["tenant"].startswith("u_")
    assert (body["scope"], body["name"]) == ("write", "laptop") and "revoked" not in body  # v1.4：缺省 write，label 存成 name
    old = body["token"]
    assert stub.req("GET", "/api/auth/verify", headers=_bearer(old))[0] == 204
    assert stub.req("POST", "/api/auth/tokens/revoke", {}, cookie=cookie)[0] == 204
    assert stub.req("GET", "/api/auth/verify", headers=_bearer(old))[0] == 401
    status, body = _http_token(stub, cookie)
    assert status == 201 and stub.req("GET", "/api/auth/verify", headers=_bearer(body["token"]))[0] == 204
    # 别人的令牌不受影响
    _, bob = stub.login(username="bob", password=PW)
    bob_tok = _http_token(stub, bob)[1]["token"]
    stub.req("POST", "/api/auth/tokens/revoke", {}, cookie=cookie)
    assert stub.req("GET", "/api/auth/verify", headers=_bearer(bob_tok))[0] == 204
    assert os.stat(stub.env["AUTH_USERS_FILE"].replace("users.json", "tokens.json")).st_mode & 0o077 == 0


def test_http_endpoints_need_cookie_json_and_small_body(stub, users):
    tok = _token_cli(users, "alice")
    assert _http_token(stub, "")[0] == 401
    assert stub.req("POST", "/api/auth/tokens", {}, headers={"Authorization": f"Bearer {tok}"})[0] == 401
    assert stub.req("POST", "/api/auth/tokens/revoke", {}, headers={"Authorization": f"Bearer {tok}"})[0] == 401
    _, cookie = stub.login(username="alice", password=PW)
    assert _http_token(stub, cookie, {"label": "x" * 65})[0] == 400
    assert stub.req("POST", "/api/auth/tokens", None, cookie=cookie)[0] == 415  # 没有 JSON 类型
    # 拒收请求体必须断连（安全约定 5）：读到 EOF 而不是挂住等下一个请求
    with socket.create_connection(("127.0.0.1", stub.port), timeout=10) as sock:
        sock.sendall(f"POST /api/auth/tokens HTTP/1.1\r\nHost: x\r\nCookie: {cookie}\r\n"
                     "Content-Type: application/json\r\nContent-Length: 9000\r\n\r\n".encode())  # 只报长度不发体
        got = b""
        while chunk := sock.recv(65536):
            got += chunk
    assert got.startswith(b"HTTP/1.1 413")


def test_cli_revoke_and_passwd_kill_tokens(stub, users):
    old = _token_cli(users, "alice")
    assert _cli(users, "revoke", "alice").returncode == 0
    new = _token_cli(users, "alice")
    time.sleep(2.6)
    assert stub.req("GET", "/api/auth/verify", headers=_bearer(old))[0] == 401
    assert stub.req("GET", "/api/auth/verify", headers=_bearer(new))[0] == 204
    assert _cli(users, "passwd", "alice", password="another-pass-2").returncode == 0
    time.sleep(2.6)
    assert stub.req("GET", "/api/auth/verify", headers=_bearer(new))[0] == 401


def test_expired_token_is_401(tmp_path):
    env = {"AUTH_PASSWORD": PW, "AUTH_TOKENS_FILE": str(tmp_path / "t.json"), "AUTH_TOKEN_DAYS": "0"}
    tok = _token_cli(env)
    s = Stub(env)
    try:
        time.sleep(1.1)
        assert s.req("GET", "/api/auth/verify", headers=_bearer(tok))[0] == 401
    finally:
        s.stop()


def test_shared_password_token_dies_without_password(tmp_path):
    env = {"AUTH_PASSWORD": PW, "AUTH_TOKENS_FILE": str(tmp_path / "t.json")}
    tok = _token_cli(env)
    s = Stub(env)
    try:
        status, h, _ = s.req("GET", "/api/auth/verify", headers=_bearer(tok))
        assert status == 204 and "X-Nexus-Tenant" not in h
        _, cookie = s.login(password=PW)
        assert _http_token(s, cookie)[1]["tenant"] == "u_local"
    finally:
        s.stop()
    users = {"AUTH_USERS_FILE": str(tmp_path / "u.json"), "AUTH_TOKENS_FILE": env["AUTH_TOKENS_FILE"]}
    assert _cli(users, "adduser", "alice").returncode == 0
    s = Stub(users)  # 同一把密钥，只是关了共享口令
    try:
        assert s.req("GET", "/api/auth/verify", headers=_bearer(tok))[0] == 401
    finally:
        s.stop()


def test_cli_refuses_tokens_without_secret_or_identity(users):
    env = {k: v for k, v in os.environ.items() if k != "AUTH_SECRET"}
    r = subprocess.run([sys.executable, str(STUB), "token", "alice"], env={**env, **users},
                       capture_output=True, text=True)
    assert r.returncode != 0 and "AUTH_SECRET" in r.stderr and not r.stdout
    assert _cli({**users, **SECRET_ENV}, "token", "nobody").returncode != 0
    assert _cli({**users, **SECRET_ENV}, "token").returncode != 0  # 没开共享口令


def test_http_refuses_tokens_without_secret(users):
    s = Stub(users)
    s.proc.terminate(); s.proc.wait(5)
    env = {k: v for k, v in s.env.items() if k != "AUTH_SECRET"}
    s.proc = subprocess.Popen([sys.executable, str(STUB)], env={**{k: v for k, v in os.environ.items()
                              if k != "AUTH_SECRET"}, **env}, stderr=subprocess.PIPE, text=True)
    try:
        for _ in range(100):
            try:
                s.req("GET", "/api/auth/health")
                break
            except OSError:
                time.sleep(0.05)
        _, cookie = s.login(username="alice", password=PW)
        status, body = _http_token(s, cookie)
        assert status == 503 and body["error"] == "tokens_disabled"
    finally:
        s.stop()


def test_revocation_fails_closed(tmp_path):
    """删掉令牌文件不能让吊销过的令牌复活；启动时令牌文件坏着 = 令牌一律 401（Codex 审核）。"""

    tfile = tmp_path / "t.json"
    env = {"AUTH_PASSWORD": PW, "AUTH_TOKENS_FILE": str(tfile)}
    old = _token_cli(env)
    assert _cli({**env, **SECRET_ENV}, "revoke").returncode == 0
    s = Stub(env)
    try:
        assert s.req("GET", "/api/auth/verify", headers=_bearer(old))[0] == 401
        valid = _token_cli(env)
        time.sleep(2.6)
        assert s.req("GET", "/api/auth/verify", headers=_bearer(valid))[0] == 204
        tfile.unlink()  # 删文件 = 这一代全部作废，而不是吊销记录清零、旧令牌复活
        time.sleep(2.6)
        assert s.req("GET", "/api/auth/verify", headers=_bearer(valid))[0] == 401
        assert s.req("GET", "/api/auth/verify", headers=_bearer(old))[0] == 401
        _, cookie = s.login(password=PW)
        fresh = _http_token(s, cookie)[1]["token"]  # 重建一代，新令牌立即可用
        assert s.req("GET", "/api/auth/verify", headers=_bearer(fresh))[0] == 204
        assert s.req("GET", "/api/auth/verify", headers=_bearer(old))[0] == 401
    finally:
        s.stop()
    s = Stub(env)
    try:
        cookie = s.login(password=PW)[1]
        revoked = _http_token(s, cookie)[1]["token"]
        assert s.req("POST", "/api/auth/tokens/revoke", {}, cookie=cookie)[0] == 204  # 本进程立即生效
        gen = json.loads(tfile.read_text())["gen"]
        tfile.write_text(json.dumps({"gen": gen}))  # 半坏（同一代、缺 epochs）：不能当"没吊销过"
        time.sleep(2.6)
        assert s.req("GET", "/api/auth/verify", headers=_bearer(revoked))[0] == 401
    finally:
        s.stop()
    s = Stub(env)  # 带着半坏的文件重启：一样拒绝
    try:
        assert s.req("GET", "/api/auth/verify", headers=_bearer(revoked))[0] == 401
    finally:
        s.stop()
    tfile.write_text("{坏的")
    s = Stub(env)
    try:
        assert s.req("GET", "/api/auth/verify", headers=_bearer(old))[0] == 401
        _, cookie = s.login(password=PW)  # cookie 登录不受影响
        assert s.req("GET", "/api/auth/verify", cookie=cookie)[0] == 204
    finally:
        s.stop()


def test_changing_shared_password_kills_shared_tokens(tmp_path):
    env = {"AUTH_PASSWORD": PW, "AUTH_TOKENS_FILE": str(tmp_path / "t.json")}
    tok = _token_cli(env)
    s = Stub({**env, "AUTH_PASSWORD": "a-new-shared-pw"})
    try:
        assert s.req("GET", "/api/auth/verify", headers=_bearer(tok))[0] == 401
    finally:
        s.stop()


def test_shared_password_with_absent_users_file_does_not_spam_log(tmp_path):
    # 发布版：只开共享口令、AUTH_USERS_FILE 指向还不存在的文件。以前后台线程每 2 秒
    # 报一次「读账号文件失败」（Windows 验收）。
    s = Stub({"AUTH_PASSWORD": PW, "AUTH_USERS_FILE": str(tmp_path / "users.json")})
    try:
        assert s.login(password=PW)[0] == 204
        time.sleep(4.5)  # 跨过两轮 RELOAD_EVERY
    finally:
        s.stop()
    assert "读账号文件失败" not in s.proc.stderr.read()


# ── v1.4：权限范围、匿名上报、单个吊销 ─────────────────────────────────────────────

import hashlib  # noqa: E402
import hmac  # noqa: E402
import importlib.util  # noqa: E402

START = "/api/core/agents/start"
REPORT_URIS = (START, "/api/core/agents/run_0123abcd/phase", "/api/core/agents/run_0123abcd/stop",
               "/api/core/agents/run_0123abcd/heartbeat", "/api/core/agents/run_0123abcd/usage",   # usage：v1.5
               START + "?x=1&y=../../hive")


def _v(stub, method, uri, token=None, cookie="", extra=None):
    """像网关那样问 verify：原始方法与 URI 放在 X-Original-* 里。返回 (状态码, 响应头)。"""
    h = {"X-Original-Method": method, "X-Original-URI": uri, **(extra or {})}
    if token is not None:
        h["Authorization"] = f"Bearer {token}"
    status, headers, body = stub.req("GET", "/api/auth/verify", cookie=cookie, headers=h)
    assert body == b""  # 不变量 1
    return status, headers


def _mint(stub, cookie, scope=None, name=None):
    body = {k: v for k, v in (("scope", scope), ("name", name)) if v is not None}
    status, data = _http_token(stub, cookie, body)
    assert status == 201, data
    return data


@pytest.fixture
def single(tmp_path):
    """单人模式：只开共享口令。"""
    s = Stub({"AUTH_PASSWORD": PW, "AUTH_TOKENS_FILE": str(tmp_path / "t.json")})
    yield s
    s.stop()


def test_scope_matrix(stub, users):
    """契约「放行表」：三种范围各能过哪些「方法 + 路径」，过的时候回什么范围头。"""
    alice = json.loads(Path(users["AUTH_USERS_FILE"]).read_text())["users"]["alice"]["id"]
    _, cookie = stub.login(username="alice", password=PW)
    tok = {sc: _mint(stub, cookie, sc)["token"] for sc in ("report", "read", "write")}
    assert all(t.startswith("hct2.") for t in tok.values())
    for sc, t in tok.items():
        for uri in REPORT_URIS:  # 上报面：三种都行
            status, h = _v(stub, "POST", uri, t)
            assert (status, h.get("X-Nexus-Scope"), h.get("X-Nexus-Tenant")) == (204, sc, alice), (sc, uri)
            assert "X-Nexus-Anonymous" not in h
    cases = [  # (方法, 路径, report, read, write)
        ("GET", "/api/core/views/tree", 403, 204, 204),
        ("GET", "/api/core/views/lanes?date=2026-10-09", 403, 204, 204),
        ("GET", "/api/core/events", 403, 204, 204),
        ("GET", START, 403, 204, 204),                       # 上报端点的 GET 不是上报
        ("POST", "/api/core/events", 403, 403, 204),         # 上传事件
        ("POST", "/api/core/activity/presence", 403, 403, 204),
        ("POST", "/api/core/timer/start", 403, 403, 204),
        ("PUT", "/api/core/detector/settings", 403, 403, 204),
        ("DELETE", "/api/core/views/tree", 403, 403, 204),
        ("HEAD", "/api/core/views/tree", 403, 403, 204),
        ("OPTIONS", START, 403, 403, 204),
        ("get", "/api/core/views/tree", 403, 403, 204),      # 方法大小写：不在表里
        ("POST", "/api/mcp/", 403, 204, 204),                # MCP：report 整个不行
        ("GET", "/api/mcp/", 403, 403, 204),
        ("DELETE", "/api/mcp/", 403, 403, 204),
    ]
    for method, uri, *want in cases:
        for sc, expected in zip(("report", "read", "write"), want):
            assert _v(stub, method, uri, tok[sc])[0] == expected, (sc, method, uri)
    # 页面、api/auth、api/agent：任何范围都是 401（令牌只开接口，v1.2）
    for uri in ("/hive/", "/api/auth/tokens", "/api/agent/x", "/"):
        for t in tok.values():
            assert _v(stub, "POST", uri, t)[0] == 401 and _v(stub, "GET", uri, t)[0] == 401
    # 人的会话：不带范围头，哪儿都行
    status, h = _v(stub, "DELETE", "/hive/", cookie=cookie)
    assert status == 204 and "X-Nexus-Scope" not in h and "X-Nexus-Anonymous" not in h


def test_streaming_and_upgrade_requests_get_no_extra_reach(stub, users):
    """SSE / WebSocket 形的请求（Accept: text/event-stream、Upgrade: websocket）在门里与普通 GET 同一张表：
    report / 匿名读不到任何 GET（SSE 就是 GET），聊天后端（api/agent/，SSE）任何令牌都是 401；
    Upgrade / Connection 头不改变判定（nginx 也不透传它们，见 tools/test_install.py）。"""
    _, cookie = stub.login(username="alice", password=PW)
    report, read = _mint(stub, cookie, "report")["token"], _mint(stub, cookie, "read")["token"]
    live = {"Accept": "text/event-stream", "Upgrade": "websocket", "Connection": "Upgrade"}
    for uri in ("/api/core/views/lanes", "/api/core/events/stream", "/api/core/ws"):
        assert _v(stub, "GET", uri, report, extra=live)[0] == 403, uri
        assert _v(stub, "GET", uri, None, extra=live)[0] == 401, uri       # 匿名（这里是多账号，本来就没有）
        assert _v(stub, "GET", uri, read, extra=live)[0] == _v(stub, "GET", uri, read)[0] == 204  # read 本来就能 GET
    for uri in ("/api/agent/chat", "/api/agent/chat/stream", "/api/agent/ws", "/api/agent/"):
        for t in (report, read):
            assert _v(stub, "GET", uri, t, extra=live)[0] == 401, uri
            assert _v(stub, "POST", uri, t, extra=live)[0] == 401, uri


def test_anonymous_gets_no_stream_or_agent_chat(single):
    live = {"Accept": "text/event-stream", "Upgrade": "websocket", "Connection": "Upgrade"}
    for uri in ("/api/core/views/lanes", "/api/agent/chat", "/api/agent/chat/stream", "/api/mcp/"):
        assert _v(single, "GET", uri, extra=live)[0] == 401, uri


def test_allow_table_cannot_be_bypassed(stub, users):
    """上报面按原样字节全匹配：编码、双斜杠、结尾斜杠、大小写、点段、方法覆盖头，全都不在表里。"""
    _, cookie = stub.login(username="alice", password=PW)
    report, read = _mint(stub, cookie, "report")["token"], _mint(stub, cookie, "read")["token"]
    bad = [
        START + "/", "/api/core/agents//start", "//api/core/agents/start", "/api/core//agents/start",
        "/api/core/agents/start/.", "/api/core/agents/./start", "/api/core/agents/x/../start",
        "/api/core/agents/%73tart", "/api/core/agents%2Fstart", "/api/core/agents/start%2F",
        "/api/core/agents/start%3F", "/api/core/agents/start%00", "/api/core/agents/start;x=1",
        "/api/core/agents/Start", "/API/core/agents/start", "/api/core/Agents/start",
        "/api/core/agents/run_1/phase/", "/api/core/agents/run_1/Phase", "/api/core/agents/run_1/stop/extra",
        "/api/core/agents/run_1/cancel", "/api/core/agents/run%201/stop", "/api/core/agents/a.b/stop",
        "/api/core/agents/" + "r" * 65 + "/stop", "/api/core/agents//stop", "/api/core/agents/run_1//stop",
        "/api/core/agents/start#x", "/api/core/agents/start\\", "/api/core/timer/start",
        "/api/core/agents/..%2ftimer/start", "/api/core/agents/%2e%2e/timer/start",
        "/Cockpit/api/core/agents/start", "/api/corex/agents/start", "http://x/api/core/agents/start",
    ]
    for uri in bad:
        for t in (report, None):  # report 令牌与（多账号下的）匿名都过不了
            assert _v(stub, "POST", uri, t)[0] in (401, 403), uri
        assert _v(stub, "POST", uri, report)[0] != 204, uri
        assert _v(stub, "POST", uri, read)[0] != 204, uri  # read 也没有别的 POST
    # read 的 GET 沿用 v1.2 的判法：点段 / 编码的点段 / 反斜杠出不了 api/core
    for uri in ("/api/core/%2e%2e/hive/", "/api/core/../hive/", "/api/core/..%2Fhive/", "/api/mcp/..%2f..%2fhive/",
                "/api/core/%5c..%5chive/"):
        assert _v(stub, "GET", uri, read)[0] == 401, uri
    # 方法只认 X-Original-Method：覆盖头不读，缺了头就什么都过不了
    for name in ("X-HTTP-Method-Override", "X-Method-Override", "X-HTTP-Method"):
        assert _v(stub, "POST", "/api/core/events", read, extra={name: "GET"})[0] == 403
        assert _v(stub, "GET", START, report, extra={name: "POST"})[0] == 403
    for t in (report, read):
        status, _, _ = stub.req("GET", "/api/auth/verify", headers=_bearer(t, START))  # 老网关：没有 X-Original-Method
        assert status == 403
    # verify 自己的请求方法不算数（子请求永远是 GET）
    assert _v(stub, "POST", "/api/core/views/tree", read)[0] == 403


def test_forged_or_edited_tokens_are_rejected(stub, users):
    """范围、令牌 id、到期、租户都在签名里：改任何一段都是 401。"""
    _, cookie = stub.login(username="alice", password=PW)
    minted = _mint(stub, cookie, "report")
    tok = minted["token"]
    prefix, issued, exp, epoch, scope, jti, rest = tok.split(".", 6)
    tenant, sig = rest.rsplit(".", 1)
    assert (prefix, scope, jti) == ("hct2", "report", minted["id"])
    other = _mint(stub, cookie, "write")
    o = other["token"].split(".")
    forged = [
        ".".join([prefix, issued, exp, epoch, "write", jti, tenant, sig]),          # 改范围
        ".".join([prefix, issued, exp, epoch, "read", jti, tenant, sig]),
        ".".join([prefix, issued, exp, epoch, "admin", jti, tenant, sig]),
        ".".join([prefix, issued, exp, epoch, "", jti, tenant, sig]),
        ".".join([prefix, issued, str(int(exp) + 9), epoch, scope, jti, tenant, sig]),  # 延期
        ".".join([prefix, issued, exp, epoch, scope, other["id"], tenant, sig]),      # 换成另一个有效令牌的 id
        ".".join([prefix, issued, exp, epoch, scope, jti, "u_local", sig]),           # 换租户
        ".".join([prefix, issued, exp, epoch, "write", jti, tenant, o[-1]]),          # 拼别的令牌的签名
        ".".join([prefix, issued, exp, epoch, scope, jti, tenant, sig[:-1] + ("0" if sig[-1] != "0" else "1")]),
        ".".join([prefix, issued, exp, epoch, scope, jti, tenant, ""]),
        ".".join([prefix, issued, exp, epoch, scope, jti, tenant]),
        tok + ".", tok[:-8], "hct3" + tok[4:], "hct1" + tok[4:],
        ".".join(["hct1", issued, epoch, tenant, sig]),                                # 把各段挪进 hct1 的外壳
        ".".join(["hct1", issued, epoch, f"write.{jti}.{tenant}", sig]),
    ]
    for f in forged:
        for method, uri in (("POST", START), ("GET", "/api/core/views/tree")):
            assert _v(stub, method, uri, f)[0] == 401, f[:40]
    assert _v(stub, "POST", START, tok)[0] == 204  # 原样的那个照常


def test_hct1_tokens_keep_working_as_write(tmp_path):
    """老格式照常可用 = write；hct1 与 hct2 的签名域不同，互相冒充不了。"""
    tfile = tmp_path / "t.json"
    env = {"AUTH_PASSWORD": PW, "AUTH_TOKENS_FILE": str(tfile)}
    s = Stub(env)
    try:
        _, cookie = s.login(password=PW)
        new = _mint(s, cookie, "report")["token"]  # 顺带把令牌文件建出来
        gen = json.loads(tfile.read_text())["gen"]
        sess = hashlib.sha256(f"shared|{PW}".encode()).hexdigest()
        sign = lambda domain, payload: hmac.new(("s" * 32).encode(), f"{domain}|{payload}|{sess}|{gen}".encode(),  # noqa: E731
                                                hashlib.sha256).hexdigest()
        payload = f"hct1.{int(time.time())}.0."
        old = f"{payload}.{sign('device', payload)}"
        status, h = _v(s, "POST", "/api/core/events", old)
        assert (status, h.get("X-Nexus-Scope")) == (204, "write") and "X-Nexus-Tenant" not in h
        assert s.req("GET", "/api/auth/verify", headers=_bearer(old))[0] == 204  # 老网关（不转方法）也行
        # 用 hct1 的签名域签一个 hct2 形状的载荷（或反过来）：不认
        p2 = new.rsplit(".", 1)[0].replace(".report.", ".write.")
        assert _v(s, "POST", "/api/core/events", f"{p2}.{sign('device', p2)}")[0] == 401
        assert _v(s, "POST", "/api/core/events", f"{payload}.{sign('device2', payload)}")[0] == 401
        # hct1 列不出来、也没有 id
        tokens = json.loads(s.req("GET", "/api/auth/tokens", cookie=cookie)[2])["tokens"]
        assert [t["scope"] for t in tokens] == ["report"]
        # 整个身份吊销照样作废 hct1
        assert s.req("POST", "/api/auth/tokens/revoke", {}, cookie=cookie)[0] == 204
        assert _v(s, "POST", "/api/core/events", old)[0] == 401
    finally:
        s.stop()


def test_client_supplied_headers_do_not_reach_the_decision(stub, users):
    """客户端自己写的范围 / 匿名 / 租户头：verify 一个都不读。"""
    _, cookie = stub.login(username="alice", password=PW)
    report = _mint(stub, cookie, "report")["token"]
    lies = {"X-Nexus-Scope": "write", "X-Nexus-Anonymous": "1", "X-Nexus-Tenant": "u_local"}
    status, h = _v(stub, "GET", "/api/core/views/tree", report, extra=lies)
    assert status == 403
    status, h = _v(stub, "POST", START, report, extra=lies)
    assert status == 204 and h["X-Nexus-Scope"] == "report" and h["X-Nexus-Tenant"] != "u_local"
    assert "X-Nexus-Anonymous" not in h
    assert _v(stub, "POST", START, extra=lies)[0] == 401  # 多账号下没有匿名，自称匿名也没用


def test_anonymous_can_only_report_in_single_user_mode(single):
    for uri in REPORT_URIS:
        status, h = _v(single, "POST", uri)
        assert status == 204, uri
        assert (h.get("X-Nexus-Scope"), h.get("X-Nexus-Anonymous")) == ("report", "1")
        assert "X-Nexus-Tenant" not in h  # = u_local
    # 读不到任何东西、写不了别的、开不了页面
    for method, uri in (("GET", START), ("GET", "/api/core/views/tree"), ("GET", "/api/core/views/lanes"),
                        ("GET", "/api/core/events"), ("POST", "/api/mcp/"), ("GET", "/api/mcp/"),
                        ("POST", "/api/core/events"), ("POST", "/api/core/activity/presence"),
                        ("POST", "/api/core/timer/start"), ("HEAD", START), ("OPTIONS", START), ("PUT", START),
                        ("GET", "/hive/"), ("GET", "/"), ("POST", "/api/agent/x"), ("GET", "/__cockpit/current"),
                        ("POST", START + "/"), ("POST", "/api/core/agents//start"), ("POST", "/api/core/agents/%73tart")):
        assert _v(single, method, uri)[0] == 401, (method, uri)
    assert single.req("GET", "/api/auth/verify")[0] == 401  # 老网关（不转方法 / URI）：没有匿名
    assert single.req("GET", "/api/auth/verify", headers={"X-Original-URI": START})[0] == 401
    assert _v(single, "POST", START, extra={"X-HTTP-Method-Override": "GET"})[0] == 204  # 覆盖头不读，照常是 POST
    assert _v(single, "GET", START, extra={"X-HTTP-Method-Override": "POST"})[0] == 401


def test_presented_bad_credentials_are_never_downgraded_to_anonymous(single):
    """出示了坏凭据 = 401，哪怕不带它本来能匿名上报。否则吊销一个令牌只是把它降成匿名。"""
    _, cookie = single.login(password=PW)
    tok = _mint(single, cookie, "report")
    assert _v(single, "POST", START, tok["token"])[0] == 204
    assert single.req("POST", "/api/auth/tokens/revoke", {"tokenId": tok["id"]}, cookie=cookie)[0] == 204
    assert _v(single, "POST", START, tok["token"])[0] == 401  # 吊销了的令牌：不是「那就当匿名」
    for auth in ("Bearer", "Bearer ", "Bearer garbage", "bearer x.y", "Bearer hct2.1.2.0.report.00.x", "Basic Zm9vOmJhcg==",
                 "Digest x", "x", "Bearer " + "a" * 5000):
        status, h, _ = single.req("GET", "/api/auth/verify", headers={
            "X-Original-Method": "POST", "X-Original-URI": START, "Authorization": auth})
        assert status == 401 and "X-Nexus-Anonymous" not in h, auth[:20]
    # 坏的会话 cookie 同理（过期的会话去登录页）
    for bad in ("cockpit_session=garbage", "cockpit_session=1.2.3", cookie + "x"):
        assert _v(single, "POST", START, cookie=bad)[0] == 401, bad
    # 不相干的 cookie 等于没带；空的会话 cookie、空的 Authorization 是出示了（空的）凭据 = 401
    assert _v(single, "POST", START, cookie="theme=dark")[0] == 204
    assert _v(single, "POST", START, cookie="cockpit_session=")[0] == 401
    assert _v(single, "POST", START, extra={"Authorization": ""})[0] == 401
    # 两个 Authorization 头：不猜看哪个
    c = http.client.HTTPConnection("127.0.0.1", single.port, timeout=10)
    c.putrequest("GET", "/api/auth/verify")
    for k, v in (("X-Original-Method", "POST"), ("X-Original-URI", START), ("Authorization", ""),
                 ("Authorization", "")):
        c.putheader(k, v)
    c.endheaders()
    assert c.getresponse().status == 401
    c.close()
    # 有效的人的会话照常，不被标成匿名
    status, h = _v(single, "POST", START, cookie=cookie)
    assert status == 204 and "X-Nexus-Anonymous" not in h and "X-Nexus-Scope" not in h


def test_anonymous_is_off_with_accounts_and_with_the_switch(stub, tmp_path, users):
    # 多账号：没有可归属的租户
    assert _v(stub, "POST", START)[0] == 401
    assert json.loads(stub.req("GET", "/api/auth/health")[2])["anonymousReport"] is False
    # 共享口令 + 账号同时开：同样不放
    mixed = Stub({**users, "AUTH_PASSWORD": PW})
    try:
        assert _v(mixed, "POST", START)[0] == 401
        assert json.loads(mixed.req("GET", "/api/auth/health")[2])["anonymousReport"] is False
    finally:
        mixed.stop()
    # 单人模式但开关关掉
    off = Stub({"AUTH_PASSWORD": PW, "AUTH_ANONYMOUS_REPORT": "false", "AUTH_TOKENS_FILE": str(tmp_path / "t.json")})
    try:
        assert _v(off, "POST", START)[0] == 401
        assert json.loads(off.req("GET", "/api/auth/health")[2])["anonymousReport"] is False
        _, cookie = off.login(password=PW)  # 令牌不受开关影响
        assert _v(off, "POST", START, _mint(off, cookie, "report")["token"])[0] == 204
    finally:
        off.stop()
    assert "匿名上报开着" not in off.proc.stderr.read()
    r = subprocess.run([sys.executable, str(STUB)], env={**os.environ, "AUTH_PASSWORD": PW, "AUTH_ANONYMOUS_REPORT": "maybe"},
                       capture_output=True, text=True, timeout=10)
    assert r.returncode != 0 and "AUTH_ANONYMOUS_REPORT" in r.stderr  # 看不懂的取值拒绝启动，不静默当开


def test_anonymous_follows_base_path(tmp_path):
    s = Stub({"AUTH_PASSWORD": PW, "AUTH_BASE_PATH": "/Cockpit/"})
    try:
        assert _v(s, "POST", "/Cockpit" + START)[0] == 204
        assert _v(s, "POST", START)[0] == 401
        assert _v(s, "POST", "/Cockpit/Cockpit" + START)[0] == 401
        assert _v(s, "POST", "/cockpit" + START)[0] == 401
        assert _v(s, "GET", "/Cockpit/api/core/views/tree")[0] == 401
    finally:
        s.stop()
    assert "匿名上报开着" in s.proc.stderr.read()  # 启动横幅照直说


def test_list_and_per_token_revoke(stub, users):
    _, alice = stub.login(username="alice", password=PW)
    _, bob = stub.login(username="bob", password=PW)
    a1, a2 = _mint(stub, alice, "report", "沙箱代理"), _mint(stub, alice, "read", "mcp")
    b1 = _mint(stub, bob, "write")
    status, _, data = stub.req("GET", "/api/auth/tokens", cookie=alice)
    listed = json.loads(data)["tokens"]
    assert status == 200 and [(t["id"], t["name"], t["scope"]) for t in listed] == [
        (a1["id"], "沙箱代理", "report"), (a2["id"], "mcp", "read")]
    assert all(set(t) == {"id", "name", "scope", "createdAt", "expiresAt"} for t in listed)
    # 列表、令牌文件里都没有令牌本身，也没有它的签名
    tfile = Path(users["AUTH_USERS_FILE"]).with_name("tokens.json").read_text()
    for minted in (a1, a2, b1):
        sig = minted["token"].rsplit(".", 1)[1]
        assert minted["token"] not in data.decode() and sig not in data.decode()
        assert minted["token"] not in tfile and sig not in tfile
    # 列表只认会话 cookie：设备令牌（哪怕 write）、没登录都看不到
    assert stub.req("GET", "/api/auth/tokens", headers={"Authorization": f"Bearer {a2['token']}"})[0] == 401
    assert stub.req("GET", "/api/auth/tokens")[0] == 401
    # 吊销别人的令牌：与「没有这个 id」同一个 404，且没生效
    for cookie, jti in ((bob, a1["id"]), (alice, "0000000000000000")):
        status, _, body = stub.req("POST", "/api/auth/tokens/revoke", {"tokenId": jti}, cookie=cookie)
        assert status == 404 and json.loads(body)["error"] == "no_such_token"
    assert _v(stub, "POST", START, a1["token"])[0] == 204
    # 给了 tokenId 就必须合格：null / 空串不会悄悄变成「吊销全部」
    for bad in ("", "xyz", 5, None, "AAAAAAAAAAAAAAAA", "00000000000000000", ["x"]):
        status, _, body = stub.req("POST", "/api/auth/tokens/revoke", {"tokenId": bad}, cookie=bob)
        assert status == 400 and json.loads(body)["error"] == "bad_token_id", bad
    assert _v(stub, "POST", "/api/core/events", b1["token"])[0] == 204
    # 吊销自己的一个：立即生效，另一个与别人的不受影响，列表里标出来
    assert stub.req("POST", "/api/auth/tokens/revoke", {"tokenId": a1["id"]}, cookie=alice)[0] == 204
    assert _v(stub, "POST", START, a1["token"])[0] == 401
    assert _v(stub, "GET", "/api/core/views/tree", a2["token"])[0] == 204
    assert _v(stub, "POST", "/api/core/events", b1["token"])[0] == 204
    assert stub.req("POST", "/api/auth/tokens/revoke", {"tokenId": a1["id"]}, cookie=alice)[0] == 404  # 记录已删
    listed = json.loads(stub.req("GET", "/api/auth/tokens", cookie=alice)[2])["tokens"]
    assert [t["id"] for t in listed] == [a2["id"]]  # 吊销的不再列出
    # 设备令牌换不出、也吊销不了令牌
    h = {"Authorization": f"Bearer {a2['token']}"}
    assert stub.req("POST", "/api/auth/tokens", {}, headers=h)[0] == 401
    assert stub.req("POST", "/api/auth/tokens/revoke", {"tokenId": a2["id"]}, headers=h)[0] == 401
    # 整个身份吊销：全部作废，记录清空；别人的还在
    assert stub.req("POST", "/api/auth/tokens/revoke", {}, cookie=alice)[0] == 204
    assert _v(stub, "GET", "/api/core/views/tree", a2["token"])[0] == 401
    assert json.loads(stub.req("GET", "/api/auth/tokens", cookie=alice)[2])["tokens"] == []
    assert _v(stub, "POST", "/api/core/events", b1["token"])[0] == 204


def test_mint_validation(stub, users):
    _, cookie = stub.login(username="alice", password=PW)
    for body, error in (({"scope": "admin"}, "bad_scope"), ({"scope": ""}, "bad_scope"), ({"scope": None}, "bad_scope"),
                        ({"scope": ["write"]}, "bad_scope"), ({"scope": "Write"}, "bad_scope"),
                        ({"name": "x" * 65}, "bad_label"), ({"name": 5}, "bad_label"),
                        ({"name": "a\nb"}, "bad_label"), ({"name": "a\x1b[31m"}, "bad_label"),
                        ({"name": "a\x7f"}, "bad_label")):
        status, data = _http_token(stub, cookie, body)
        assert status == 400 and data["error"] == error, body
    assert json.loads(stub.req("GET", "/api/auth/tokens", cookie=cookie)[2])["tokens"] == []  # 一个都没发出去
    assert _mint(stub, cookie)["scope"] == "write"  # 缺省 write：老脚本不用改
    assert _mint(stub, cookie, name="<b>名字</b>")["name"] == "<b>名字</b>"  # 原样存，转义是显示方的事


def test_token_table_is_bounded_and_expired_entries_are_pruned(tmp_path):
    tfile = tmp_path / "t.json"
    env = {"AUTH_PASSWORD": PW, "AUTH_TOKENS_FILE": str(tfile)}
    s = Stub(env)
    try:
        _, cookie = s.login(password=PW)
        first = _mint(s, cookie, "report")
        for _ in range(99):
            _mint(s, cookie, "report")
        status, data = _http_token(s, cookie, {"scope": "report"})
        assert status == 409 and data["error"] == "too_many_tokens"
        assert len(json.loads(tfile.read_text())["tokens"]) == 100
        r = _cli({**env, **SECRET_ENV}, "token")
        assert r.returncode != 0 and not r.stdout and "100" in r.stderr
        # 单个吊销 = 删记录，名额立即回来（面板与命令行都是这么劝人的）
        assert s.req("POST", "/api/auth/tokens/revoke", {"tokenId": first["id"]}, cookie=cookie)[0] == 204
        assert len(json.loads(tfile.read_text())["tokens"]) == 99
        assert _http_token(s, cookie, {})[0] == 201
        assert _http_token(s, cookie, {})[0] == 409
        assert s.req("POST", "/api/auth/tokens/revoke", {}, cookie=cookie)[0] == 204
        assert json.loads(tfile.read_text())["tokens"] == {}
        assert _http_token(s, cookie, {})[0] == 201
    finally:
        s.stop()
    # 到期的条目在下一次写文件时清掉，列表里也不出现
    tfile2 = tmp_path / "t2.json"
    env2 = {"AUTH_PASSWORD": PW, "AUTH_TOKENS_FILE": str(tfile2), "AUTH_TOKEN_DAYS": "0"}
    s = Stub(env2)
    try:
        _, cookie = s.login(password=PW)
        old = [_mint(s, cookie)["id"] for _ in range(5)]  # 有效期 0：一发出来就到期
        time.sleep(1.1)
        assert json.loads(s.req("GET", "/api/auth/tokens", cookie=cookie)[2])["tokens"] == []
        fresh = _mint(s, cookie)["id"]
        assert set(json.loads(tfile2.read_text())["tokens"]) == {fresh} and fresh not in old
    finally:
        s.stop()


def test_cli_scopes_list_and_revoke_token(stub, users):
    r = _cli({**users, **SECRET_ENV}, "token", "alice", "--scope", "report", "--name", "ci agent")
    assert r.returncode == 0 and r.stdout.startswith("hct2.") and ".report." in r.stdout
    tok = r.stdout.strip()
    assert tok not in r.stderr and tok.rsplit(".", 1)[1] not in r.stderr  # 令牌只在标准输出
    jti = tok.split(".")[5]
    assert jti in r.stderr and "report" in r.stderr
    write = _token_cli(users, "alice")  # 缺省 write
    assert ".write." in write
    time.sleep(2.6)
    assert _v(stub, "POST", START, tok)[0] == 204 and _v(stub, "GET", "/api/core/views/tree", tok)[0] == 403
    listing = _cli(users, "tokens", "alice")
    assert listing.returncode == 0 and f"{jti}\treport\t有效" in listing.stdout and "ci agent" in listing.stdout
    assert tok not in listing.stdout and tok.rsplit(".", 1)[1] not in listing.stdout
    assert _cli(users, "tokens", "bob").stdout == ""
    assert jti in _cli(users, "tokens").stdout  # 不给名字 = 全部身份
    assert _cli(users, "revoke-token", jti).returncode == 0
    time.sleep(2.6)
    assert _v(stub, "POST", START, tok)[0] == 401
    assert _v(stub, "POST", "/api/core/events", write)[0] == 204
    assert jti not in _cli(users, "tokens", "alice").stdout  # 吊销 = 删记录
    for args in (("revoke-token", "nope"), ("revoke-token",), ("revoke-token", "0000000000000000"),
                 ("token", "alice", "--scope", "admin"), ("token", "alice", "--scope"),
                 ("token", "alice", "--name", "x" * 65), ("token", "alice", "--name", "a\x1bb"),
                 ("revoke", "alice", "--scope", "read")):
        r = _cli({**users, **SECRET_ENV}, *args)
        assert r.returncode != 0 and not r.stdout, args


def test_tokens_never_reach_the_log(tmp_path):
    env = {"AUTH_PASSWORD": PW, "AUTH_TOKENS_FILE": str(tmp_path / "t.json")}
    s = Stub(env)
    secrets_seen = []
    try:
        _, cookie = s.login(password=PW)
        for scope in ("report", "read", "write"):
            tok = _mint(s, cookie, scope, "log-check")
            secrets_seen += [tok["token"], tok["token"].rsplit(".", 1)[1]]
            _v(s, "POST", START, tok["token"])
            _v(s, "GET", "/api/core/views/tree", tok["token"])
            s.req("POST", "/api/auth/tokens", {}, headers={"Authorization": f"Bearer {tok['token']}"})
            s.req("POST", "/api/auth/tokens/revoke", {"tokenId": tok["id"]}, cookie=cookie)
            _v(s, "POST", START, tok["token"])
        s.req("GET", "/api/auth/tokens", cookie=cookie)
        _v(s, "POST", START)
        secrets_seen.append(cookie.partition("=")[2])
    finally:
        s.stop()
    log = s.proc.stderr.read()
    assert "/api/auth/tokens" in log and "/api/auth/verify" not in log  # 别的端点照记，verify 不写日志
    for secret in secrets_seen:
        assert secret not in log


# ── 进程内：verify 不碰磁盘、不抛、比较是定时安全的、重读不漏 ────────────────────────


@pytest.fixture
def mod(tmp_path, monkeypatch):
    """把占位件当模块导入（配置在导入时读环境变量）。"""
    for k in [k for k in os.environ if k.startswith("AUTH_")]:
        monkeypatch.delenv(k)
    monkeypatch.setenv("AUTH_PASSWORD", PW)
    monkeypatch.setenv("AUTH_SECRET", "s" * 32)
    monkeypatch.setenv("AUTH_TOKENS_FILE", str(tmp_path / "t.json"))
    spec = importlib.util.spec_from_file_location("auth_stub_under_test", STUB)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.ACCOUNTS.refresh()  # main() 在开始服务前做的那次
    return m


def _headers(method="POST", uri=START, **extra):
    h = http.client.HTTPMessage()
    h["X-Original-Method"], h["X-Original-URI"] = method, uri
    for k, v in extra.items():
        h[k] = v
    return h


def test_verify_never_touches_the_disk(mod, monkeypatch):
    """不变量 2：令牌、范围、单个吊销、匿名——verify 的每条路径都只读内存。"""
    report, meta = mod.issue_device_token("", mod._shared_sess(), "report", "x")
    revoked, rmeta = mod.issue_device_token("", mod._shared_sess(), "write", "y")
    assert mod.revoke_token(rmeta["id"])
    mod.EPOCHS.refresh()
    cookie = f"{mod.COOKIE_NAME}={mod.issue_token()}"

    def boom(*_a, **_k):
        raise AssertionError("verify 碰了磁盘")

    import builtins  # noqa: PLC0415
    for target, name in ((builtins, "open"), (os, "open"), (os, "stat"), (os, "replace"), (os, "listdir"),
                         (os.path, "exists"), (os.path, "getsize"), (mod, "load_token_state"),
                         (mod, "token_state"), (mod, "load_users"), (mod, "_locked")):
        monkeypatch.setattr(target, name, boom)
    assert mod.verify_access(_headers(Authorization=f"Bearer {report}")) == (204, {"X-Nexus-Scope": "report"})
    assert mod.verify_access(_headers("GET", "/api/core/views/tree", Authorization=f"Bearer {report}")) == (403, {})
    assert mod.verify_access(_headers(Authorization=f"Bearer {revoked}")) == (401, {})
    assert mod.verify_access(_headers(Authorization="Bearer garbage")) == (401, {})
    assert mod.verify_access(_headers("GET", "/hive/", Cookie=cookie)) == (204, {})
    assert mod.verify_access(_headers()) == (204, {"X-Nexus-Scope": "report", "X-Nexus-Anonymous": "1"})
    assert mod.verify_access(_headers("GET")) == (401, {})


def test_verify_turns_any_internal_error_into_401(mod, monkeypatch):
    """不变量 3：里面哪一步抛了都是 401，不是 500。"""
    tok, _ = mod.issue_device_token("", mod._shared_sess(), "read")
    mod.EPOCHS.refresh()
    assert mod.verify_access(_headers("GET", "/api/core/x", Authorization=f"Bearer {tok}"))[0] == 204

    def boom(*_a, **_k):
        raise RuntimeError("内部错误")

    for name in ("scope_allows", "device_identity", "_api_area", "_report_uri", "token_tenant", "_cookie_value"):
        with monkeypatch.context() as m:
            m.setattr(mod, name, boom)
            for h in (_headers("GET", "/api/core/x", Authorization=f"Bearer {tok}"), _headers(),
                      _headers(Cookie="cockpit_session=1.x")):
                status, extra = mod.verify_access(h)
                assert status in (204, 401, 403) and (status == 204 or extra == {}), name
            assert mod.verify_access(_headers("GET", "/api/core/x", Authorization=f"Bearer {tok}"))[0] in (401, 204)
    # 令牌状态坏了（None / 形状不对）：令牌 401，别的不受影响
    for state in (None, ("gen",), ("gen", {}, None), "x"):
        mod.EPOCHS.state = state
        assert mod.verify_access(_headers("GET", "/api/core/x", Authorization=f"Bearer {tok}")) == (401, {})
        assert mod.verify_access(_headers())[0] == 204
    assert mod.verify_access(None) == (401, {})  # 连请求头对象都不对
    for weird in ("Bearer \x00", "Bearer " + "é" * 40, "Bearer hct2." + "." * 5000, "Bearer hct2.a.b.c.d.e.f.g"):
        assert mod.verify_access(_headers(Authorization=weird)) == (401, {})


def test_signatures_are_compared_in_constant_time(mod, monkeypatch):
    """签名不对的令牌（hct1、hct2）与会话 cookie 都经 hmac.compare_digest，不是 ==。"""
    tok, _ = mod.issue_device_token("", mod._shared_sess(), "report")
    mod.EPOCHS.refresh()
    calls = []
    real = hmac.compare_digest

    def spy(a, b):
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(mod.hmac, "compare_digest", spy)
    bad = tok[:-1] + ("0" if tok[-1] != "0" else "1")
    for candidate, n in ((bad, 1), (tok, 2), (f"hct1.{int(time.time())}.0..deadbeef", 3)):
        mod.verify_access(_headers(Authorization=f"Bearer {candidate}"))
        assert len(calls) == n
    mod.verify_access(_headers("GET", "/hive/", Cookie=f"{mod.COOKIE_NAME}=1.deadbeef"))
    assert len(calls) == 4
    # 范围不对 / 已吊销是在签名**之后**才看的：没有密钥的人分不出这些情形
    forged = tok.replace(".report.", ".write.")
    assert mod.device_identity(forged) is None and calls[-1][0] == forged.rsplit(".", 1)[1]


def test_reload_notices_a_second_write_in_the_same_timestamp_tick(mod):
    """吊销紧跟着发令牌、两次写落在同一个 mtime 刻度里：重读不能漏（否则吊销永远不生效）。"""
    tok, meta = mod.issue_device_token("", mod._shared_sess(), "write")
    mod.EPOCHS.refresh()
    before = os.stat(mod.TOKENS_FILE)
    assert mod.verify_access(_headers(Authorization=f"Bearer {tok}"))[0] == 204
    assert mod.revoke_token(meta["id"])
    os.utime(mod.TOKENS_FILE, ns=(before.st_atime_ns, before.st_mtime_ns))  # 把时间戳拨回上一次写的那一刻
    assert os.stat(mod.TOKENS_FILE).st_mtime_ns == before.st_mtime_ns
    mod.EPOCHS.refresh()
    assert mod.verify_access(_headers(Authorization=f"Bearer {tok}")) == (401, {})


def test_token_table_is_an_allowlist(mod):
    """记录被删（手改文件）= 吊销；记录的租户与令牌里的不一致 = 拒绝。吊销记录回滚不了范围。"""
    tok, meta = mod.issue_device_token("", mod._shared_sess(), "read")
    mod.EPOCHS.refresh()
    gen, epochs, tokens = mod.EPOCHS.state
    ok = _headers("GET", "/api/core/x", Authorization=f"Bearer {tok}")
    assert mod.verify_access(ok)[0] == 204
    mod.EPOCHS.state = (gen, epochs, {})
    assert mod.verify_access(ok) == (401, {})
    mod.EPOCHS.state = (gen, epochs, {meta["id"]: {**tokens[meta["id"]], "tenant": "u_other"}})
    assert mod.verify_access(ok) == (401, {})
    # 表里把范围改成 write 也没用：范围以令牌签名里的为准
    mod.EPOCHS.state = (gen, epochs, {meta["id"]: {**tokens[meta["id"]], "scope": "write"}})
    assert mod.verify_access(_headers("POST", "/api/core/events", Authorization=f"Bearer {tok}")) == (403, {})
    # 到期：看签名里的到期时刻
    assert mod.device_identity(tok, now=int(time.time()) + mod.TOKEN_TTL + 5) is None
    assert mod.device_identity(tok, now=int(time.time()) - 5) is None  # 还没签发



def test_token_table_has_a_global_bound_and_prunes_expired_entries(mod, monkeypatch):
    """全部身份合计有硬顶（每个身份各自 100 不够：身份数无界，含已删账号的残留）；到期的在下一次写时清掉。"""
    monkeypatch.setattr(mod, "MAX_TOKENS_TOTAL", 5)
    metas = [mod.issue_device_token(f"u_{i}", "s", "report")[1] for i in range(5)]  # 每个身份 1 个：各自的上限碰不到
    with pytest.raises(mod.TooManyTokens):
        mod.issue_device_token("u_9", "s", "report")
    assert len(mod.load_token_state()[2]) == 5
    assert mod.revoke_token(metas[0]["id"])  # 吊销腾出名额
    mod.issue_device_token("u_9", "s", "report")
    with pytest.raises(mod.TooManyTokens):
        mod.issue_device_token("u_10", "s", "report")
    # 到期的在下一次写时先清掉：有效期 0 的令牌发多少个都撑不满上限
    monkeypatch.setattr(mod, "MAX_TOKENS_TOTAL", 1)
    monkeypatch.setattr(mod, "TOKEN_TTL", 0)
    for i in range(3):
        mod.revoke_identity(f"u_{i}"), mod.revoke_identity("u_9")
    mod.revoke_identity("u_3"), mod.revoke_identity("u_4")
    assert mod.load_token_state()[2] == {}
    for i in range(4):
        mod.issue_device_token("x", "s", "report")
    assert len(mod.load_token_state()[2]) == 1


def test_revoked_token_record_is_removed_not_kept(mod):
    tok, meta = mod.issue_device_token("", mod._shared_sess(), "write")
    assert mod.revoke_token(meta["id"]) and not mod.revoke_token(meta["id"])
    assert meta["id"] not in mod.load_token_state()[2]
    assert "revoked" not in meta
    # 老文件里开发期写过的墓碑：读进来就丢
    gen, epochs, tokens = mod.load_token_state()
    tokens["0" * 16] = {"tenant": "", "name": "", "scope": "write", "createdAt": 1, "expiresAt": 2 ** 40, "revoked": True}
    Path(mod.TOKENS_FILE).write_text(json.dumps({"gen": gen, "epochs": epochs, "tokens": tokens}))
    assert "0" * 16 not in mod.load_token_state()[2]


def test_present_but_empty_credentials_are_401_not_anonymous(mod):
    """出示了就不降级：空的 cockpit_session、空 / 全空白的 Authorization 都是 401，不是「没带」。"""
    assert mod.verify_access(_headers())[0] == 204  # 对照：真没带 = 匿名上报
    assert mod.verify_access(_headers(Cookie="theme=dark; other=1"))[0] == 204  # 别的 cookie 不算出示
    for extra in ({"Cookie": f"{mod.COOKIE_NAME}="}, {"Cookie": f"a=1; {mod.COOKIE_NAME}=; b=2"},
                  {"Cookie": f"{mod.COOKIE_NAME}"}, {"Authorization": ""}, {"Authorization": "   "},
                  {"Authorization": " \t"}, {"Authorization": "Bearer"}, {"Authorization": "Basic"}):
        assert mod.verify_access(_headers(**extra)) == (401, {}), extra


def test_verify_writes_no_log_but_other_endpoints_do(mod, monkeypatch, capsys):
    """不变量 2：verify 不做同步日志 IO（200 / 401 / 403 / 内部错误→401 全部），别的端点照记。"""
    import threading  # noqa: PLC0415
    from http.server import ThreadingHTTPServer  # noqa: PLC0415

    report, _ = mod.issue_device_token("", mod._shared_sess(), "report")
    mod.EPOCHS.refresh()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), mod.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def get(path, headers):
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
        c.request("GET", path, headers=headers)
        r = c.getresponse()
        r.read()
        c.close()
        return r.status

    api = {"X-Original-Method": "POST", "X-Original-URI": START}
    try:
        capsys.readouterr()
        assert get("/api/auth/verify", {**api, "Authorization": f"Bearer {report}"}) == 204
        assert get("/api/auth/verify", {**api, "Authorization": "Bearer nope"}) == 401
        assert get("/api/auth/verify", {"X-Original-Method": "GET", "X-Original-URI": "/api/core/views/tree",
                                        "Authorization": f"Bearer {report}"}) == 403
        monkeypatch.setattr(mod, "_verify", lambda _h: 1 / 0)
        assert get("/api/auth/verify", api) == 401
        out = capsys.readouterr()
        assert out.err == "" and out.out == ""
        assert get("/api/auth/health", {}) == 200 and get("/nope", {}) == 404  # 对照：别的端点照记
        assert capsys.readouterr().err.count("[auth-stub]") == 2
    finally:
        srv.shutdown()
        srv.server_close()


# ── 账号 / 匿名的判定不许往宽的一边漂：任何不确定 = 匿名关（见 Accounts 的文档）──────────────


def _anon(mod) -> bool:
    return mod.verify_access(_headers())[0] == 204


def _health(mod):
    import threading  # noqa: PLC0415
    from http.server import ThreadingHTTPServer  # noqa: PLC0415

    srv = ThreadingHTTPServer(("127.0.0.1", 0), mod.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
        c.request("GET", "/api/auth/health")
        return c.getresponse().read()
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.fixture
def accts(mod, tmp_path, monkeypatch):
    f = tmp_path / "users.json"
    monkeypatch.setattr(mod, "USERS_FILE", str(f))
    return mod, f


def _good_users(f, n=1):
    f.write_text(json.dumps({"users": {f"u{i}": {"id": f"id{i}", "sess": "ab"} for i in range(n)}}))


def test_anonymous_off_when_accounts_file_exists_but_cannot_be_read_at_start(accts):
    mod, f = accts
    for junk in ("{坏的", "", '{"users": ', "{}", '{"users": []}', '{"users": {"a": {}}}'):
        f.write_text(junk)
        mod.ACCOUNTS.__init__()  # 重新开始：从没读成功过
        mod.ACCOUNTS.refresh()
        assert not mod.ACCOUNTS.known and not _anon(mod), junk
        assert json.loads(_health(mod))["anonymousReport"] is False


def test_anonymous_off_when_accounts_path_is_a_directory(accts):
    mod, f = accts
    f.mkdir()
    mod.ACCOUNTS.refresh()
    assert not mod.ACCOUNTS.known and not _anon(mod)


def test_anonymous_off_when_accounts_file_is_unreadable_or_parent_not_a_directory(accts, tmp_path):
    mod, f = accts
    _good_users(f)
    f.chmod(0)
    try:
        if not os.access(f, os.R_OK):
            mod.ACCOUNTS.refresh()
            assert not mod.ACCOUNTS.known and not _anon(mod)
    finally:
        f.chmod(0o600)
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    mod.USERS_FILE = str(blocker / "users.json")  # ENOTDIR：不是 ENOENT，不算「确定没有」
    mod.ACCOUNTS.__init__()
    mod.ACCOUNTS.refresh()
    assert not mod.ACCOUNTS.known and not _anon(mod)


def test_confirmed_absent_file_keeps_single_user_anonymous_until_it_appears(accts):
    mod, f = accts
    mod.ACCOUNTS.refresh()
    assert mod.ACCOUNTS.known and _anon(mod)  # 对照：确定没有账号文件 = 单人模式
    f.write_text('{"users": {"u": {"id": "i", "sess"')  # 创建到一半：不是「没有」
    mod.ACCOUNTS.refresh()
    assert not mod.ACCOUNTS.known and not _anon(mod)
    _good_users(f)  # 写完：可读了，账号模式，匿名关
    mod.ACCOUNTS.refresh()
    assert mod.ACCOUNTS.by_id and not _anon(mod)


def test_accounts_view_survives_file_turning_bad_or_vanishing(accts):
    mod, f = accts
    _good_users(f, 2)
    mod.ACCOUNTS.refresh()
    good = dict(mod.ACCOUNTS.by_id)
    assert good and not _anon(mod)
    for bad in ("{坏的", "", "{}"):
        f.write_text(bad)
        mod.ACCOUNTS.refresh()
        assert mod.ACCOUNTS.by_id == good and mod.ACCOUNTS.known and not _anon(mod), bad
    f.unlink()
    mod.ACCOUNTS.refresh()
    assert mod.ACCOUNTS.by_id == good and not _anon(mod)  # 删了也不退回「没有账号」
    f.mkdir()
    mod.ACCOUNTS.refresh()
    assert mod.ACCOUNTS.by_id == good and not _anon(mod)


def test_failed_refresh_never_resets_known_to_permissive_nor_half_updates(accts):
    mod, f = accts
    _good_users(f)
    mod.ACCOUNTS.refresh()
    before = (dict(mod.ACCOUNTS.by_id), mod.ACCOUNTS.known, mod.ACCOUNTS._mtime)
    f.write_text(json.dumps({"users": {"ok": {"id": "x", "sess": "s"}, "bad": {"id": "y"}}}))  # 第二个缺 sess：整份不用
    mod.ACCOUNTS.refresh()
    assert (mod.ACCOUNTS.by_id, mod.ACCOUNTS.known, mod.ACCOUNTS._mtime) == before
    # 读成功过且账号为空，之后读坏：回到「不知道」，匿名关（不沿用「没有账号」）
    f.write_text('{"users": {}}')
    mod.ACCOUNTS.refresh()
    assert mod.ACCOUNTS.known and not mod.ACCOUNTS.by_id and _anon(mod)
    f.write_text("{坏的")
    mod.ACCOUNTS.refresh()
    assert not mod.ACCOUNTS.known and not _anon(mod)


def test_garbage_anonymous_switch_refuses_to_start_but_unset_is_on():
    base = {k: v for k, v in os.environ.items() if not k.startswith("AUTH_")}
    for raw in ("maybe", "2", "enabled", "tru"):
        r = subprocess.run([sys.executable, str(STUB)], env={**base, "AUTH_PASSWORD": PW, "AUTH_ANONYMOUS_REPORT": raw},
                           capture_output=True, text=True, timeout=10)
        assert r.returncode != 0 and "AUTH_ANONYMOUS_REPORT" in r.stderr, raw  # 不静默当开，也不起来
    s = Stub({"AUTH_PASSWORD": PW})  # 没设：缺省开
    try:
        assert json.loads(s.req("GET", "/api/auth/health")[2])["anonymousReport"] is True
    finally:
        s.stop()


def _live_token(mod, scope="report"):
    tok, meta = mod.issue_device_token("", mod._shared_sess(), scope)
    mod.EPOCHS.refresh()
    assert mod.device_identity(tok) is not None
    return tok, meta


def _rev(mod) -> int:
    return json.loads(Path(mod.TOKENS_FILE).read_text())["rev"]


def test_token_view_unchanged_file_keeps_cache_changed_unreadable_file_rejects_all_then_recovers(mod):
    """别的进程（命令行）刚吊销过东西、文件随后读不出：不沿用还留着那个令牌的旧视图；修好后恢复。"""
    tok, meta = _live_token(mod)
    other, _ = _live_token(mod)
    f = Path(mod.TOKENS_FILE)
    mod.EPOCHS.refresh()
    assert mod.device_identity(tok) is not None  # 对照：没变的文件沿用缓存
    good = f.read_text()
    # 「另一个进程」吊销：直接改文件（rev +1），本进程的视图还没刷新
    data = json.loads(good)
    del data["tokens"][meta["id"]]
    data["rev"] += 1
    revoked = json.dumps(data)
    f.write_text(revoked)
    assert mod.device_identity(tok) is not None  # 文档写明的 RELOAD_EVERY 延迟，不是绕过
    for bad in ("{坏的", "", json.dumps({"gen": "g"}), json.dumps({"gen": "g", "epochs": {}, "rev": -1})):
        f.write_text(bad)
        mod.EPOCHS.refresh()
        assert mod.EPOCHS.state is None and mod.device_identity(tok) is None and mod.device_identity(other) is None, bad
    f.write_text(revoked)  # 修好了：恢复，被吊销的仍是被吊销的
    mod.EPOCHS.refresh()
    assert mod.device_identity(tok) is None and mod.device_identity(other) is not None


def test_token_file_unreadable_by_permission_rejects_all(mod):
    tok, _ = _live_token(mod)
    f = Path(mod.TOKENS_FILE)
    f.chmod(0)
    try:
        if os.access(f, os.R_OK):
            pytest.skip("root 读得了 0 权限文件")
        mod.EPOCHS.refresh()
        assert mod.device_identity(tok) is None
    finally:
        f.chmod(0o600)
    mod.EPOCHS.refresh()
    assert mod.device_identity(tok) is not None


def test_token_file_deleted_rejects_all_until_the_next_write_or_good_read(mod):
    tok, _ = _live_token(mod)
    f = Path(mod.TOKENS_FILE)
    saved = f.read_bytes()
    f.unlink()
    mod.EPOCHS.refresh()
    assert mod.EPOCHS.state is None and mod.device_identity(tok) is None
    f.write_bytes(saved)  # 原样放回（rev 相同）：采用
    mod.EPOCHS.refresh()
    assert mod.device_identity(tok) is not None
    # 重启后删文件 = 这一代作废（文件是事实）：新视图读到的是新建的一代
    f.unlink()
    mod.EPOCHS.__init__()
    mod.EPOCHS.refresh()
    fresh, _ = mod.issue_device_token("", mod._shared_sess(), "report")
    mod.EPOCHS.refresh()
    assert mod.device_identity(fresh) is not None and mod.device_identity(tok) is None


def test_token_reload_does_not_depend_on_mtime_inode_or_size(mod):
    """同大小原地重写、时间戳还原、inode 不变：按内容比，照样读到（令牌记录的 id 换成另一个 16 位十六进制）。"""
    tok, meta = _live_token(mod)
    f = Path(mod.TOKENS_FILE)
    st = f.stat()
    raw = f.read_bytes()
    with open(f, "r+b") as fh:  # 原地写：inode 不变
        fh.write(raw.replace(meta["id"].encode(), b"f" * 16))
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    after = f.stat()
    assert (after.st_ino, after.st_size, after.st_mtime_ns) == (st.st_ino, st.st_size, st.st_mtime_ns)
    mod.EPOCHS.refresh()
    assert mod.device_identity(tok) is None  # 记录对不上了：白名单拒绝


@pytest.mark.parametrize("new_inode", [False, True])
def test_restoring_an_older_backup_is_a_rollback_not_adopted(mod, new_inode):
    """运维把旧备份拷回来（原地写 / 换一个新文件）：rev 倒退 → 不采用，被吊销的不复活，下一次本进程的写重新落盘。"""
    tok, meta = _live_token(mod)
    other, _ = _live_token(mod)
    f = Path(mod.TOKENS_FILE)
    old = f.read_bytes()
    assert mod.revoke_token(meta["id"])
    assert mod.device_identity(tok) is None  # 写的时候就直接换进了内存视图，不用等刷新
    newer_rev = _rev(mod)
    if new_inode:
        tmp = f.with_name("restore.tmp")
        tmp.write_bytes(old)
        os.replace(tmp, f)
    else:
        f.write_bytes(old)
    mod.EPOCHS.refresh()
    assert mod.device_identity(tok) is None and mod.device_identity(other) is not None  # 仍用内存里较新的
    third, _ = mod.issue_device_token("", mod._shared_sess(), "report")  # 下一次写：以内存为底，重新落盘
    assert _rev(mod) > newer_rev
    assert meta["id"] not in json.loads(f.read_text())["tokens"]
    mod.EPOCHS.refresh()
    assert mod.device_identity(third) is not None and mod.device_identity(tok) is None


def _cli_write(mod, change) -> None:
    """另一个进程（命令行）的写：没有内存视图，信文件——读、改、rev + 1、写回。"""
    f = Path(mod.TOKENS_FILE)
    data = json.loads(f.read_text())
    change(data)
    data["rev"] = data.get("rev", 0) + 1
    f.write_text(json.dumps(data))


def _fake_record(mod, jti="0" * 16) -> dict:
    return {jti: {"tenant": "", "name": "cli", "scope": "report", "createdAt": 1, "expiresAt": 2 ** 40}}


def test_file_recreated_by_another_process_is_a_new_generation_and_voids_the_old_one(mod):
    """文件被删、别的进程重建（gen 换了）：采用新的一代——旧一代的令牌一个不留（失败方向是拒绝），吊销过的更不会回来。"""
    tok, meta = _live_token(mod)
    assert mod.revoke_token(meta["id"])
    other, _ = _live_token(mod)
    f = Path(mod.TOKENS_FILE)
    f.unlink()
    f.write_text(json.dumps({"rev": 1, "gen": "somenewgeneration", "epochs": {}, "tokens": {}}))
    mod.EPOCHS.refresh()
    assert mod.EPOCHS.state is not None and mod.EPOCHS.state[0] == "somenewgeneration"
    assert mod.device_identity(tok) is None and mod.device_identity(other) is None


def test_backup_from_a_generation_this_process_already_left_is_not_adopted(mod):
    """跨代的旧备份：本进程离开过的 gen 再出现 → 不认，全部拒绝；本进程下一次写重新落盘。"""
    tok, _ = _live_token(mod)
    f = Path(mod.TOKENS_FILE)
    old_gen_file = f.read_bytes()
    f.unlink()
    f.write_text(json.dumps({"rev": 1, "gen": "somenewgeneration", "epochs": {}, "tokens": {}}))
    mod.EPOCHS.refresh()
    assert mod.device_identity(tok) is None
    f.write_bytes(old_gen_file)  # 旧一代的备份被拷回来
    mod.EPOCHS.refresh()
    assert mod.EPOCHS.state is None and mod.device_identity(tok) is None
    fresh, _ = mod.issue_device_token("", mod._shared_sess(), "report")
    assert json.loads(f.read_text())["gen"] == "somenewgeneration"
    assert mod.device_identity(fresh) is not None and mod.device_identity(tok) is None


@pytest.mark.parametrize("new_inode", [False, True])
def test_cli_revoke_on_a_restored_backup_is_honoured_and_never_undone(mod, new_inode):
    """审核 C / E：旧备份拷回来之后命令行在那份旧文件上吊销 A（rev 仍比内存小）。A 必须失效，之后的网页写也不能把它写回去。"""
    a, a_meta = _live_token(mod)
    b, _ = _live_token(mod)
    f = Path(mod.TOKENS_FILE)
    backup = f.read_bytes()
    later, _ = _live_token(mod)
    _live_token(mod)
    if new_inode:
        tmp = f.with_name("restore.tmp")
        tmp.write_bytes(backup)
        os.replace(tmp, f)
    else:
        f.write_bytes(backup)
    _cli_write(mod, lambda d: d["tokens"].pop(a_meta["id"]))  # 命令行 revoke-token A
    assert _rev(mod) < mod.EPOCHS._good[0]
    mod.EPOCHS.refresh()
    assert mod.device_identity(a) is None  # 吊销生效
    assert mod.device_identity(b) is not None  # 两边都有的照常
    assert mod.device_identity(later) is None  # 备份之后发的：分叉，保守起见失效
    mod.EPOCHS.repair()  # 后台线程马上把内存视图重新落盘
    on_disk = json.loads(f.read_text())
    assert a_meta["id"] not in on_disk["tokens"] and on_disk["rev"] > mod.EPOCHS._good[0] - 1
    mod.issue_device_token("", mod._shared_sess(), "report")  # 之后的网页写
    mod.EPOCHS.refresh()
    assert a_meta["id"] not in json.loads(f.read_text())["tokens"] and mod.device_identity(a) is None


def test_cli_identity_revoke_on_a_restored_backup_is_honoured(mod):
    """审核 C2：旧备份上做整身份吊销（纪元 +1）：纪元按较大的并进来，之前发的令牌全部失效。"""
    a, _ = _live_token(mod)
    f = Path(mod.TOKENS_FILE)
    backup = f.read_bytes()
    _live_token(mod)
    f.write_bytes(backup)

    def revoke_all(d):
        d["epochs"][""] = d["epochs"].get("", 0) + 1
        d["tokens"].clear()
    _cli_write(mod, revoke_all)
    mod.EPOCHS.refresh()
    assert mod.device_identity(a) is None and mod.EPOCHS.state[1].get("") == 1


def test_epochs_lifted_by_memory_are_persisted_when_a_stale_file_advances_past_memory(mod):
    """终审：旧备份拷回来（纪元低），命令行写到 rev 超过内存：正常前进路径也要把更高的纪元补写回文件，否则重启后吊销过的令牌复活。"""
    mod.token_state()  # 先落一份没有令牌的文件当「旧备份」
    f = Path(mod.TOKENS_FILE)
    backup = f.read_bytes()
    a, _ = _live_token(mod)
    mod.revoke_identity("")  # 内存与文件纪元 +1
    assert mod.device_identity(a) is None
    f.write_bytes(backup)
    while _rev(mod) <= mod.EPOCHS._good[0]:
        _cli_write(mod, lambda d: None)
    mod.EPOCHS.refresh()
    assert mod.EPOCHS.state[1].get("") == 1 and mod.EPOCHS._diverged
    mod.EPOCHS.repair()
    assert json.loads(f.read_text())["epochs"].get("") == 1


def test_equal_rev_with_different_content_cannot_resurrect_a_web_revoked_token(mod):
    """审核 D：网页吊销 T 之后旧备份拷回来，命令行在旧文件上随便写一次，rev 正好追平内存、内容里还带着 T。"""
    t, t_meta = _live_token(mod)
    f = Path(mod.TOKENS_FILE)
    backup = f.read_bytes()
    assert mod.revoke_token(t_meta["id"])
    f.write_bytes(backup)
    mod.EPOCHS.refresh()
    assert mod.device_identity(t) is None
    f.write_bytes(backup)  # 假设修复还没来得及写：命令行看到的仍是旧文件
    _cli_write(mod, lambda d: d["tokens"].update(_fake_record(mod)))  # 命令行发一个令牌
    assert _rev(mod) == mod.EPOCHS._good[0]
    mod.EPOCHS.refresh()
    assert mod.device_identity(t) is None
    mod.EPOCHS.repair()
    assert t_meta["id"] not in json.loads(f.read_text())["tokens"]


def test_a_revoked_id_never_comes_back_even_from_a_file_with_a_higher_rev(mod):
    """分叉的那一支写了很多次、rev 反超内存：照 rev 是「正常前进」，但作废过的 id 仍然不认，并被重新落盘清掉。"""
    t, t_meta = _live_token(mod)
    f = Path(mod.TOKENS_FILE)
    backup = json.loads(f.read_text())
    assert mod.revoke_token(t_meta["id"])
    backup["rev"] = mod.EPOCHS._good[0] + 5
    f.write_text(json.dumps(backup))
    mod.EPOCHS.refresh()
    assert mod.device_identity(t) is None and mod.EPOCHS._diverged
    mod.EPOCHS.repair()
    assert t_meta["id"] not in json.loads(f.read_text())["tokens"] and not mod.EPOCHS._diverged


def test_normal_cli_writes_are_adopted_without_any_repair(mod):
    """不分叉的日常：命令行在最新文件上发 / 吊销，网关照常读到，不触发重新落盘。"""
    a, a_meta = _live_token(mod)
    b, _ = _live_token(mod)
    _cli_write(mod, lambda d: d["tokens"].pop(a_meta["id"]))
    before = Path(mod.TOKENS_FILE).read_bytes()
    mod.EPOCHS.refresh()
    assert mod.device_identity(a) is None and mod.device_identity(b) is not None and not mod.EPOCHS._diverged
    mod.EPOCHS.repair()
    assert Path(mod.TOKENS_FILE).read_bytes() == before


def test_background_thread_survives_any_step_failing(mod, monkeypatch):
    """后台线程不能因为一步抛了就死（视图会停在旧的）：日志写不出、刷新出错都吞掉，下一轮照跑。"""
    calls = []

    class Stop(BaseException):
        pass

    def sleep(_):
        calls.append("tick")
        if calls.count("tick") > 2:
            raise Stop

    def boom():
        calls.append("boom")
        raise RuntimeError("x")
    monkeypatch.setattr(mod.time, "sleep", sleep)
    monkeypatch.setattr(mod.ACCOUNTS, "refresh", boom)
    monkeypatch.setattr(mod.sys, "stderr", None)  # 连日志都写不出
    with pytest.raises(Stop):
        mod._watch()
    assert calls.count("boom") == 2


def test_refresh_that_read_before_an_in_process_revoke_cannot_overwrite_it(mod):
    """进程内竞争：刷新读到了吊销之前的文件，吊销随后落盘并换进内存，刷新才处理它读到的旧字节。"""
    tok, meta = _live_token(mod)
    stale = Path(mod.TOKENS_FILE).read_bytes()  # 刷新线程读到的
    assert mod.revoke_token(meta["id"])  # 网页吊销：同一把锁里写文件 + 换内存视图
    with mod.EPOCHS._lock:
        mod.EPOCHS._adopt_locked(stale)  # 刷新线程这时才拿到锁、处理旧字节
    assert mod.device_identity(tok) is None


def test_legacy_file_without_rev_counts_as_zero_and_is_upgraded_on_first_write(mod):
    tok, meta = _live_token(mod)
    f = Path(mod.TOKENS_FILE)
    data = json.loads(f.read_text())
    del data["rev"]
    f.write_text(json.dumps(data))
    mod.EPOCHS.__init__()  # 重启
    mod.EPOCHS.refresh()
    assert mod.device_identity(tok) is not None and mod.EPOCHS._good[0] == 0
    assert mod.revoke_token(meta["id"])
    assert _rev(mod) == 1  # 升级：写出带 rev 的文件


def test_identity_epoch_never_goes_down(mod):
    tok, _ = _live_token(mod, "write")
    mod.revoke_identity("")
    f = Path(mod.TOKENS_FILE)
    data = json.loads(f.read_text())
    assert data["epochs"][""] == 1
    data["epochs"][""] = 0  # 手改 / 回滚：rev 更大但纪元被拉低
    data["rev"] += 5
    f.write_text(json.dumps(data))
    mod.EPOCHS.refresh()
    assert mod.EPOCHS.state[1][""] == 1 and mod.device_identity(tok) is None


def test_every_write_bumps_rev(mod):
    _, meta = _live_token(mod)
    revs = [_rev(mod)]
    mod.revoke_token(meta["id"])
    revs.append(_rev(mod))
    mod.revoke_identity("")
    revs.append(_rev(mod))
    assert revs == sorted(set(revs)) and len(revs) == 3


def test_hct2_needs_its_record_and_hct1_stays_dead_after_epoch_bump_across_restart(mod):
    tok, meta = _live_token(mod, "write")
    f = Path(mod.TOKENS_FILE)
    gen = json.loads(f.read_text())["gen"]
    # hct1：只验不发，自己按老格式签一个
    payload = f"{mod.TOKEN_PREFIX}.{int(time.time())}.0."
    hct1 = f"{payload}.{mod._sign_device(payload, mod._shared_sess(), gen, 'device')}"
    mod.EPOCHS.refresh()
    assert mod.device_identity(hct1) == ("", "write")
    # 记录没了（被清掉 / 表被改）≠ 老令牌放行
    data = json.loads(f.read_text())
    del data["tokens"][meta["id"]]
    data["rev"] += 1
    f.write_text(json.dumps(data))
    mod.EPOCHS.refresh()
    assert mod.device_identity(tok) is None
    # 身份纪元 +1：hct1 死；重启（全新的视图对象读文件）也死
    mod.revoke_identity("")
    mod.EPOCHS.refresh()
    assert mod.device_identity(hct1) is None
    mod.EPOCHS.__init__()
    mod.EPOCHS.refresh()
    assert mod.device_identity(hct1) is None


# ── 团队：管理员只读看成员（v1.6）────────────────────────────────────

VIEW_NAME = "cockpit_session_view"


@pytest.fixture
def team(users):
    env = {**users, "AUTH_TEAM_ADMINS": " Alice , nobody "}
    s = Stub(env)
    yield s
    s.stop()


def _ids(users) -> dict:
    return {n: u["id"] for n, u in json.loads(Path(users["AUTH_USERS_FILE"]).read_text())["users"].items()}


def _verify(stub, cookie, method="GET", uri="/api/core/views/tree"):
    return stub.req("GET", "/api/auth/verify", cookie=cookie,
                    headers={"X-Original-Method": method, "X-Original-URI": uri})[:2]


def _start_viewing(team, users):
    """alice（管理员）登录并开始看 bob；返回 (只带会话的 cookie, 会话 + 看成员的 cookie, 两个账号 id)。"""
    ids = _ids(users)
    _, session = team.login(username="alice", password=PW)
    status, h, _ = team.req("POST", "/api/auth/team/view", {"user": ids["bob"]}, cookie=session)
    assert status == 204
    return session, f"{session}; {h['Set-Cookie'].split(';')[0]}", ids


def test_team_list_matrix(team, users):
    ids = _ids(users)
    assert team.req("GET", "/api/auth/team")[0] == 401
    _, bob = team.login(username="bob", password=PW)
    status, _, body = team.req("GET", "/api/auth/team", cookie=bob)
    assert status == 403 and json.loads(body) == {"ok": False, "error": "not_team_admin"}
    _, alice = team.login(username="alice", password=PW)
    status, _, body = team.req("GET", "/api/auth/team", cookie=alice)
    assert status == 200 and json.loads(body) == {"ok": True, "members": [{"id": ids["bob"], "name": "bob", "disabled": False}],
                                                  "viewing": None}


def test_team_view_endpoint_rules(team, users):
    ids = _ids(users)
    _, alice = team.login(username="alice", password=PW)
    _, bob = team.login(username="bob", password=PW)
    assert team.req("POST", "/api/auth/team/view", {"user": ids["bob"]})[0] == 401
    assert team.req("POST", "/api/auth/team/view", {"user": ids["alice"]}, cookie=bob)[0] == 403
    for bad in (ids["alice"], "u_nobody", 7, ["x"]):  # 自己 / 不存在 / 不是字符串
        status, _, body = team.req("POST", "/api/auth/team/view", {"user": bad}, cookie=alice)
        assert status == 404 and json.loads(body) == {"ok": False, "error": "no_such_member"}
    c = http.client.HTTPConnection("127.0.0.1", team.port, timeout=10)  # 没有 application/json
    c.request("POST", "/api/auth/team/view", body='{"user":null}', headers={"Cookie": alice})
    assert c.getresponse().status == 415
    status, h, _ = team.req("POST", "/api/auth/team/view", {"user": ids["bob"]}, cookie=alice)
    cookie_line = h["Set-Cookie"]
    assert status == 204 and cookie_line.startswith(VIEW_NAME + "=") and "Max-Age=28800" in cookie_line
    assert "HttpOnly" in cookie_line and "SameSite=Lax" in cookie_line and "Path=/" in cookie_line
    status, h, _ = team.req("POST", "/api/auth/team/view", {}, cookie=alice)  # 不看了：过期的同名 cookie
    assert status == 204 and h["Set-Cookie"].startswith(VIEW_NAME + "=;") and "Max-Age=0" in h["Set-Cookie"]


def test_viewing_verify_is_member_tenant_read_only(team, users):
    session, both, ids = _start_viewing(team, users)
    status, h = _verify(team, both)
    assert (status, h.get("X-Nexus-Tenant"), h.get("X-Nexus-Scope")) == (204, ids["bob"], "read")
    status, h = _verify(team, both, uri="/hive/")  # 页面照常，同样是成员的租户
    assert (status, h.get("X-Nexus-Tenant"), h.get("X-Nexus-Scope")) == (204, ids["bob"], "read")
    for method in ("POST", "PUT", "DELETE", "PATCH"):
        assert _verify(team, both, method, "/api/core/activities")[0] == 403
    # 只放 GET / HEAD：上报面的 POST 也不放（不往成员的泳道里加记录），页面路径上的 POST 同样不放
    assert _verify(team, both, "POST", "/api/core/agents/start")[0] == 403
    assert _verify(team, both, "POST", "/hive/pets/anything")[0] == 403
    assert _verify(team, both, "HEAD", "/hive/")[0] == 204
    # <前缀>api/ 下别的接口不开（那些后端不认范围头）；借 %2e%2e 绕出接口区的也按接口拒绝
    assert _verify(team, both, "GET", "/api/agent/chat")[0] == 403
    assert _verify(team, both, "GET", "/api/core/%2e%2e/hive/")[0] == 403
    # 网关会改写的写法一律不放：门看到的是原样地址，//api/agent/x 在网关眼里就是 /api/agent/x
    for rewritten in ("//api/agent/chat", "/./api/agent/chat", "/hive/../api/agent/chat", "/%2e/api/agent/chat",
                      "/hive//index.html", "/hive/%5c..%5capi/agent/chat", "api/agent/chat"):
        assert _verify(team, both, "GET", rewritten)[0] == 403, rewritten
    assert _verify(team, both, "GET", "/hive/hex-stage-page.js?v=1")[0] == 204
    # 团队接口不经过 verify，看着别人时照常可用；me 多一个 viewing，user 仍是管理员
    status, _, body = team.req("GET", "/api/auth/me", cookie=both)
    assert json.loads(body) == {"ok": True, "user": {"id": ids["alice"], "name": "alice"},
                                "viewing": {"id": ids["bob"], "name": "bob"}}
    status, _, body = team.req("GET", "/api/auth/team", cookie=both)
    assert json.loads(body)["viewing"] == {"id": ids["bob"], "name": "bob"}
    # 只带会话没有看成员 cookie：照旧
    status, h = _verify(team, session, "POST", "/api/core/activities")
    assert (status, h.get("X-Nexus-Tenant"), "X-Nexus-Scope" in h) == (204, ids["alice"], False)


MEMBER_SETTINGS_WRITES = [("PUT", "/api/core/activity/settings"), ("PUT", "/api/core/detector/settings?deviceId=d1"),
                          ("DELETE", "/api/core/detector/settings?deviceId=d1"), ("PUT", "/api/core/detector/rules/ai-direct")]


def test_viewing_admin_writes_only_the_three_member_settings(team, users):  # v1.7
    session, both, ids = _start_viewing(team, users)
    for method, uri in MEMBER_SETTINGS_WRITES:  # 以成员的身份、人的会话：成员的租户，不带范围头
        status, h = _verify(team, both, method, uri)
        assert (status, h.get("X-Nexus-Tenant"), "X-Nexus-Scope" in h) == (204, ids["bob"], False), (method, uri)
    denied = [
        # 表外的方法
        ("POST", "/api/core/activity/settings"), ("PATCH", "/api/core/activity/settings"), ("DELETE", "/api/core/activity/settings"),
        ("DELETE", "/api/core/detector/rules/ai-direct"), ("POST", "/api/core/detector/settings?deviceId=d1"), ("put", "/api/core/activity/settings"),
        # 表外的路径：少一段、多一段、结尾斜杠、大小写
        ("PUT", "/api/core/detector/rules"), ("PUT", "/api/core/activity/settings/"), ("PUT", "/api/core/activity/settings/x"),
        ("PUT", "/api/core/detector/settings/x?deviceId=d1"), ("PUT", "/api/core/activity/Settings"), ("PUT", "/api/core/lanes/prefs"),
        # 原样字节全匹配：编码过的、网关会改写的写法都不算
        ("PUT", "/api/core/activity/%73ettings"), ("PUT", "//api/core/activity/settings"), ("PUT", "/api/core/./activity/settings"),
        ("PUT", "/api/core/x/../activity/settings"), ("PUT", "/api/core/activity/settings#x"), ("PUT", "/api/core//activity/settings"),
        ("PUT", "api/core/activity/settings"), ("PUT", "/hive/../api/core/activity/settings"),
        # 别的接口区、令牌接口
        ("PUT", "/api/mcp/activity/settings"), ("PUT", "/api/agent/activity/settings"), ("POST", "/api/auth/tokens"),
    ]
    for method, uri in denied:
        assert _verify(team, both, method, uri)[0] == 403, (method, uri)
    # 网关没转方法：不算
    assert team.req("GET", "/api/auth/verify", cookie=both, headers={"X-Original-URI": "/api/core/activity/settings"})[0] == 403
    # 绝对地址形式的请求行：对不上前缀，不放
    assert _verify(team, both, "PUT", "http://127.0.0.1/api/core/activity/settings")[0] == 403
    # 同时带了 Bearer：只看令牌那一支（坏令牌 401），到不了看成员这一支
    assert team.req("GET", "/api/auth/verify", cookie=both, headers={
        "Authorization": "Bearer hct2.bad", "X-Original-Method": "PUT", "X-Original-URI": "/api/core/activity/settings"})[0] == 401
    # 读照旧是只读范围
    status, h = _verify(team, both, "GET", "/api/core/activity/settings")
    assert (status, h.get("X-Nexus-Tenant"), h.get("X-Nexus-Scope")) == (204, ids["bob"], "read")


def test_member_settings_writes_need_a_valid_view_by_an_admin(team, users):  # v1.7：放行只跟着有效的看成员 cookie
    session, both, ids = _start_viewing(team, users)
    view = both.split("; ", 1)[1]
    _, bob = team.login(username="bob", password=PW)
    tampered = view.rpartition("~")[0] + "~" + "0" * 64
    for method, uri in MEMBER_SETTINGS_WRITES:
        # 非管理员出示管理员的看成员 cookie、签名不对的、没有的：都是自己的租户
        for cookie, own in ((f"{bob}; {view}", "bob"), (f"{session}; {tampered}", "alice"), (session, "alice")):
            status, h = _verify(team, cookie, method, uri)
            assert (status, h.get("X-Nexus-Tenant"), "X-Nexus-Scope" in h) == (204, ids[own], False), (method, uri, own)
    status, h, _ = team.req("POST", "/api/auth/team/view", {}, cookie=both)  # 不看了：写回到自己的租户
    cleared = f"{session}; {h['Set-Cookie'].split(';')[0]}"
    assert _verify(team, cleared, "PUT", "/api/core/activity/settings")[1].get("X-Nexus-Tenant") == ids["alice"]


def test_member_settings_writes_follow_base_path(users):  # v1.7
    s = Stub({**users, "AUTH_TEAM_ADMINS": "alice", "AUTH_BASE_PATH": "/Cockpit/"})
    try:
        ids = _ids(users)
        _, session = s.login(username="alice", password=PW)
        status, h, _ = s.req("POST", "/api/auth/team/view", {"user": ids["bob"]}, cookie=session)
        assert status == 204
        both = f"{session}; {h['Set-Cookie'].split(';')[0]}"
        status, h = _verify(s, both, "PUT", "/Cockpit/api/core/activity/settings")
        assert (status, h.get("X-Nexus-Tenant"), "X-Nexus-Scope" in h) == (204, ids["bob"], False)
        for uri in ("/api/core/activity/settings", "/cockpit/api/core/activity/settings", "/Cockpit/Cockpit/api/core/activity/settings"):
            assert _verify(s, both, "PUT", uri)[0] == 403, uri
    finally:
        s.stop()


def test_stop_viewing_restores_normal_verify(team, users):
    session, _, ids = _start_viewing(team, users)
    _, h, _ = team.req("POST", "/api/auth/team/view", {"user": None}, cookie=session)
    status, h = _verify(team, session + "; " + h["Set-Cookie"].split(";")[0], "POST", "/api/core/activities")
    assert (status, h.get("X-Nexus-Tenant"), "X-Nexus-Scope" in h) == (204, ids["alice"], False)


def test_view_cookie_ignored_unless_admin_and_signed_for_this_session(team, users):
    session, both, ids = _start_viewing(team, users)
    view = both.split("; ", 1)[1]
    _, bob = team.login(username="bob", password=PW)  # 非管理员出示管理员的看成员 cookie
    status, h = _verify(team, f"{bob}; {view}", "POST", "/api/core/activities")
    assert (status, h.get("X-Nexus-Tenant"), "X-Nexus-Scope" in h) == (204, ids["bob"], False)
    tampered = view.rpartition("~")[0] + "~" + "0" * 64
    assert _verify(team, f"{session}; {tampered}", "POST", "/api/core/activities")[0] == 204
    assert "X-Nexus-Scope" not in _verify(team, f"{session}; {tampered}")[1]
    assert "X-Nexus-Scope" not in _verify(team, f"{session}; {VIEW_NAME}=garbage")[1]


def test_view_cookie_dies_with_admin_password_change(team, users):
    _, both, ids = _start_viewing(team, users)
    view = both.split("; ", 1)[1]
    assert _cli(users, "passwd", "alice", password="another-pass-2").returncode == 0
    time.sleep(2.6)
    _, fresh = team.login(username="alice", password="another-pass-2")  # 新会话盐签的会话
    status, h = _verify(team, f"{fresh}; {view}", "POST", "/api/core/activities")
    assert (status, h.get("X-Nexus-Tenant"), "X-Nexus-Scope" in h) == (204, ids["alice"], False)


def test_deleted_member_falls_back(team, users):
    _, both, ids = _start_viewing(team, users)
    assert _cli(users, "deluser", "bob").returncode == 0
    time.sleep(2.6)
    status, h = _verify(team, both, "POST", "/api/core/activities")
    assert (status, h.get("X-Nexus-Tenant"), "X-Nexus-Scope" in h) == (204, ids["alice"], False)


def test_logout_clears_both_cookies(team, users):
    _, both, _ = _start_viewing(team, users)
    c = http.client.HTTPConnection("127.0.0.1", team.port, timeout=10)
    c.request("POST", "/api/auth/logout", headers={"Cookie": both})
    r = c.getresponse()
    lines = [v for k, v in r.getheaders() if k == "Set-Cookie"]
    assert r.status == 204 and len(lines) == 2
    assert {line.split("=", 1)[0] for line in lines} == {"cockpit_session", VIEW_NAME}
    assert all("Max-Age=0" in line for line in lines)


def test_login_clears_a_leftover_view_cookie(team, users):
    """上一次看成员留下的 cookie 还没过期：重新登录要把它清掉，不然管理员不知不觉看着别人的数据。"""
    c = http.client.HTTPConnection("127.0.0.1", team.port, timeout=5)
    c.request("POST", "/api/auth/login", body=json.dumps({"username": "alice", "password": PW}),
              headers={"Content-Type": "application/json"})
    resp = c.getresponse()
    resp.read()
    cookies = resp.headers.get_all("Set-Cookie")
    c.close()
    assert resp.status == 204 and len(cookies) == 2
    cleared = [x for x in cookies if x.startswith(VIEW_NAME + "=")]
    assert len(cleared) == 1 and cleared[0].startswith(VIEW_NAME + "=;") and "Max-Age=0" in cleared[0]


def test_team_feature_off_by_default(stub, users):
    ids = _ids(users)
    _, alice = stub.login(username="alice", password=PW)
    assert stub.req("GET", "/api/auth/team", cookie=alice)[0] == 403
    assert stub.req("POST", "/api/auth/team/view", {"user": ids["bob"]}, cookie=alice)[0] == 403
    status, h = _verify(stub, alice + f"; {VIEW_NAME}=1~x~y~z", "POST", "/api/core/activities")
    assert (status, h.get("X-Nexus-Tenant"), "X-Nexus-Scope" in h) == (204, ids["alice"], False)


def test_shared_password_identity_is_never_team_admin(tmp_path, users):
    s = Stub({**users, "AUTH_PASSWORD": PW, "AUTH_TEAM_ADMINS": "alice"})
    try:
        _, cookie = s.login(password=PW)
        assert s.req("GET", "/api/auth/team", cookie=cookie)[0] == 403
    finally:
        s.stop()


# ── 团队：管理员管账号；自己改密码（v1.8）────────────────────────────

ACCOUNTS_URL = "/api/auth/team/accounts"
ADMIN_ENDPOINTS = (ACCOUNTS_URL, ACCOUNTS_URL + "/disable", ACCOUNTS_URL + "/enable", ACCOUNTS_URL + "/password")


def _raw_post(stub, path, body="{}", cookie="", ctype="application/json", extra=None):
    c = http.client.HTTPConnection("127.0.0.1", stub.port, timeout=10)
    h = {"Content-Type": ctype, **({"Cookie": cookie} if cookie else {}), **(extra or {})}
    c.request("POST", path, body=body, headers=h)
    r = c.getresponse()
    out = r.status, r.read()
    c.close()
    return out


def _err(resp):
    status, _, body = resp
    return status, json.loads(body)["error"] if body else None


def _admin(team):
    return team.login(username="alice", password=PW)[1]


def _create(team, cookie, name="carol", password="carol-pass-1"):
    return team.req("POST", ACCOUNTS_URL, {"name": name, "password": password}, cookie=cookie)


@pytest.mark.parametrize("path", ADMIN_ENDPOINTS)
def test_account_admin_endpoints_status_matrix(team, users, path):
    ids = _ids(users)
    body = {"name": "carol", "password": "carol-pass-1", "user": ids["bob"]}
    alice, bob = _admin(team), team.login(username="bob", password=PW)[1]
    assert _err(team.req("POST", path, body)) == (401, "not_logged_in")
    assert _err(team.req("POST", path, body, cookie=bob)) == (403, "not_team_admin")
    # Bearer 不认（令牌既不是会话也不是管理员）
    assert _raw_post(team, path, json.dumps(body), extra={"Authorization": "Bearer hct2.x"})[0] == 401
    assert _raw_post(team, path, json.dumps(body), cookie=alice, ctype="text/plain")[0] == 415
    assert _raw_post(team, path, "[1]", cookie=alice)[0] == 400
    assert _raw_post(team, path, "x" * 5000, cookie=alice)[0] == 413


def test_create_account_rules_and_login(team, users):
    alice = _admin(team)
    status, _, body = _create(team, alice, "Carol")  # 名字转小写
    made = json.loads(body)
    assert status == 201 and made["ok"] and made["user"]["name"] == "carol" and made["user"]["id"].startswith("u_")
    status, cookie = team.login(username="carol", password="carol-pass-1")
    assert status == 204
    status, _, body = team.req("GET", "/api/auth/me", cookie=cookie)
    assert json.loads(body)["user"] == made["user"]
    assert team.req("POST", "/api/auth/password", {"old": "carol-pass-1", "new": "carol-pass-2"}, cookie=cookie)[0] == 204  # v1.9：先改密码
    cookie = team.login(username="carol", password="carol-pass-2")[1]
    assert _verify(team, cookie)[1].get("X-Nexus-Tenant") == made["user"]["id"]  # 有自己的租户
    assert _err(_create(team, alice, "carol")) == (409, "name_taken")
    assert _err(_create(team, alice, "CAROL")) == (409, "name_taken")
    for bad in ("", "-x", "a b", "x" * 33, "ａ", "carol\n", 7, None):
        assert _err(_create(team, alice, bad)) == (422, "bad_name"), bad
    for weak in ("short", "", 12345678, None):
        assert _err(_create(team, alice, "dave", weak)) == (422, "weak_password"), weak
    # 新成员出现在团队列表里
    status, _, body = team.req("GET", "/api/auth/team", cookie=alice)
    assert [m["name"] for m in json.loads(body)["members"]] == ["bob", "carol"]


def test_create_account_cap_and_no_password_in_file_or_log(team, users):
    users_file = Path(users["AUTH_USERS_FILE"])
    alice = _admin(team)
    data = json.loads(users_file.read_text())
    for i in range(2, 200):  # 凑满 200 个
        data["users"][f"filler{i}"] = {"id": f"u_f{i}", "salt": "00", "hash": "00", "sess": "00"}
    users_file.write_text(json.dumps(data))
    time.sleep(2.6)
    assert len(data["users"]) == 200
    assert _err(_create(team, alice, "overflow", "unique-secret-77")) == (409, "too_many_accounts")
    assert "unique-secret-77" not in users_file.read_text()


def test_two_concurrent_creates_both_survive(team, users):
    import threading
    alice = _admin(team)
    results = {}

    def go(name):
        results[name] = _create(team, alice, name)[0]
    threads = [threading.Thread(target=go, args=(n,)) for n in ("carol", "dave", "erin", "frank")]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert set(results.values()) == {201}
    assert set(json.loads(Path(users["AUTH_USERS_FILE"]).read_text())["users"]) == {"alice", "bob", "carol", "dave", "erin", "frank"}


def test_disable_enable_account(team, users):
    ids = _ids(users)
    alice = _admin(team)
    _, bob = team.login(username="bob", password=PW)
    status, _, body = team.req("POST", "/api/auth/tokens", {"scope": "read"}, cookie=bob)
    token = json.loads(body)["token"]
    bearer = {"Authorization": f"Bearer {token}", "X-Original-URI": "/api/core/views/tree", "X-Original-Method": "GET"}
    assert team.req("GET", "/api/auth/verify", headers=bearer)[0] == 204
    assert _verify(team, bob)[0] == 204
    for _ in range(2):  # 幂等
        assert team.req("POST", ACCOUNTS_URL + "/disable", {"user": ids["bob"]}, cookie=alice)[0] == 204
    assert _verify(team, bob)[0] == 401  # 老会话
    assert team.req("GET", "/api/auth/verify", headers=bearer)[0] == 401  # 它的设备令牌
    assert team.req("GET", "/api/auth/me", cookie=bob)[0] == 401
    assert team.login(username="bob", password=PW)[0] == 401  # 登录与口令错同一个回答
    status, _, body = team.req("GET", "/api/auth/team", cookie=alice)
    assert json.loads(body)["members"] == [{"id": ids["bob"], "name": "bob", "disabled": True}]
    # 管理员仍能看它
    status, h, _ = team.req("POST", "/api/auth/team/view", {"user": ids["bob"]}, cookie=alice)
    assert status == 204
    both = f"{alice}; {h['Set-Cookie'].split(';')[0]}"
    assert _verify(team, both)[1].get("X-Nexus-Tenant") == ids["bob"]
    for _ in range(2):
        assert team.req("POST", ACCOUNTS_URL + "/enable", {"user": ids["bob"]}, cookie=alice)[0] == 204
    assert _verify(team, bob)[0] == 204  # 没有到期的会话与令牌都恢复
    assert team.req("GET", "/api/auth/verify", headers=bearer)[0] == 204
    assert team.login(username="bob", password=PW)[0] == 204
    assert "disabled" not in json.loads(Path(users["AUTH_USERS_FILE"]).read_text())["users"]["bob"]


def test_disable_error_codes(team, users):
    ids = _ids(users)
    alice = _admin(team)
    assert _err(team.req("POST", ACCOUNTS_URL + "/disable", {"user": ids["alice"]}, cookie=alice)) == (409, "cannot_disable_self")
    for path in ("/disable", "/enable"):
        for bad in ("u_nobody", None, 7, ["x"]):
            assert _err(team.req("POST", ACCOUNTS_URL + path, {"user": bad}, cookie=alice)) == (404, "no_such_member")
    assert team.req("POST", ACCOUNTS_URL + "/enable", {"user": ids["alice"]}, cookie=alice)[0] == 204


def test_disabled_login_counts_toward_throttle(team, users):
    ids = _ids(users)
    alice = _admin(team)
    team.req("POST", ACCOUNTS_URL + "/disable", {"user": ids["bob"]}, cookie=alice)
    codes = [team.login(username="bob", password=PW)[0] for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429


def test_admin_resets_member_password(team, users):
    ids = _ids(users)
    alice = _admin(team)
    _, bob = team.login(username="bob", password=PW)
    token = json.loads(team.req("POST", "/api/auth/tokens", {"scope": "read"}, cookie=bob)[2])["token"]
    bearer = {"Authorization": f"Bearer {token}", "X-Original-URI": "/api/core/views/tree", "X-Original-Method": "GET"}
    path = ACCOUNTS_URL + "/password"
    assert _err(team.req("POST", path, {"user": ids["alice"], "password": "whatever-123"}, cookie=alice)) == (409, "use_own_password_change")
    assert _err(team.req("POST", path, {"user": "u_nobody", "password": "whatever-123"}, cookie=alice)) == (404, "no_such_member")
    assert _err(team.req("POST", path, {"user": ids["bob"], "password": "short"}, cookie=alice)) == (422, "weak_password")
    assert team.req("POST", path, {"user": ids["bob"], "password": "reset-pass-9"}, cookie=alice)[0] == 204
    assert _verify(team, bob)[0] == 401  # 本进程立刻刷新：会话与令牌都死
    assert team.req("GET", "/api/auth/verify", headers=bearer)[0] == 401
    assert team.login(username="bob", password=PW)[0] == 401
    assert team.login(username="bob", password="reset-pass-9")[0] == 204


def test_own_password_change(team, users):
    path = "/api/auth/password"
    alice = _admin(team)
    _, bob = team.login(username="bob", password=PW)
    assert _err(team.req("POST", path, {"old": PW, "new": "brand-new-pass"})) == (401, "not_logged_in")
    assert _raw_post(team, path, "{}", cookie=bob, ctype="text/plain")[0] == 415
    assert _err(team.req("POST", path, {"old": "nope-nope-1", "new": "brand-new-pass"}, cookie=bob)) == (403, "wrong_password")
    assert _err(team.req("POST", path, {"old": PW, "new": "short"}, cookie=bob)) == (422, "weak_password")
    assert _err(team.req("POST", path, {"old": 5, "new": "brand-new-pass"}, cookie=bob)) == (403, "wrong_password")
    status, h, body = team.req("POST", path, {"old": PW, "new": "brand-new-pass"}, cookie=bob)
    assert (status, body) == (204, b"")
    assert h["Set-Cookie"].startswith("cockpit_session=;") and "Max-Age=0" in h["Set-Cookie"]
    assert _verify(team, bob)[0] == 401  # 旧会话死
    assert team.login(username="bob", password=PW)[0] == 401
    assert team.login(username="bob", password="brand-new-pass")[0] == 204
    # 管理员（开了团队功能）改自己的密码：两条 cookie 都清
    status, h, _ = team.req("POST", path, {"old": PW, "new": "alice-new-pass"}, cookie=alice)
    assert status == 204 and h["Set-Cookie"].startswith("cockpit_session=;")
    status, _, _ = team.req("GET", "/api/auth/team", cookie=alice)
    assert status == 401


def test_passwords_with_a_lone_surrogate_do_not_crash(team, users):
    """JSON 里能写出落单的代理项；建账号、重设、自己改、登录都不能因此断连接或回 5xx（审核查出）。"""
    alice = _admin(team)
    odd = "\ud800aaaaaaaa"
    status, _, body = team.req("POST", "/api/auth/team/accounts", {"name": "carol", "password": odd}, cookie=alice)
    assert status == 201
    status, carol = team.login(username="carol", password=odd)
    assert status == 204
    assert team.login(username="carol", password="\ud801aaaaaaaa")[0] == 401
    assert _err(team.req("POST", "/api/auth/password", {"old": "\ud801aaaaaaaa", "new": "brand-new-pass"}, cookie=carol)) == (403, "wrong_password")
    assert team.req("POST", "/api/auth/password", {"old": odd, "new": "brand-new-pass"}, cookie=carol)[0] == 204
    ids = _ids(users)
    assert team.req("POST", "/api/auth/team/accounts/password", {"user": ids["bob"], "password": odd}, cookie=alice)[0] == 204
    assert team.login(username="bob", password=odd)[0] == 204


def test_own_password_wrong_old_counts_toward_throttle(team, users):
    _, bob = team.login(username="bob", password=PW)
    codes = [team.req("POST", "/api/auth/password", {"old": "nope-nope-1", "new": "brand-new-pass"}, cookie=bob)[0]
             for _ in range(11)]
    assert codes[:10] == [403] * 10 and codes[10] == 429
    # 限次先于验密码：超限后连对的旧密码也是 429
    assert team.req("POST", "/api/auth/password", {"old": PW, "new": "brand-new-pass"}, cookie=bob)[0] == 429
    assert team.login(username="bob", password=PW)[0] == 429  # 与登录共用额度


def test_own_password_shared_identity_has_no_account(tmp_path, users):
    s = Stub({**users, "AUTH_PASSWORD": PW, "AUTH_TEAM_ADMINS": "alice"})
    try:
        _, cookie = s.login(password=PW)
        assert _err(s.req("POST", "/api/auth/password", {"old": PW, "new": "brand-new-pass"}, cookie=cookie)) == (403, "no_account")
        assert _err(s.req("POST", ACCOUNTS_URL, {"name": "x1", "password": "brand-new-pass"}, cookie=cookie)) == (403, "not_team_admin")
    finally:
        s.stop()


def test_feature_off_only_own_password_is_new(stub, users):
    ids = _ids(users)
    _, alice = stub.login(username="alice", password=PW)
    for path in ADMIN_ENDPOINTS:
        assert _err(stub.req("POST", path, {"name": "carol", "password": "carol-pass-1", "user": ids["bob"]},
                             cookie=alice)) == (403, "not_team_admin")
    assert "carol" not in json.loads(Path(users["AUTH_USERS_FILE"]).read_text())["users"]
    # 登录、登出的 Set-Cookie 与以前一样只有一条
    status, h, _ = stub.req("POST", "/api/auth/logout")
    assert status == 204 and h["Set-Cookie"].count("cockpit_session") == 1
    status, h, _ = stub.req("POST", "/api/auth/password", {"old": PW, "new": "brand-new-pass"}, cookie=alice)
    assert status == 204 and "cockpit_session_view" not in h["Set-Cookie"]


def test_no_accounts_file_means_no_admin_and_no_account(tmp_path):
    s = Stub({"AUTH_PASSWORD": PW, "AUTH_TEAM_ADMINS": "alice"})
    try:
        _, cookie = s.login(password=PW)
        for path in ADMIN_ENDPOINTS:
            assert _err(s.req("POST", path, {}, cookie=cookie)) == (403, "not_team_admin")
        assert _err(s.req("POST", "/api/auth/password", {"old": PW, "new": "brand-new-pass"}, cookie=cookie)) == (403, "no_account")
    finally:
        s.stop()


def test_cli_disable_enable_users(users):
    assert _cli(users, "users").stdout.splitlines()[0].split("\t")[0] == "alice"
    assert all(len(line.split("\t")) == 2 for line in _cli(users, "users").stdout.splitlines())
    assert _cli(users, "disable", "bob").returncode == 0
    rows = {l.split("\t")[0]: l.split("\t") for l in _cli(users, "users").stdout.splitlines()}
    assert rows["bob"][2] == "disabled" and len(rows["alice"]) == 2
    assert _cli(users, "enable", "bob").returncode == 0
    assert all(len(l.split("\t")) == 2 for l in _cli(users, "users").stdout.splitlines())
    assert _cli(users, "disable", "nobody").returncode != 0


def test_cli_disable_takes_effect_in_running_server(stub, users):
    _, bob = stub.login(username="bob", password=PW)
    assert _cli(users, "disable", "bob").returncode == 0
    time.sleep(2.6)
    assert _verify(stub, bob)[0] == 401
    assert stub.login(username="bob", password=PW)[0] == 401


# ── 首次登录必须改密码（v1.9）────────────────────────────────────────

PW_LOGIN_CARD = "carol-pass-1"


def _carol(team):
    """管理员建账号 carol；返回 (管理员 cookie, carol 的 cookie, carol 的 id)。"""
    alice = _admin(team)
    carol_id = json.loads(_create(team, alice, "carol", PW_LOGIN_CARD)[2])["user"]["id"]
    return alice, team.login(username="carol", password=PW_LOGIN_CARD)[1], carol_id


def test_created_account_must_change_password_first(team, users):
    alice, carol, carol_id = _carol(team)
    assert team.login(username="carol", password=PW_LOGIN_CARD)[0] == 204
    status, _, body = team.req("GET", "/api/auth/me", cookie=carol)
    assert status == 200 and json.loads(body) == {"ok": True, "user": {"id": carol_id, "name": "carol"}, "mustChangePassword": True}
    assert _verify(team, carol)[0] == 401
    for path in ("/api/auth/tokens", "/api/auth/tokens/revoke", "/api/auth/team/view", *ADMIN_ENDPOINTS):
        assert _err(team.req("POST", path, {"scope": "read", "tokenId": "0" * 16}, cookie=carol)) == (403, "password_change_required"), path
    for path in ("/api/auth/tokens", "/api/auth/team"):
        assert _err(team.req("GET", path, cookie=carol)) == (403, "password_change_required"), path
    # 同一个密码：422 same_password；弱密码照旧；旧密码错照旧
    assert _err(team.req("POST", "/api/auth/password", {"old": PW_LOGIN_CARD, "new": PW_LOGIN_CARD}, cookie=carol)) == (422, "same_password")
    assert _err(team.req("POST", "/api/auth/password", {"old": PW_LOGIN_CARD, "new": "short"}, cookie=carol)) == (422, "weak_password")
    assert _err(team.req("POST", "/api/auth/password", {"old": "nope-nope-1", "new": "brand-new-pass"}, cookie=carol)) == (403, "wrong_password")
    assert _verify(team, carol)[0] == 401
    assert team.req("POST", "/api/auth/password", {"old": PW_LOGIN_CARD, "new": "brand-new-pass"}, cookie=carol)[0] == 204
    assert MUST_KEY not in json.loads(Path(users["AUTH_USERS_FILE"]).read_text())["users"]["carol"]
    assert team.login(username="carol", password=PW_LOGIN_CARD)[0] == 401
    status, fresh = team.login(username="carol", password="brand-new-pass")
    assert status == 204 and _verify(team, fresh)[0] == 204
    assert team.req("POST", "/api/auth/tokens", {"scope": "read"}, cookie=fresh)[0] == 201
    _, _, body = team.req("GET", "/api/auth/me", cookie=fresh)
    assert MUST_KEY not in json.loads(body)


MUST_KEY = "mustChangePassword"


def test_logout_works_while_flagged(team, users):
    _, carol, _ = _carol(team)
    assert team.req("POST", "/api/auth/logout", cookie=carol)[0] == 204


def test_same_password_is_refused_for_everyone(stub):
    _, alice = stub.login(username="alice", password=PW)
    assert _err(stub.req("POST", "/api/auth/password", {"old": PW, "new": PW}, cookie=alice)) == (422, "same_password")
    assert _verify(stub, alice)[0] == 204


def test_admin_reset_sets_flag_again_and_kills_device_tokens(team, users):
    ids = _ids(users)
    alice = _admin(team)
    _, bob = team.login(username="bob", password=PW)
    token = json.loads(team.req("POST", "/api/auth/tokens", {"scope": "read"}, cookie=bob)[2])["token"]
    bearer = {"Authorization": f"Bearer {token}", "X-Original-URI": "/api/core/views/tree", "X-Original-Method": "GET"}
    assert team.req("GET", "/api/auth/verify", headers=bearer)[0] == 204
    assert team.req("POST", ACCOUNTS_URL + "/password", {"user": ids["bob"], "password": "reset-pass-1"}, cookie=alice)[0] == 204
    assert team.req("GET", "/api/auth/verify", headers=bearer)[0] == 401
    status, bob = team.login(username="bob", password="reset-pass-1")
    assert status == 204 and _verify(team, bob)[0] == 401
    assert json.loads(team.req("GET", "/api/auth/me", cookie=bob)[2])[MUST_KEY] is True


def test_flag_kills_device_tokens_even_without_a_session_salt_change(team, users):
    """命令行 passwd --must-change 也换盐，所以直接改文件里的标记来验「令牌 401」这一条。"""
    _, bob = team.login(username="bob", password=PW)
    token = json.loads(team.req("POST", "/api/auth/tokens", {"scope": "read"}, cookie=bob)[2])["token"]
    bearer = {"Authorization": f"Bearer {token}", "X-Original-URI": "/api/core/views/tree", "X-Original-Method": "GET"}
    path = Path(users["AUTH_USERS_FILE"])
    data = json.loads(path.read_text())
    data["users"]["bob"][MUST_KEY] = True
    path.write_text(json.dumps(data))
    time.sleep(2.6)
    assert team.req("GET", "/api/auth/verify", headers=bearer)[0] == 401
    assert _verify(team, bob)[0] == 401
    del data["users"]["bob"][MUST_KEY]
    path.write_text(json.dumps(data))
    time.sleep(2.6)
    assert team.req("GET", "/api/auth/verify", headers=bearer)[0] == 204


def test_cli_must_change_options_and_users_listing(users):
    assert _cli(users, "adduser", "dave", "--must-change").returncode == 0
    assert _cli(users, "adduser", "erin", "--must-change", "--id", "u_erin").returncode == 0
    rows = {l.split("\t")[0]: l.split("\t") for l in _cli(users, "users").stdout.splitlines()}
    assert rows["dave"] == ["dave", rows["dave"][1], "", MUST_KEY] and rows["erin"][1] == "u_erin"
    assert len(rows["alice"]) == 2
    assert _cli(users, "disable", "dave").returncode == 0
    assert {l.split("\t")[0]: l.split("\t") for l in _cli(users, "users").stdout.splitlines()}["dave"][2:] == ["disabled", MUST_KEY]
    assert _cli(users, "passwd", "alice", "--must-change").returncode == 0
    assert json.loads(Path(users["AUTH_USERS_FILE"]).read_text())["users"]["alice"][MUST_KEY] is True
    assert _cli(users, "passwd", "alice").returncode == 0
    assert MUST_KEY not in json.loads(Path(users["AUTH_USERS_FILE"]).read_text())["users"]["alice"]
    assert _cli(users, "passwd", "dave").returncode == 0  # 不带选项 = 去掉
    assert MUST_KEY not in json.loads(Path(users["AUTH_USERS_FILE"]).read_text())["users"]["dave"]


def test_cli_with_only_the_option_prints_usage(users):
    r = _cli(users, "--must-change")
    assert r.returncode != 0 and "Traceback" not in r.stderr and "--must-change" in r.stderr


def test_disable_and_enable_leave_the_flag_and_a_disabled_flagged_account_cannot_log_in(team, users):
    alice, carol, carol_id = _carol(team)
    assert team.req("POST", ACCOUNTS_URL + "/disable", {"user": carol_id}, cookie=alice)[0] == 204
    assert team.login(username="carol", password=PW_LOGIN_CARD)[0] == 401
    assert team.req("POST", ACCOUNTS_URL + "/enable", {"user": carol_id}, cookie=alice)[0] == 204
    status, carol = team.login(username="carol", password=PW_LOGIN_CARD)
    assert status == 204 and _verify(team, carol)[0] == 401
    assert json.loads(team.req("GET", "/api/auth/me", cookie=carol)[2])[MUST_KEY] is True


def test_flagged_admin_gets_403_everywhere_and_its_view_cookie_dies(team, users):
    session, both, ids = _start_viewing(team, users)
    assert _verify(team, both)[1].get("X-Nexus-Tenant") == ids["bob"]
    # 命令行：重设管理员密码并置标记（盐换了，旧会话也死——重新登录拿一个有标记的会话）
    assert _cli(users, "passwd", "alice", "--must-change").returncode == 0
    time.sleep(2.6)
    assert _verify(team, both)[0] == 401
    _, alice = team.login(username="alice", password=PW)
    assert _verify(team, alice)[0] == 401
    for path in ADMIN_ENDPOINTS + ("/api/auth/team/view", "/api/auth/tokens"):
        assert _err(team.req("POST", path, {"user": ids["bob"]}, cookie=alice)) == (403, "password_change_required"), path
    assert _err(team.req("GET", "/api/auth/team", cookie=alice)) == (403, "password_change_required")
    # 看成员 cookie 本身（用改密码前签发的）也不再被认
    assert "viewing" not in json.loads(team.req("GET", "/api/auth/me", cookie=f"{alice}; {both.split('; ')[1]}")[2])


def test_unflagged_me_and_verify_are_byte_identical_to_v18(team, users):
    ids = _ids(users)
    _, alice = team.login(username="alice", password=PW)
    status, _, body = team.req("GET", "/api/auth/me", cookie=alice)
    assert status == 200 and body == b'{"ok":true,"user":{"id":"%s","name":"alice"}}' % ids["alice"].encode()
    assert _verify(team, alice)[0] == 204 and _verify(team, alice)[1].get("X-Nexus-Tenant") == ids["alice"]


def test_flag_set_by_another_process_takes_effect_within_reload_every(stub, users):
    _, bob = stub.login(username="bob", password=PW)
    assert _verify(stub, bob)[0] == 204
    data = json.loads(Path(users["AUTH_USERS_FILE"]).read_text())
    data["users"]["bob"][MUST_KEY] = True
    Path(users["AUTH_USERS_FILE"]).write_text(json.dumps(data))
    time.sleep(2.6)
    assert _verify(stub, bob)[0] == 401
    assert json.loads(stub.req("GET", "/api/auth/me", cookie=bob)[2])[MUST_KEY] is True


# ── 管理端口与员工端口（v1.10）────────────────────────────────────────

PORT_HEADER = "X-Nexus-Port"
ADMIN_SIDE, EMPLOYEE_SIDE = "admin", "employee"
ADMIN_SESSION, ADMIN_VIEW = "cockpit_admin_session", "cockpit_admin_session_view"
EMPLOYEE_SESSION = "cockpit_session"
SHARED_PW = "shared-pass-1"
NOT_FOUND = (404, {"ok": False, "error": "not_found"})
PORT_ENV = {"AUTH_ADMIN_BIND": "127.0.0.1:8831", "AUTH_EMPLOYEE_BIND": "0.0.0.0:8080"}


def _side_raw(stub, side, method, path, body=None, cookie="", headers=()):
    """带（或不带）端口头发请求；返回 (状态码, 全部响应头的列表, 体)。side 可以是一串原始头值的列表（测重复头）。"""
    c = http.client.HTTPConnection("127.0.0.1", stub.port, timeout=10)
    c.putrequest(method, path, skip_accept_encoding=True)
    for value in ([] if side is None else side if isinstance(side, list) else [side]):
        c.putheader(PORT_HEADER, value)
    if cookie:
        c.putheader("Cookie", cookie)
    for k, v in headers:
        c.putheader(k, v)
    raw = json.dumps(body).encode() if body is not None else b""
    if body is not None:
        c.putheader("Content-Type", "application/json")
    c.putheader("Content-Length", str(len(raw)))
    c.endheaders(raw)
    r = c.getresponse()
    out = r.status, r.getheaders(), r.read()
    c.close()
    return out


def _cookie_names(resp):
    return [v.split("=", 1)[0] for k, v in resp[1] if k.lower() == "set-cookie"]


def _json_of(resp):
    return json.loads(resp[2]) if resp[2] else None


def _in(stub, side, user=None, password=PW):
    """在这一边登录；返回 (状态码, 会话 cookie 的 name=value 串, 整个响应)。"""
    resp = _side_raw(stub, side, "POST", "/api/auth/login", {"username": user, "password": password} if user else {"password": password})
    first = next((v.split(";")[0] for k, v in resp[1] if k.lower() == "set-cookie"), "")
    return resp[0], first, resp


def _check(stub, side, cookie, method="GET", uri="/admin/", headers=()):
    resp = _side_raw(stub, side, "GET", "/api/auth/verify", cookie=cookie,
                     headers=[("X-Original-Method", method), ("X-Original-URI", uri), *headers])
    return resp[0], {k: v for k, v in resp[1]}


def _rename(cookie, name):
    return f"{name}={cookie.partition('=')[2]}"


@pytest.fixture
def ports(users):
    s = Stub({**users, "AUTH_TEAM_ADMINS": "alice", "AUTH_PASSWORD": SHARED_PW, **PORT_ENV})
    yield s
    s.stop()


def test_without_a_recognised_port_everything_is_v19(ports, users):
    def sequence(side):
        out = []
        for user, pw in (("alice", PW), ("bob", PW), (None, SHARED_PW)):
            status, cookie, resp = _in(ports, side, user, pw)
            out.append((status, _cookie_names(resp), resp[2]))
            if status == 204:
                out.append(_check(ports, side, cookie, "GET", "/api/core/views/tree")[0])
                me = _side_raw(ports, side, "GET", "/api/auth/me", cookie=cookie)
                out.append((me[0], me[2]))
                team = _side_raw(ports, side, "GET", "/api/auth/team", cookie=cookie)
                out.append((team[0], team[2]))
                tokens = _side_raw(ports, side, "GET", "/api/auth/tokens", cookie=cookie)
                out.append(tokens[0])
        out.append(_json_of(_side_raw(ports, side, "GET", "/api/auth/health")))
        return out

    for raw in (None, "Admin", "admin, employee"):  # 口令错：同一个 401（只数 3 次，不碰限次）
        assert _in(ports, raw, "bob", "wrong-pass-9")[0] == 401
    baseline = sequence(None)
    assert baseline[0] == (204, [EMPLOYEE_SESSION, EMPLOYEE_SESSION + "_view"], b"")
    health = baseline[-1]
    assert health["sharedPassword"] is True and health["anonymousReport"] is False
    for raw in ("Admin", "ADMIN", "Employee", "other", "", "admin, employee", "admin,employee", "employee ,admin"):
        assert sequence(raw) == baseline, raw
    # 同名头出现两次也不算（哪怕两次值一样）
    assert sequence(["admin", "admin"]) == baseline
    assert sequence(["employee", "admin"]) == baseline


def test_surrounding_whitespace_in_port_value_is_stripped(ports):
    assert _in(ports, "  admin\t", "alice")[0] == 204
    assert _in(ports, " employee ", "bob")[0] == 204
    assert _in(ports, " employee ", "alice")[0] == 403


def test_login_table_by_side(ports):
    for side, user, want in [
        (EMPLOYEE_SIDE, "bob", 204), (EMPLOYEE_SIDE, None, 204), (EMPLOYEE_SIDE, "alice", 403),
        (ADMIN_SIDE, "alice", 204), (ADMIN_SIDE, "bob", 403), (ADMIN_SIDE, None, 403),
    ]:
        status, _, resp = _in(ports, side, user, SHARED_PW if user is None else PW)
        assert status == want, (side, user)
        if want == 403:
            assert "Set-Cookie" not in {k for k, _ in resp[1]} and not _cookie_names(resp), (side, user)
            assert resp[2] and ("application/json" in dict(resp[1])["Content-Type"])
    assert _json_of(_in(ports, EMPLOYEE_SIDE, "alice")[2]) == {"ok": False, "error": "admin_account", "port": 8831}
    assert _json_of(_in(ports, ADMIN_SIDE, "bob")[2]) == {"ok": False, "error": "employee_account", "port": 8080}
    assert _json_of(_in(ports, ADMIN_SIDE, None, SHARED_PW)[2]) == {"ok": False, "error": "employee_account", "port": 8080}
    # 用户名不分大小写、两端空白去掉，类别照样认得出
    assert _in(ports, EMPLOYEE_SIDE, " ALICE ")[0] == 403
    # 管理端口登录成功：管理端口的两个名字，别的名字一个也没有
    assert _cookie_names(_in(ports, ADMIN_SIDE, "alice")[2]) == [ADMIN_SESSION, ADMIN_VIEW]
    assert _cookie_names(_in(ports, EMPLOYEE_SIDE, "bob")[2]) == [EMPLOYEE_SESSION]
    assert _cookie_names(_in(ports, EMPLOYEE_SIDE, None, SHARED_PW)[2]) == [EMPLOYEE_SESSION]


def test_wrong_password_is_401_on_both_sides_for_both_kinds(ports):
    for side in (ADMIN_SIDE, EMPLOYEE_SIDE):
        for user in ("alice", "bob", "nobody", None):
            status, _, resp = _in(ports, side, user, "wrong-pass-9")
            assert (status, resp[2], _cookie_names(resp)) == (401, b"", []), (side, user)


def test_wrong_side_logins_are_not_counted_by_the_throttle(ports):
    for _ in range(12):
        assert _in(ports, EMPLOYEE_SIDE, "alice")[0] == 403
        assert _in(ports, ADMIN_SIDE, "bob")[0] == 403
        assert _in(ports, ADMIN_SIDE, None, SHARED_PW)[0] == 403
    assert _in(ports, EMPLOYEE_SIDE, "bob")[0] == 204
    assert _in(ports, ADMIN_SIDE, "alice")[0] == 204
    # 口令错照旧计数：到 10 次就 429（哪一边都一样）
    for _ in range(10):
        assert _in(ports, ADMIN_SIDE, "alice", "wrong-pass-9")[0] == 401
    assert _in(ports, ADMIN_SIDE, "alice")[0] == 429


@pytest.mark.parametrize("bind,want", [
    ("127.0.0.1:8831", 8831), ("[::1]:9000", 9000), (" 0.0.0.0:65535 ", 65535), ("host:1", 1),
    ("", None), ("8831", 8831), ("127.0.0.1:", None), ("127.0.0.1:0", None), ("127.0.0.1:65536", None),
    ("127.0.0.1:80a", None), ("127.0.0.1:-5", None), ("127.0.0.1:+5", None), ("127.0.0.1:٣٣", None),
    ("127.0.0.1:8831:", None), ("garbage", None),
])
def test_port_number_comes_from_the_text_after_the_last_colon(users, bind, want):
    s = Stub({**users, "AUTH_TEAM_ADMINS": "alice", "AUTH_ADMIN_BIND": bind, "AUTH_EMPLOYEE_BIND": bind})
    try:
        assert _json_of(_in(s, EMPLOYEE_SIDE, "alice")[2]) == {"ok": False, "error": "admin_account", "port": want}
        assert _json_of(_in(s, ADMIN_SIDE, "bob")[2]) == {"ok": False, "error": "employee_account", "port": want}
    finally:
        s.stop()


def test_port_is_null_when_binds_are_unset(team):
    assert _json_of(_in(team, EMPLOYEE_SIDE, "alice")[2])["port"] is None
    assert _json_of(_in(team, ADMIN_SIDE, "bob")[2])["port"] is None


def test_each_side_reads_only_its_own_cookie_name(ports):
    _, admin_cookie, _ = _in(ports, ADMIN_SIDE, "alice")
    _, bob_cookie, _ = _in(ports, EMPLOYEE_SIDE, "bob")
    assert admin_cookie.startswith(ADMIN_SESSION + "=") and bob_cookie.startswith(EMPLOYEE_SESSION + "=")
    assert _check(ports, ADMIN_SIDE, admin_cookie)[0] == 204
    assert _check(ports, EMPLOYEE_SIDE, bob_cookie)[0] == 204
    # 一边的 cookie 带到另一边 = 没带
    assert _check(ports, EMPLOYEE_SIDE, admin_cookie)[0] == 401
    assert _check(ports, ADMIN_SIDE, bob_cookie)[0] == 401
    # 把有效的会话值换个名字塞给另一边：签名对，但账号类别不属于那一边
    assert _check(ports, EMPLOYEE_SIDE, _rename(admin_cookie, EMPLOYEE_SESSION))[0] == 401
    assert _check(ports, ADMIN_SIDE, _rename(bob_cookie, ADMIN_SESSION))[0] == 401
    for side, cookie in ((EMPLOYEE_SIDE, _rename(admin_cookie, EMPLOYEE_SESSION)), (ADMIN_SIDE, _rename(bob_cookie, ADMIN_SESSION))):
        assert _side_raw(ports, side, "GET", "/api/auth/me", cookie=cookie)[0] == 401
    # 共享口令的会话塞进管理端口的名字：同样不行
    _, shared, _ = _in(ports, EMPLOYEE_SIDE, None, SHARED_PW)
    assert _check(ports, ADMIN_SIDE, _rename(shared, ADMIN_SESSION))[0] == 401
    # 两个 cookie 都带着：各看各的
    both = f"{admin_cookie}; {bob_cookie}"
    ids = _ids(ports.env)
    assert _check(ports, ADMIN_SIDE, both)[1]["X-Nexus-Tenant"] == ids["alice"]
    assert _check(ports, EMPLOYEE_SIDE, both)[1]["X-Nexus-Tenant"] == ids["bob"]
    for side, name in ((ADMIN_SIDE, "alice"), (EMPLOYEE_SIDE, "bob")):
        assert _json_of(_side_raw(ports, side, "GET", "/api/auth/me", cookie=both))["user"]["name"] == name


def test_cookie_attributes_are_unchanged_on_the_admin_side(users):
    s = Stub({**users, "AUTH_TEAM_ADMINS": "alice", "AUTH_BASE_PATH": "/Cockpit/"})
    try:
        resp = _in(s, ADMIN_SIDE, "alice")[2]
        sets = [v for k, v in resp[1] if k.lower() == "set-cookie"]
        assert sets[0].startswith(ADMIN_SESSION + "=") and "Path=/Cockpit/;" in sets[0] and "HttpOnly" in sets[0]
        assert "SameSite=Lax" in sets[0] and "Max-Age=2592000" in sets[0]
        assert sets[1].startswith(ADMIN_VIEW + "=;") and "Max-Age=0" in sets[1]
    finally:
        s.stop()


def _mint_token(ports, user, scope="write"):
    """没带端口头登录、发一个设备令牌（端口规则对它不起作用，所以管理员账号也发得出来）。"""
    _, cookie, _ = _in(ports, None, user)
    status, _, data = ports.req("POST", "/api/auth/tokens", {"scope": scope}, cookie=cookie)
    assert status == 201
    return json.loads(data)["token"]


def test_employee_side_verify(ports, users):
    ids = _ids(users)
    _, alice_noport, _ = _in(ports, None, "alice")
    admin_token, bob_token = _mint_token(ports, "alice"), _mint_token(ports, "bob")
    _, shared, _ = _in(ports, None, None, SHARED_PW)
    shared_token = json.loads(ports.req("POST", "/api/auth/tokens", {}, cookie=shared)[2])["token"]
    api = [("X-Original-Method", "GET"), ("X-Original-URI", "/api/core/views/tree")]

    def bearer(side, token, extra=()):
        return _side_raw(ports, side, "GET", "/api/auth/verify", headers=[("Authorization", f"Bearer {token}"), *api, *extra])

    # 管理员账号的会话（原来的名字）与它名下的设备令牌：401；没有端口头时仍是 v1.9 的 204
    assert _check(ports, None, alice_noport, "GET", "/api/core/views/tree")[0] == 204
    assert _check(ports, EMPLOYEE_SIDE, alice_noport, "GET", "/api/core/views/tree")[0] == 401
    assert bearer(None, admin_token)[0] == 204 and bearer(EMPLOYEE_SIDE, admin_token)[0] == 401
    # 员工与共享口令身份：与 v1.9 一样
    _, bob, _ = _in(ports, EMPLOYEE_SIDE, "bob")
    assert _check(ports, EMPLOYEE_SIDE, bob, "GET", "/api/core/views/tree")[1]["X-Nexus-Tenant"] == ids["bob"]
    assert _check(ports, EMPLOYEE_SIDE, bob, "GET", "/hive/")[0] == 204
    status, hdrs = _check(ports, EMPLOYEE_SIDE, shared, "GET", "/hive/")
    assert status == 204 and "X-Nexus-Tenant" not in hdrs
    for token, tenant in ((bob_token, ids["bob"]), (shared_token, None)):
        resp = bearer(EMPLOYEE_SIDE, token)
        assert resp[0] == 204 and dict(resp[1]).get("X-Nexus-Tenant") == tenant
    assert _side_raw(ports, EMPLOYEE_SIDE, "GET", "/api/auth/verify", headers=[
        ("Authorization", f"Bearer {bob_token}"), ("X-Original-Method", "GET"), ("X-Original-URI", "/hive/")])[0] == 401
    # 看成员 cookie 在员工端口上不读：员工的会话带着别人签的看成员 cookie，还是自己的租户
    _, alice_view = _start_viewing_no_port(ports, users)
    both = f"{bob}; {alice_view}"
    assert _check(ports, EMPLOYEE_SIDE, both, "GET", "/api/core/views/tree")[1]["X-Nexus-Tenant"] == ids["bob"]
    # 管理员的会话 + 它的看成员 cookie 带到员工端口：401，不是成员的数据
    assert _check(ports, EMPLOYEE_SIDE, f"{alice_noport}; {alice_view}", "GET", "/api/core/views/tree")[0] == 401


def _start_viewing_no_port(ports, users):
    """没带端口头：alice 登录并看 bob；返回 (会话, 看成员 cookie 的 name=value)。"""
    _, session, _ = _in(ports, None, "alice")
    status, h, _ = ports.req("POST", "/api/auth/team/view", {"user": _ids(users)["bob"]}, cookie=session)
    assert status == 204
    return session, h["Set-Cookie"].split(";")[0]


def test_employee_side_anonymous_report_is_unchanged(tmp_path):
    s = Stub({"AUTH_PASSWORD": PW})
    try:
        report = [("X-Original-Method", "POST"), ("X-Original-URI", "/api/core/agents/start")]
        for side in (None, EMPLOYEE_SIDE):
            resp = _side_raw(s, side, "GET", "/api/auth/verify", headers=report)
            assert resp[0] == 204 and dict(resp[1]).get("X-Nexus-Anonymous") == "1", side
        # 管理端口：匿名上报一律 401
        assert _side_raw(s, ADMIN_SIDE, "GET", "/api/auth/verify", headers=report)[0] == 401
        # 共享口令在管理端口登不进，健康检查也不再提供它
        assert _in(s, ADMIN_SIDE, None)[0] == 403
        health = _json_of(_side_raw(s, ADMIN_SIDE, "GET", "/api/auth/health"))
        assert health == {"status": "ok", "accounts": False, "sharedPassword": False, "anonymousReport": False}
        assert _json_of(_side_raw(s, EMPLOYEE_SIDE, "GET", "/api/auth/health")) == {
            "status": "ok", "accounts": False, "sharedPassword": True, "anonymousReport": True}
        assert _json_of(_side_raw(s, None, "GET", "/api/auth/health")) == _json_of(_side_raw(s, EMPLOYEE_SIDE, "GET", "/api/auth/health"))
    finally:
        s.stop()


def test_health_on_the_admin_side_with_accounts(ports):
    admin = _json_of(_side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/health"))
    assert admin == {"status": "ok", "accounts": True, "sharedPassword": False, "anonymousReport": False}
    for side in (EMPLOYEE_SIDE, None):
        assert _json_of(_side_raw(ports, side, "GET", "/api/auth/health")) == {
            "status": "ok", "accounts": True, "sharedPassword": True, "anonymousReport": False}


ADMIN_PAGES = ["/admin/", "/admin/index.html", "/admin", "/admin/?x=1", "/admin/a/b.js", "/admin/%61.js"]
NOT_ADMIN_PAGES = [
    "/", "/hive/", "/api/core/views/tree", "/__cockpit/current", "/api/auth/me", "/api/agent/x", "/api/mcp/x", "/login/",
    "/administrator/", "/Admin/", "/admin.html", "/xadmin/", "/admin%2e/", "",
    # 网关会改写的写法
    "/admin/../hive/", "/admin/%2e%2e/api/core/x", "/admin/%2E%2E/hive/", "//admin/", "/admin//x", "/admin/./x", "/admin/..",
    "/admin\\x", "/admin/%5cx", "/hive/../admin/", "/./admin/", "admin/", "http://127.0.0.1/admin/",
]


def test_admin_side_without_viewing_only_opens_admin_pages(ports, users):
    ids = _ids(users)
    _, alice, _ = _in(ports, ADMIN_SIDE, "alice")
    for uri in ADMIN_PAGES:
        for method in ("GET", "HEAD"):
            status, h = _check(ports, ADMIN_SIDE, alice, method, uri)
            assert (status, h.get("X-Nexus-Tenant"), "X-Nexus-Scope" in h) == (204, ids["alice"], False), (method, uri)
        for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS", "get"):
            assert _check(ports, ADMIN_SIDE, alice, method, uri)[0] == 403, (method, uri)
    for uri in NOT_ADMIN_PAGES:
        for method in ("GET", "HEAD", "POST"):
            assert _check(ports, ADMIN_SIDE, alice, method, uri)[0] == 403, (method, uri)
    # 网关没转方法 / 地址
    assert _side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/verify", cookie=alice, headers=[("X-Original-URI", "/admin/")])[0] == 403
    assert _side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/verify", cookie=alice, headers=[("X-Original-Method", "GET")])[0] == 403
    assert _side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/verify", cookie=alice)[0] == 403


def test_admin_side_double_encoded_and_semicolon_paths_stay_admin_pages(ports, users):
    """解一遍之后仍在 <前缀>admin/ 下、没有点段的写法：nginx 也把它们送到 admin/ 那一段（静态页），这里照 admin 页答。
    解一遍就出现点段的（%2e%2e、..%2f）在上一条里已经是 403。"""
    ids = _ids(users)
    _, alice, _ = _in(ports, ADMIN_SIDE, "alice")
    for uri in ("/admin/%252e%252e/hive/", "/admin/..;/hive/", "/admin/a%3Fb"):
        status, h = _check(ports, ADMIN_SIDE, alice, "GET", uri)
        assert (status, h.get("X-Nexus-Tenant")) == (204, ids["alice"]), uri


def test_a_disabled_admin_is_refused_on_the_admin_side(ports, users):
    _, alice, _ = _in(ports, ADMIN_SIDE, "alice")
    assert _check(ports, ADMIN_SIDE, alice)[0] == 204
    assert _cli(users, "disable", "alice").returncode == 0
    time.sleep(2.6)
    assert _check(ports, ADMIN_SIDE, alice)[0] == 401
    assert _side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/team", cookie=alice)[0] in (401, 403)
    assert _in(ports, ADMIN_SIDE, "alice")[0] == 401


def test_admin_side_refuses_any_authorization_header(ports, users):
    _, alice, _ = _in(ports, ADMIN_SIDE, "alice")
    _, bob, _ = _in(ports, EMPLOYEE_SIDE, "bob")
    tokens = [_mint_token(ports, "bob"), _mint_token(ports, "alice"), "hct2.garbage"]
    time.sleep(0.1)
    for auth in [f"Bearer {t}" for t in tokens] + ["Basic Zm9vOmJhcg==", "Bearer", ""]:
        for uri in ("/api/core/views/tree", "/admin/"):
            h = [("Authorization", auth), ("X-Original-Method", "GET"), ("X-Original-URI", uri)]
            assert _side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/verify", headers=h)[0] == 401, (auth[:12], uri)
            # 哪怕同时带着有效的管理端口 cookie
            assert _side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/verify", cookie=alice, headers=h)[0] == 401, (auth[:12], uri)
    # 同样的 cookie 不带 Authorization 是通的
    assert _check(ports, ADMIN_SIDE, alice, "GET", "/admin/")[0] == 204


def test_admin_side_has_no_anonymous_and_needs_an_admin_account(ports):
    assert _check(ports, ADMIN_SIDE, "", "GET", "/admin/")[0] == 401
    assert _check(ports, ADMIN_SIDE, f"{ADMIN_SESSION}=", "GET", "/admin/")[0] == 401
    assert _check(ports, ADMIN_SIDE, f"{ADMIN_SESSION}=garbage", "GET", "/admin/")[0] == 401
    report = [("X-Original-Method", "POST"), ("X-Original-URI", "/api/core/agents/start")]
    assert _side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/verify", headers=report)[0] == 401


def test_admin_side_viewing_follows_v16_and_v17_through_admin_cookies(ports, users):
    ids = _ids(users)
    _, session, _ = _in(ports, ADMIN_SIDE, "alice")
    resp = _side_raw(ports, ADMIN_SIDE, "POST", "/api/auth/team/view", {"user": ids["bob"]}, cookie=session)
    assert resp[0] == 204 and _cookie_names(resp) == [ADMIN_VIEW]
    both = f"{session}; {next(v for k, v in resp[1] if k.lower() == 'set-cookie').split(';')[0]}"
    status, h = _check(ports, ADMIN_SIDE, both, "GET", "/api/core/views/tree")
    assert (status, h["X-Nexus-Tenant"], h["X-Nexus-Scope"]) == (204, ids["bob"], "read")
    for method, uri in MEMBER_SETTINGS_WRITES:
        status, h = _check(ports, ADMIN_SIDE, both, method, uri)
        assert (status, h.get("X-Nexus-Tenant"), "X-Nexus-Scope" in h) == (204, ids["bob"], False), (method, uri)
    for method, uri in [("POST", "/api/core/activity/settings"), ("PUT", "/api/core/planner/partitions"), ("POST", "/api/core/x"),
                        ("GET", "/api/agent/x"), ("PUT", "//api/core/activity/settings"), ("GET", "/api/core/%2e%2e/hive/"),
                        ("GET", "//api/core/x"), ("POST", "/admin/")]:
        assert _check(ports, ADMIN_SIDE, both, method, uri)[0] == 403, (method, uri)
    assert _check(ports, ADMIN_SIDE, both, "GET", "/hive/")[1]["X-Nexus-Tenant"] == ids["bob"]
    # 员工端口的看成员名字在管理端口上不读：只有会话，没有看成员 → 只放 admin/ 页
    fake = f"{session}; {EMPLOYEE_SESSION}_view={both.split('=', 2)[2]}"
    assert _check(ports, ADMIN_SIDE, fake, "GET", "/api/core/views/tree")[0] == 403
    # 看成员 cookie 是管理端口的：员工端口上不认，哪怕管理员会话是借来的
    assert _check(ports, EMPLOYEE_SIDE, both, "GET", "/api/core/views/tree")[0] == 401
    # 不看了
    resp = _side_raw(ports, ADMIN_SIDE, "POST", "/api/auth/team/view", {}, cookie=both)
    assert resp[0] == 204 and _cookie_names(resp) == [ADMIN_VIEW] and "Max-Age=0" in dict(resp[1])["Set-Cookie"]


ADMIN_PORT_WRITES = [("PUT", "/api/core/agents/private-folders/allowed"), ("POST", "/api/core/agents/private-folders/decision"),
                     ("POST", "/api/core/restore"), ("POST", "/api/core/planner/deleted/restore"),
                     ("POST", "/api/core/planner/deleted/purge")]  # v1.12 多了后两处


def _viewing_bob(stub, side, users):
    """alice 在这一边登录并开始看 bob；返回带两个 cookie 的串。"""
    _, session, _ = _in(stub, side, "alice")
    resp = _side_raw(stub, side, "POST", "/api/auth/team/view", {"user": _ids(users)["bob"]}, cookie=session)
    assert resp[0] == 204
    return f"{session}; {next(v for k, v in resp[1] if k.lower() == 'set-cookie').split(';')[0]}"


def test_admin_only_writes_are_allowed_only_on_the_admin_side_while_viewing(ports, users):
    ids = _ids(users)
    both = _viewing_bob(ports, ADMIN_SIDE, users)
    for method, uri in ADMIN_PORT_WRITES:
        for target in (uri, uri + "?dryRun=true"):
            status, h = _check(ports, ADMIN_SIDE, both, method, target)
            assert (status, h.get("X-Nexus-Tenant"), "X-Nexus-Scope" in h) == (204, ids["bob"], False), (method, target)
    refused = [("POST", "/api/core/agents/private-folders/allowed"), ("PUT", "/api/core/agents/private-folders/decision")]
    refused += [("PUT", "/api/core/restore"), ("DELETE", "/api/core/restore"), ("POST", "/api/core/restore/"), ("POST", "/api/core/restore/x"),
                ("POST", "/api/core/Restore"), ("POST", "/api/core/%72estore"), ("POST", "//api/core/restore"),
                ("POST", "/api/core/agents/private-folders"), ("POST", "/api/core/agents/private-folders/withdraw"),
                ("POST", "/api/core/agents/private-usage"), ("PUT", "/api/core/agents/private-folders/allowed/"),
                ("POST", "/api/core/agents/private-folders/decision/x"), ("DELETE", "/api/core/agents/private-folders/allowed"),
                ("PUT", "/api/core/planner/deleted/restore"), ("DELETE", "/api/core/planner/deleted/purge"),
                ("POST", "/api/core/planner/deleted"), ("POST", "/api/core/planner/deleted/"), ("POST", "/api/core/planner/deleted/restore/"),
                ("POST", "/api/core/planner/deleted/restore/x"), ("POST", "/api/core/planner/Deleted/purge"),
                ("POST", "/api/core/planner/%64eleted/purge"), ("POST", "//api/core/planner/deleted/purge"),
                ("POST", "/api/core/planner/deleted/purge/x"), ("POST", "/api/core/planner/tasks")]
    for method, uri in refused:
        assert _check(ports, ADMIN_SIDE, both, method, uri)[0] == 403, (method, uri)
    # 没在看成员：管理端口上也不放
    _, alone, _ = _in(ports, ADMIN_SIDE, "alice")
    for method, uri in ADMIN_PORT_WRITES:
        assert _check(ports, ADMIN_SIDE, alone, method, uri)[0] == 403, (method, uri)


def test_admin_only_writes_are_refused_without_the_admin_port(team, users):
    """没有端口头（单端口的组装）：管理员看着成员也不放这三处，v1.7 的三处照旧。"""
    _, both, ids = _start_viewing(team, users)
    for method, uri in ADMIN_PORT_WRITES:
        assert _verify(team, both, method, uri)[0] == 403, (method, uri)
    assert _verify(team, both, "PUT", "/api/core/activity/settings")[0] == 204


def test_admin_only_writes_are_refused_for_employees_on_the_employee_side(ports, users):
    _, bob, _ = _in(ports, EMPLOYEE_SIDE, "bob")
    for method, uri in ADMIN_PORT_WRITES:  # 员工自己的会话：照 v1.9，人的会话什么都能写——这道门不拦，拦它的是后端按端口头判的那一道
        assert _check(ports, EMPLOYEE_SIDE, bob, method, uri)[0] == 204, (method, uri)
    token = _mint_token(ports, "bob", scope="read")
    for method, uri in ADMIN_PORT_WRITES:  # 只读令牌照范围表拒
        h = [("Authorization", f"Bearer {token}"), ("X-Original-Method", method), ("X-Original-URI", uri)]
        assert _side_raw(ports, EMPLOYEE_SIDE, "GET", "/api/auth/verify", headers=h)[0] == 403, (method, uri)


def test_admin_side_with_a_base_path(users):
    s = Stub({**users, "AUTH_TEAM_ADMINS": "alice", "AUTH_BASE_PATH": "/Cockpit/"})
    try:
        ids = _ids(users)
        _, alice, _ = _in(s, ADMIN_SIDE, "alice")
        for uri in ("/Cockpit/admin/", "/Cockpit/admin", "/Cockpit/admin/index.html"):
            assert _check(s, ADMIN_SIDE, alice, "GET", uri)[1]["X-Nexus-Tenant"] == ids["alice"], uri
        for uri in ("/admin/", "/Cockpit/", "/Cockpit/hive/", "/Cockpit/api/core/views/tree", "/Cockpit//admin/",
                    "/Cockpit/admin/../hive/", "/Cockpit/admin/%2e%2e/api/core/x", "//Cockpit/admin/", "/Cockpitadmin/"):
            assert _check(s, ADMIN_SIDE, alice, "GET", uri)[0] == 403, uri
        assert _check(s, ADMIN_SIDE, alice, "POST", "/Cockpit/admin/")[0] == 403
        resp = _side_raw(s, ADMIN_SIDE, "POST", "/api/auth/team/view", {"user": ids["bob"]}, cookie=alice)
        both = f"{alice}; {next(v for k, v in resp[1] if k.lower() == 'set-cookie').split(';')[0]}"
        assert "Path=/Cockpit/" in dict(resp[1])["Set-Cookie"]
        assert _check(s, ADMIN_SIDE, both, "GET", "/Cockpit/api/core/views/tree")[1]["X-Nexus-Tenant"] == ids["bob"]
        assert _check(s, ADMIN_SIDE, both, "PUT", "/Cockpit/api/core/activity/settings")[1]["X-Nexus-Tenant"] == ids["bob"]
        assert _check(s, ADMIN_SIDE, both, "POST", "/Cockpit/api/core/activity/settings")[0] == 403
        assert _check(s, ADMIN_SIDE, both, "PUT", "/api/core/activity/settings")[0] == 403
    finally:
        s.stop()


TEAM_PATHS_ALL = ["/api/auth/team", "/api/auth/team/view", "/api/auth/team/accounts", "/api/auth/team/accounts/disable",
                  "/api/auth/team/accounts/enable", "/api/auth/team/accounts/password"]
TOKEN_PATHS_ALL = ["/api/auth/tokens", "/api/auth/tokens/revoke"]
EVERY_METHOD = ("GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD")


def test_endpoints_missing_on_the_other_side_are_404_before_any_auth(ports, users):
    _, admin_cookie, _ = _in(ports, ADMIN_SIDE, "alice")
    _, legacy_admin, _ = _in(ports, None, "alice")
    _, bob, _ = _in(ports, EMPLOYEE_SIDE, "bob")
    # 员工端口：team… 全是 404，不管有没有 cookie、是哪个名字、什么方法、什么体
    for cookie in ("", admin_cookie, legacy_admin, _rename(admin_cookie, EMPLOYEE_SESSION), bob, f"{EMPLOYEE_SESSION}=junk"):
        for path in TEAM_PATHS_ALL:
            for method in EVERY_METHOD:
                resp = _side_raw(ports, EMPLOYEE_SIDE, method, path, {"user": "x"} if method in ("POST", "PUT", "PATCH") else None, cookie=cookie)
                assert resp[0] == 404, (path, method, cookie[:16])
                if method != "HEAD":
                    assert _json_of(resp) == NOT_FOUND[1], (path, method)
    # 管理端口：令牌的两个端点是 404
    for cookie in ("", admin_cookie, bob, f"{ADMIN_SESSION}=junk"):
        for path in TOKEN_PATHS_ALL:
            for method in EVERY_METHOD:
                resp = _side_raw(ports, ADMIN_SIDE, method, path, {"scope": "read"} if method == "POST" else None, cookie=cookie)
                assert resp[0] == 404, (path, method, cookie[:16])
                if method != "HEAD":
                    assert _json_of(resp) == NOT_FOUND[1], (path, method)
    # 垃圾体 / 超长体也是 404，不是 400 / 413（404 先于读体）
    c = http.client.HTTPConnection("127.0.0.1", ports.port, timeout=10)
    c.request("POST", "/api/auth/team/accounts", body=b"x" * 9000, headers={PORT_HEADER: "employee", "Content-Type": "text/plain"})
    assert c.getresponse().status == 404
    c.close()
    # 另一边照常有：管理端口的 team、员工端口的 tokens（别的细节另有测试）
    assert _side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/team", cookie=admin_cookie)[0] == 200
    assert _side_raw(ports, EMPLOYEE_SIDE, "GET", "/api/auth/tokens", cookie=bob)[0] == 200
    assert _side_raw(ports, EMPLOYEE_SIDE, "POST", "/api/auth/tokens", {"scope": "read"}, cookie=bob)[0] == 201
    # 没有端口头：两个都还在（v1.9）
    assert _side_raw(ports, None, "GET", "/api/auth/team", cookie=legacy_admin)[0] == 200
    assert _side_raw(ports, None, "GET", "/api/auth/tokens", cookie=legacy_admin)[0] == 200


def test_shared_endpoints_exist_on_both_sides_and_401_without_a_login(ports):
    for side in (ADMIN_SIDE, EMPLOYEE_SIDE):
        assert _side_raw(ports, side, "GET", "/api/auth/me")[0] == 401
        assert _side_raw(ports, side, "POST", "/api/auth/password", {"old": "x", "new": "y"})[0] == 401
        assert _side_raw(ports, side, "POST", "/api/auth/logout")[0] == 204
        assert _side_raw(ports, side, "GET", "/api/auth/health")[0] == 200
    # 管理端口 team 没登录：401（存在，只是没登录）
    assert _side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/team")[0] == 401
    # 还没提到的路径仍是 v1.9 的 404（无体）
    assert _side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/nothing")[::2] == (404, b"")


def test_me_has_port_only_in_the_200_answer(ports, users):
    ids = _ids(users)
    _, alice, _ = _in(ports, ADMIN_SIDE, "alice")
    _, bob, _ = _in(ports, EMPLOYEE_SIDE, "bob")
    _, shared, _ = _in(ports, EMPLOYEE_SIDE, None, SHARED_PW)
    assert _json_of(_side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/me", cookie=alice)) == {
        "ok": True, "user": {"id": ids["alice"], "name": "alice"}, "port": "admin"}
    assert _json_of(_side_raw(ports, EMPLOYEE_SIDE, "GET", "/api/auth/me", cookie=bob)) == {
        "ok": True, "user": {"id": ids["bob"], "name": "bob"}, "port": "employee"}
    assert _json_of(_side_raw(ports, EMPLOYEE_SIDE, "GET", "/api/auth/me", cookie=shared)) == {
        "ok": True, "user": {"id": "u_local", "name": "local"}, "port": "employee"}
    for side in (ADMIN_SIDE, EMPLOYEE_SIDE):
        assert _json_of(_side_raw(ports, side, "GET", "/api/auth/me")) == {"ok": False, "error": "not_logged_in"}
    # 没有端口头：与 v1.9 逐字节相同
    _, legacy, _ = _in(ports, None, "bob")
    assert _side_raw(ports, None, "GET", "/api/auth/me", cookie=legacy)[2] == b'{"ok":true,"user":{"id":"%s","name":"bob"}}' % ids["bob"].encode()
    # 管理端口看着成员时：viewing 照旧；员工端口永远没有
    resp = _side_raw(ports, ADMIN_SIDE, "POST", "/api/auth/team/view", {"user": ids["bob"]}, cookie=alice)
    both = f"{alice}; {next(v for k, v in resp[1] if k.lower() == 'set-cookie').split(';')[0]}"
    me = _json_of(_side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/me", cookie=both))
    assert me["viewing"] == {"id": ids["bob"], "name": "bob"} and me["user"]["name"] == "alice" and me["port"] == "admin"
    assert "viewing" not in _json_of(_side_raw(ports, EMPLOYEE_SIDE, "GET", "/api/auth/me", cookie=f"{bob}; {both.split('; ')[1]}"))


def test_logout_clears_only_its_own_side(ports):
    admin_cookie = _in(ports, ADMIN_SIDE, "alice")[1]
    bob = _in(ports, EMPLOYEE_SIDE, "bob")[1]
    out = _side_raw(ports, ADMIN_SIDE, "POST", "/api/auth/logout", cookie=f"{admin_cookie}; {bob}")
    assert out[0] == 204 and _cookie_names(out) == [ADMIN_SESSION, ADMIN_VIEW]
    assert all("Max-Age=0" in v for k, v in out[1] if k.lower() == "set-cookie")
    out = _side_raw(ports, EMPLOYEE_SIDE, "POST", "/api/auth/logout", cookie=f"{admin_cookie}; {bob}")
    assert out[0] == 204 and _cookie_names(out) == [EMPLOYEE_SESSION] and "Max-Age=0" in dict(out[1])["Set-Cookie"]
    out = _side_raw(ports, None, "POST", "/api/auth/logout")
    assert _cookie_names(out) == [EMPLOYEE_SESSION, EMPLOYEE_SESSION + "_view"]


def test_own_password_change_works_on_the_side_it_belongs_to(ports):
    alice = _in(ports, ADMIN_SIDE, "alice")[1]
    bob = _in(ports, EMPLOYEE_SIDE, "bob")[1]
    shared = _in(ports, EMPLOYEE_SIDE, None, SHARED_PW)[1]
    body = {"old": PW, "new": "brand-new-pass-1"}
    # 借名字的会话：不属于这一边，当没登录
    assert _side_raw(ports, ADMIN_SIDE, "POST", "/api/auth/password", body, cookie=_rename(bob, ADMIN_SESSION))[0] == 401
    assert _side_raw(ports, EMPLOYEE_SIDE, "POST", "/api/auth/password", body, cookie=_rename(alice, EMPLOYEE_SESSION))[0] == 401
    assert _side_raw(ports, EMPLOYEE_SIDE, "POST", "/api/auth/password", body, cookie=shared)[0] == 403  # no_account，照旧
    out = _side_raw(ports, ADMIN_SIDE, "POST", "/api/auth/password", body, cookie=alice)
    assert out[0] == 204 and _cookie_names(out) == [ADMIN_SESSION, ADMIN_VIEW]
    out = _side_raw(ports, EMPLOYEE_SIDE, "POST", "/api/auth/password", body, cookie=bob)
    assert out[0] == 204 and _cookie_names(out) == [EMPLOYEE_SESSION]
    assert _in(ports, ADMIN_SIDE, "alice", "brand-new-pass-1")[0] == 204
    assert _in(ports, EMPLOYEE_SIDE, "bob", "brand-new-pass-1")[0] == 204


def test_flagged_admin_on_the_admin_side(ports, users):
    assert _cli(users, "passwd", "alice", "--must-change").returncode == 0
    time.sleep(2.6)
    status, cookie, _ = _in(ports, ADMIN_SIDE, "alice")
    assert status == 204 and cookie.startswith(ADMIN_SESSION + "=")
    assert _check(ports, ADMIN_SIDE, cookie, "GET", "/admin/")[0] == 401
    resp = _side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/team", cookie=cookie)
    assert (resp[0], _json_of(resp)) == (403, {"ok": False, "error": "password_change_required"})
    assert _json_of(_side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/me", cookie=cookie))["mustChangePassword"] is True
    out = _side_raw(ports, ADMIN_SIDE, "POST", "/api/auth/password", {"old": PW, "new": "brand-new-pass-1"}, cookie=cookie)
    assert out[0] == 204 and _cookie_names(out) == [ADMIN_SESSION, ADMIN_VIEW]
    cookie = _in(ports, ADMIN_SIDE, "alice", "brand-new-pass-1")[1]
    assert _check(ports, ADMIN_SIDE, cookie, "GET", "/admin/")[0] == 204
    assert _side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/team", cookie=cookie)[0] == 200
    assert "mustChangePassword" not in _json_of(_side_raw(ports, ADMIN_SIDE, "GET", "/api/auth/me", cookie=cookie))


def test_account_removed_from_team_admins_changes_side_after_restart(users):
    env = {**users, "AUTH_TEAM_ADMINS": "alice"}
    first = Stub(env)
    try:
        admin_cookie = _in(first, ADMIN_SIDE, "alice")[1]
        assert _check(first, ADMIN_SIDE, admin_cookie, "GET", "/admin/")[0] == 204
    finally:
        first.stop()
    second = Stub({**users, "AUTH_TEAM_ADMINS": "nobody"})  # 同一个账号文件、同一把密钥，alice 不再是管理员
    try:
        assert _check(second, ADMIN_SIDE, admin_cookie, "GET", "/admin/")[0] == 401
        assert _side_raw(second, ADMIN_SIDE, "GET", "/api/auth/me", cookie=admin_cookie)[0] == 401
        assert _in(second, ADMIN_SIDE, "alice")[0] == 403
        status, cookie, _ = _in(second, EMPLOYEE_SIDE, "alice")
        assert status == 204 and _check(second, EMPLOYEE_SIDE, cookie, "GET", "/hive/")[0] == 204
    finally:
        second.stop()


def test_without_team_admins_nobody_can_log_in_on_the_admin_port(stub):
    for user in ("alice", "bob"):
        assert _in(stub, ADMIN_SIDE, user)[0] == 403
        assert _in(stub, EMPLOYEE_SIDE, user)[0] == 204


# ── 跨员工的待批准私人文件夹（v1.13）──────────────────────────────────

TEAM_CALLS = [("GET", "/api/core/team/private-folders"), ("POST", "/api/core/team/private-folders/decision")]


def test_team_calls_are_allowed_for_an_admin_whether_or_not_viewing(ports, users):
    ids = _ids(users)
    _, alone, _ = _in(ports, ADMIN_SIDE, "alice")
    both = _viewing_bob(ports, ADMIN_SIDE, users)
    for cookie in (alone, both):  # 看着 bob 时答复也是 alice 自己的租户，不是 bob 的、也不带范围头
        for method, uri in TEAM_CALLS:
            status, h = _check(ports, ADMIN_SIDE, cookie, method, uri)
            assert (status, h.get("X-Nexus-Tenant"), "X-Nexus-Scope" in h) == (204, ids["alice"], False), (method, uri)
    # 其余照旧：没看成员只放 admin/ 页面，看成员时写入不在表里的仍 403
    assert _check(ports, ADMIN_SIDE, alone, "GET", "/api/core/views/tree")[0] == 403
    assert _check(ports, ADMIN_SIDE, both, "POST", "/api/core/planner/zones")[0] == 403


def test_team_calls_with_a_base_path(users):
    s = Stub({**users, "AUTH_TEAM_ADMINS": "alice", "AUTH_BASE_PATH": "/Cockpit/", **PORT_ENV})
    try:
        _, alice, _ = _in(s, ADMIN_SIDE, "alice")
        for method, uri in TEAM_CALLS:
            assert _check(s, ADMIN_SIDE, alice, method, "/Cockpit" + uri)[0] == 204, uri
            assert _check(s, ADMIN_SIDE, alice, method, uri)[0] == 403, uri  # 没带前缀
    finally:
        s.stop()


def test_team_calls_are_refused_on_every_other_path_of_entry(ports, users):
    _, bob, _ = _in(ports, EMPLOYEE_SIDE, "bob")
    _, alice_admin, _ = _in(ports, ADMIN_SIDE, "alice")
    for method, uri in TEAM_CALLS:
        # 管理端口没有会话 / 员工的 cookie 借了管理端口会话的名字 / 员工端口的会话放在管理端口
        assert _check(ports, ADMIN_SIDE, "", method, uri)[0] == 401, (method, uri)
        assert _check(ports, ADMIN_SIDE, _rename(bob, ADMIN_SESSION), method, uri)[0] == 401, (method, uri)
        assert _check(ports, ADMIN_SIDE, bob, method, uri)[0] == 401, (method, uri)
        # 管理员的会话拿到员工端口去：不认
        assert _check(ports, EMPLOYEE_SIDE, _rename(alice_admin, EMPLOYEE_SESSION), method, uri)[0] == 401, (method, uri)
        # 设备令牌（任何范围）在管理端口：不认；带 Authorization 一律 401
        token = _mint_token(ports, "bob", scope="write")
        h = [("Authorization", f"Bearer {token}")]
        assert _check(ports, ADMIN_SIDE, alice_admin, method, uri, headers=h)[0] == 401, (method, uri)
        # 员工端口上员工自己的会话：这道门按 v1.9 不拦人的会话，拦它的是后端按端口头判的那一道（403）；
        # 门没有给它管理端口的身份：答复不带范围头、租户是 bob 自己的
        status, resp = _check(ports, EMPLOYEE_SIDE, bob, method, uri)
        assert (status, resp.get("X-Nexus-Tenant"), "X-Nexus-Scope" in resp) == (204, _ids(users)["bob"], False)
        # 员工的只读令牌在员工端口：按范围表，写入与不在放行表里的都拒
        rt = _mint_token(ports, "bob", scope="read")
        rh = [("Authorization", f"Bearer {rt}"), ("X-Original-Method", method), ("X-Original-URI", uri)]
        want = 204 if method == "GET" else 403
        assert _side_raw(ports, EMPLOYEE_SIDE, "GET", "/api/auth/verify", headers=rh)[0] == want, (method, uri)


def test_team_calls_are_refused_for_an_admin_who_must_change_the_password(ports, users):
    assert _cli(users, "passwd", "alice", "--must-change").returncode == 0
    time.sleep(2.6)
    _, cookie, _ = _in(ports, ADMIN_SIDE, "alice")
    for method, uri in TEAM_CALLS:
        assert _check(ports, ADMIN_SIDE, cookie, method, uri)[0] == 401, (method, uri)


def test_team_calls_match_the_whole_string_exactly(ports, users):
    _, alone, _ = _in(ports, ADMIN_SIDE, "alice")
    both = _viewing_bob(ports, ADMIN_SIDE, users)
    variants = [("GET", "/api/core/team/private-folders/"), ("GET", "/api/core/team/private-folders?x=1"), ("GET", "/api/core/team/private-folders?"),
                ("POST", "/api/core/team/private-folders/decision?x=1"), ("POST", "/api/core/team/private-folders/decision/"),
                ("GET", "/api/core/Team/private-folders"), ("GET", "/api/core/team/Private-Folders"),
                ("GET", "//api/core/team/private-folders"), ("GET", "/api/core/team//private-folders"),
                ("GET", "/api/core/%74eam/private-folders"), ("GET", "/api/core/team/private-folders%2f"),
                ("GET", "/api/core/team/private-folders/decision"), ("POST", "/api/core/team/private-folders"),
                ("PUT", "/api/core/team/private-folders"), ("DELETE", "/api/core/team/private-folders"),
                ("PUT", "/api/core/team/private-folders/decision"), ("GET", "/api/core/team"), ("GET", "/api/core/team/private-folders/x"),
                ("GET", "/api/core/team/private-folders/decision/x"), ("HEAD", "/api/core/team/private-folders")]
    for method, uri in variants:
        for cookie in (alone, both):
            status, h = _check(ports, ADMIN_SIDE, cookie, method, uri)
            if cookie is both and status == 204:  # 看着成员时 GET / HEAD 的只读放行照 v1.6：带的是 bob 的租户和 read 范围，不是这两处的答复
                assert h.get("X-Nexus-Scope") == "read", (method, uri)
            else:
                assert status == 403, (method, uri, status)
    # 没有端口头（单端口的组装）：管理员会话是员工端口的会话，这两处不是什么特别的路径
    assert _check(ports, None, alone, "POST", "/api/core/team/private-folders/decision")[0] in (401, 403)
