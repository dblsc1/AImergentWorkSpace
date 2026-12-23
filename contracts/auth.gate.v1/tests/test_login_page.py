"""登录页（stub/web/index.html + login.js）的改密码表单：真浏览器打开静态文件，auth 的接口全部在浏览器侧桩掉。

没装 playwright 时整份跳过；CI 里与 test_admin_page.py 在同一个 job 跑。
路由一律用 re.compile：CI 的 Playwright 1.49 里 glob 词尾的 ** 不跨 "/" 与 "?"。
"""

from __future__ import annotations

import functools
import http.server
import json
import re
import threading
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

SHOTS = Path("/tmp/claude-1000/s/322117540543/scratchpad/team-folders-shots")
WEB_DIR = Path(__file__).resolve().parents[1] / "stub" / "web"


class Fake:
    """auth 的端点：flagged 是账号当前有没有「须改密码」标记；password_reply 是改密码要回的 (状态码, 错误码)。"""

    def __init__(self, flagged: bool, session: bool = False) -> None:
        self.flagged, self.session = flagged, session
        self.calls: list[tuple[str, str, dict | None]] = []
        self.password_reply: tuple[int, str] | None = None
        self.login_status = 204
        self.login_body: dict | None = None
        self.shared = False

    def handle(self, route) -> None:
        req = route.request
        path = req.url.split("/api/auth/", 1)[1]
        body = json.loads(req.post_data) if req.post_data else None
        self.calls.append((req.method, path, body))
        if path == "health":
            return self._json(route, 200, {"status": "ok", "accounts": True, "sharedPassword": self.shared})
        if path == "login":
            if self.login_body is not None:
                return self._json(route, self.login_status, self.login_body)
            if self.login_status != 204:
                return route.fulfill(status=self.login_status)
            self.session = True
            return route.fulfill(status=204)
        if path == "me":
            if not self.session:
                return self._json(route, 401, {"ok": False, "error": "not_logged_in"})
            out = {"ok": True, "user": {"id": "u_c", "name": "carol"}}
            return self._json(route, 200, {**out, "mustChangePassword": True} if self.flagged else out)
        if path == "password":
            if self.password_reply:
                return self._json(route, *self.password_reply) if self.password_reply[0] != 429 else route.fulfill(status=429)
            self.flagged, self.session = False, False
            return route.fulfill(status=204)
        route.fulfill(status=404)

    @staticmethod
    def _json(route, status: int, body) -> None:
        if isinstance(body, str):
            body = {"ok": False, "error": body}
        route.fulfill(status=status, content_type="application/json", body=json.dumps(body))

    def posts(self, path: str) -> list[dict | None]:
        return [b for m, p, b in self.calls if m == "POST" and p == path]


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    root = tmp_path_factory.mktemp("site")
    (root / "login").symlink_to(WEB_DIR, target_is_directory=True)  # 登录页从自己的地址 <前缀>login/ 推前缀
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *a, **k: None  # type: ignore[method-assign]
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def open_login(browser, site, fake: Fake):
    pg = browser.new_page()
    pg.route(re.compile(r".*/api/auth/.*"), fake.handle)
    pg.route(re.compile(r"^http://[^/]+/hive/$"), lambda r: r.fulfill(status=200, content_type="text/html", body="hive"))
    pg.goto(site + "/login/index.html?next=/hive/")
    return pg


def sign_in(pg) -> None:
    pg.wait_for_function("() => !document.querySelector('#username-row').hidden")
    pg.fill("#username", "carol")
    pg.fill("#password", "first-pass-1")
    pg.click("#submit")


def fill_change(pg, fresh: str, again: str, old: str | None = None) -> None:
    if old is not None:
        pg.fill("#old-password", old)
    pg.fill("#new-password", fresh)
    pg.fill("#again-password", again)
    pg.click("#change-submit")


def test_normal_account_is_not_shown_the_change_form_and_continues_to_next(browser, site) -> None:
    fake = Fake(flagged=False)
    pg = open_login(browser, site, fake)
    sign_in(pg)
    pg.wait_for_url(re.compile(r"^http://[^/]+/hive/$"))
    assert fake.posts("login") == [{"username": "carol", "password": "first-pass-1"}]
    pg.close()


def test_flagged_login_shows_the_form_without_current_password_and_changes_it(browser, site) -> None:
    fake = Fake(flagged=True)
    pg = open_login(browser, site, fake)
    sign_in(pg)
    pg.wait_for_selector("#change-form:not([hidden])")
    assert pg.is_hidden("#login-form") and pg.is_hidden("#old-row")
    assert pg.inner_text("#heading") == "第一次登录，请设一个新密码"
    assert pg.locator("#change-submit").inner_text() == "修改密码"
    SHOTS.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(SHOTS / "first-login-form.png"))
    for sel in ("#new-password", "#again-password"):
        assert pg.get_attribute(sel, "type") == "password" and pg.get_attribute(sel, "autocomplete") == "new-password"
    fill_change(pg, "second-pass-2", "second-pass-3")  # 两次不一样
    pg.wait_for_function("() => !document.querySelector('#error').hidden")
    assert pg.inner_text("#error") == "两次输入的新密码不一样。" and fake.posts("password") == []
    assert pg.input_value("#new-password") == "" and pg.input_value("#again-password") == ""
    fill_change(pg, "second-pass-2", "second-pass-2")
    pg.wait_for_url(re.compile(r"^http://[^/]+/hive/$"))
    assert fake.posts("password") == [{"old": "first-pass-1", "new": "second-pass-2"}]
    assert fake.posts("login")[-1] == {"username": "carol", "password": "second-pass-2"}
    pg.close()


def test_existing_flagged_session_asks_for_current_password(browser, site) -> None:
    fake = Fake(flagged=True, session=True)
    pg = open_login(browser, site, fake)
    pg.wait_for_selector("#change-form:not([hidden])")
    assert pg.is_visible("#old-row") and pg.get_attribute("#old-password", "type") == "password"
    assert pg.inner_text("#heading") == "第一次登录，请设一个新密码"
    fill_change(pg, "second-pass-2", "second-pass-2", old="first-pass-1")
    pg.wait_for_url(re.compile(r"^http://[^/]+/hive/$"))
    assert fake.posts("password") == [{"old": "first-pass-1", "new": "second-pass-2"}]
    assert fake.posts("login") == [{"username": "carol", "password": "second-pass-2"}]
    pg.close()


@pytest.mark.parametrize("reply, line", [
    ((422, "weak_password"), "密码至少 8 位"),
    ((422, "same_password"), "新密码不能和原来的一样"),
    ((403, "wrong_password"), "当前密码不对"),
    ((429, ""), "错的次数太多，请过一刻钟再试。"),
])
def test_change_errors_are_one_short_line_and_inputs_are_cleared(browser, site, reply, line) -> None:
    fake = Fake(flagged=True, session=True)
    fake.password_reply = reply
    pg = open_login(browser, site, fake)
    pg.wait_for_selector("#change-form:not([hidden])")
    fill_change(pg, "second-pass-2", "second-pass-2", old="first-pass-1")
    pg.wait_for_function("() => !document.querySelector('#error').hidden")
    assert pg.inner_text("#error") == line
    assert all(pg.input_value(s) == "" for s in ("#old-password", "#new-password", "#again-password"))
    assert pg.url.endswith("next=/hive/")
    pg.close()


def test_a_failed_login_after_the_change_goes_back_to_the_login_form(browser, site) -> None:
    fake = Fake(flagged=True)
    pg = open_login(browser, site, fake)
    sign_in(pg)
    pg.wait_for_selector("#change-form:not([hidden])")
    fake.login_status = 429  # 密码改成了，重新登录被限次
    fill_change(pg, "second-pass-2", "second-pass-2")
    pg.wait_for_function("() => !document.querySelector('#error').hidden")
    assert pg.is_hidden("#change-form") and pg.is_visible("#login-form") and pg.inner_text("#heading") == "登录"
    assert fake.posts("password") == [{"old": "first-pass-1", "new": "second-pass-2"}]
    pg.close()


@pytest.mark.parametrize("user, error, port, line", [
    ("alice", "admin_account", 8831, "alice 是管理员账号，请到管理端口登录：{origin}:8831/admin/"),
    ("alice", "admin_account", None, "alice 是管理员账号，请到管理端口登录"),
    ("bob", "employee_account", 8080, "bob 是员工账号，请到员工端口登录：{origin}:8080/"),
    ("bob", "employee_account", None, "bob 是员工账号，请到员工端口登录"),
    ("", "employee_account", 8080, "共享口令不能登录管理端口，请到员工端口登录：{origin}:8080/"),
    ("", "employee_account", None, "共享口令不能登录管理端口，请到员工端口登录"),
])
def test_wrong_port_login_is_one_line_with_the_address_when_the_port_is_known(browser, site, user, error, port, line) -> None:
    fake = Fake(flagged=False)
    fake.login_status, fake.login_body = 403, {"ok": False, "error": error, "port": port}
    fake.shared = not user  # 共享口令的那一行：老网关 / 单端口时登录页提供它
    pg = open_login(browser, site, fake)
    pg.wait_for_function("() => !document.querySelector('#username-row').hidden")
    pg.fill("#username", user)
    pg.fill("#password", "first-pass-1")
    pg.click("#submit")
    pg.wait_for_function("() => !document.querySelector('#error').hidden")
    host = site.rsplit(":", 1)[0]  # http://127.0.0.1
    assert pg.inner_text("#error") == line.format(origin=host)
    assert pg.url.endswith("next=/hive/")
    pg.close()


@pytest.mark.parametrize("port", ["8831", "<img src=x onerror=alert(1)>", 8831.5, 0, 70000, True, [8831], {"a": 1}])
def test_wrong_port_address_needs_an_integer_port_and_is_inserted_as_text(browser, site, port) -> None:
    fake = Fake(flagged=False)
    fake.login_status, fake.login_body = 403, {"ok": False, "error": "admin_account", "port": port}
    pg = open_login(browser, site, fake)
    pg.wait_for_function("() => !document.querySelector('#username-row').hidden")
    pg.fill("#username", "<b>alice</b>")
    pg.fill("#password", "first-pass-1")
    pg.click("#submit")
    pg.wait_for_function("() => !document.querySelector('#error').hidden")
    assert pg.inner_text("#error") == "<b>alice</b> 是管理员账号，请到管理端口登录"  # 没有整数端口：不带地址；名字原样当文本
    assert pg.locator("#error *").count() == 0
    pg.close()


def test_address_is_text_not_markup(browser, site) -> None:
    fake = Fake(flagged=False)
    fake.login_status, fake.login_body = 403, {"ok": False, "error": "admin_account", "port": 8831}
    pg = open_login(browser, site, fake)
    pg.wait_for_function("() => !document.querySelector('#username-row').hidden")
    pg.fill("#username", "<i>alice</i>")
    pg.fill("#password", "first-pass-1")
    pg.click("#submit")
    pg.wait_for_function("() => !document.querySelector('#error').hidden")
    assert pg.locator("#error *").count() == 0 and "<i>alice</i> 是管理员账号" in pg.inner_text("#error")
    assert pg.inner_text("#error").endswith(":8831/admin/")
    pg.close()


def test_unknown_403_keeps_the_generic_line(browser, site) -> None:
    fake = Fake(flagged=False)
    fake.login_status, fake.login_body = 403, {"ok": False, "error": "something_else", "port": 8831}
    pg = open_login(browser, site, fake)
    pg.wait_for_function("() => !document.querySelector('#username-row').hidden")
    pg.fill("#username", "alice")
    pg.fill("#password", "first-pass-1")
    pg.click("#submit")
    pg.wait_for_function("() => !document.querySelector('#error').hidden")
    assert pg.inner_text("#error") == "登录失败，请稍后重试。"
    pg.close()
