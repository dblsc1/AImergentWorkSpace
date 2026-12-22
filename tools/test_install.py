"""安装器的单测：解依赖 + 生成物的形状。不起容器——起容器的那一半在 CI 的
compose-smoke 里（手写与生成两份组装都真起一遍）。

跑法：pip install pyyaml pytest && python -m pytest -q tools
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import generate  # noqa: E402
import install  # noqa: E402


@pytest.fixture()
def out(tmp_path):
    # assistant consumes agent.chat.v1 → 拉上 agent，agent consumes mcp.tools.v1 → 拉上 mcp（CI 同）
    plan = install.resolve(["hive", "ring", "assistant"])
    generate.emit(install.ROOT, plan, tmp_path)
    compose = yaml.safe_load((tmp_path / "docker-compose.yml").read_text(encoding="utf-8"))
    nginx = _render((tmp_path / "nginx" / "templates" / "default.conf.template").read_text(encoding="utf-8"))
    return plan, compose, nginx


def _render(template: str, base: str = "/") -> str:
    """模拟 nginx 镜像的 envsubst：只换站点前缀（缺省 /，即不挂子路径）。"""
    return template.replace("${HONEYCOMB_BASE_PATH}", base)


def _location(nginx: str, head: str) -> str:
    """取出 `location <head> {` 那一段（到第一个单独一行的 `    }`）。"""
    start = nginx.index(f"    location {head} {{")
    return nginx[start:nginx.index("\n    }", start)]


def test_plan_resolves_single_file_specs_and_pulls_in_nexus_core(out):
    plan, _, _ = out
    assert plan["modules"] == ["hive", "ring", "assistant", "nexus-core", "agent", "mcp"]
    assert "contracts.design-tokens.v1" in plan["specs"]
    assert "contracts.timer-ring-visual.v1" in plan["specs"]


def test_static_modules_are_mounted_not_run(out):
    _, compose, _ = out
    services = compose["services"]
    assert not {"hive", "ring", "assistant"} & set(services), "纯前端不该起容器"
    assert set(services) == {"nexus-core", "agent", "mcp", "auth", "mongo", "web", "pets-download"}
    volumes = services["web"]["volumes"]
    for mount in (
        "../../modules/hive/code/frontend:/usr/share/nginx/html/hive:ro",
        "../../modules/ring/code/frontend:/usr/share/nginx/html/ring:ro",
        "${HONEYCOMB_LOGIN_DIR:-../../contracts/auth.gate.v1/stub/web}:/usr/share/nginx/html/login:ro",
        "../../modules/nginx-docker/static:/usr/share/nginx/html/__cockpit:ro",
    ):
        assert mount in volumes
    assert not [v for v in volumes if "/modules/assistant/" in v], "待批准与自动记录两页退役：目录不再挂进网关"


def test_frontends_are_gated_and_login_is_not(out):
    _, _, nginx = out
    for prefix in ("/hive/", "/ring/"):
        block = _location(nginx, prefix)
        assert "include /etc/nginx/honeycomb/gate.inc;" in block
        assert "include /etc/nginx/honeycomb/inject.inc;" in block, "前端要被注入共享顶栏"
        assert f"alias /usr/share/nginx/html{prefix}" in block
    login = _location(nginx, "/login/")
    assert "auth_request" not in login and "gate.inc" not in login, "登录页设门 = 谁都进不来"
    assert "inject.inc" not in login, "还没进门就给导航是错的"
    assert "location = / { return 302 /hive/; }" in nginx


def test_retired_pages_redirect_to_hive_in_generated_and_hand_written(out):
    """待批准、自动记录两页退役：任何路径 302 到蜂巢页；没有页签、没有挂目录（gateway.v1 第十二节）。"""
    _, _, nginx = out
    hand = _render((install.ROOT / "deploy" / "nginx" / "templates" / "default.conf.template").read_text(encoding="utf-8"))
    for text in (nginx, hand):
        for prefix in ("/assistant/", "/auto/"):
            assert f"location {prefix} {{ return 302 /hive/; }}" in text
            assert f"location = {prefix.rstrip('/')} {{ return 302 /hive/; }}" in text
            assert f"alias /usr/share/nginx/html{prefix}" not in text


def test_navbar_chip_degrades_instead_of_redirecting(out):
    _, _, nginx = out
    block = _location(nginx, "= /__cockpit/current")
    assert 'set $honeycomb_up_' in block and '"nexus-core:8000";' in block
    assert "rewrite ^ /api/core/views/current break;" in block
    assert "error_page 401 = @degraded_" in block
    assert "@to_login" not in block


def test_generated_matches_hand_written_service_set(out):
    _, compose, _ = out
    hand = yaml.safe_load((install.ROOT / "deploy" / "docker-compose.yml").read_text(encoding="utf-8"))
    assert set(hand["services"]) == set(compose["services"])


def test_gated_route_without_any_gate_fails_closed(tmp_path):
    """声明了要门、却找不到门的提供方：必须硬失败，不许生成一个裸奔的配置。"""
    mod = tmp_path / "modules" / "web-only"
    mod.mkdir(parents=True)
    (mod / "module.yaml").write_text(
        "kind: static\nstatic:\n  - {prefix: /x/, root: ., gated: true}\n", encoding="utf-8",
    )
    (tmp_path / "contracts").mkdir()
    with pytest.raises(generate.BadManifest, match="auth.gate"):
        generate.emit(tmp_path, {"modules": ["web-only"], "stubs": []}, tmp_path / "out")


def test_two_homes_is_an_error(tmp_path):
    mod = tmp_path / "modules"
    for name in ("a", "b"):
        (mod / name).mkdir(parents=True)
        (mod / name / "module.yaml").write_text(
            f"kind: static\nstatic:\n  - {{prefix: /{name}/, root: ., home: true}}\n", encoding="utf-8",
        )
    (tmp_path / "contracts").mkdir()
    with pytest.raises(generate.BadManifest, match="home"):
        generate.emit(tmp_path, {"modules": ["a", "b"], "stubs": []}, tmp_path / "out")


# ------------------------------------------------ gateway.v1 的冻结接口


def test_backend_tenant_header_is_always_set_by_the_gateway(out):
    """客户端自带的 X-Nexus-Tenant 不能到后端：每条转发都由网关覆盖。"""
    _, _, nginx = out
    assert "include /etc/nginx/honeycomb/gate.inc;" in _location(nginx, "/api/core/")
    chip = _location(nginx, "= /__cockpit/current")
    assert "proxy_set_header X-Nexus-Tenant $honeycomb_tenant;" in chip
    for head in ("= /__auth_verify", "/api/auth/"):
        assert 'proxy_set_header X-Nexus-Tenant "";' in _location(nginx, head)
    gate = (install.ROOT / "modules" / "nginx-docker" / "nginx" / "gate.inc").read_text(encoding="utf-8")
    assert "proxy_set_header X-Nexus-Tenant $honeycomb_tenant;" in gate


def test_caller_scope_headers_and_anonymous_limit_in_both_assemblies(out):
    """gateway.v1 第九节：门子请求带原始方法；范围头 / 匿名头由网关覆盖（客户端写不进去）；
    匿名上报有专用限速区。手写的与生成的两份组装都要有，写法一致。"""
    _, _, gen = out
    hand = _render((install.ROOT / "deploy" / "nginx" / "templates" / "default.conf.template").read_text(encoding="utf-8"))
    gate = (install.ROOT / "modules" / "nginx-docker" / "nginx" / "gate.inc").read_text(encoding="utf-8")
    overwrite = ("auth_request_set $honeycomb_scope $upstream_http_x_nexus_scope;",
                 "auth_request_set $honeycomb_anonymous $upstream_http_x_nexus_anonymous;",
                 "proxy_set_header X-Nexus-Scope $honeycomb_scope;",
                 "proxy_set_header X-Nexus-Anonymous $honeycomb_anonymous;",
                 "proxy_set_header X-Nexus-Same-Host $honeycomb_same_host;")
    for line in overwrite:
        assert line in gate, line
    for name, nginx in (("hand", hand), ("generated", _render(gen) if "${HONEYCOMB_BASE_PATH}" in gen else gen)):
        verify = _location(nginx, "= /__auth_verify")
        assert "proxy_set_header X-Original-Method $request_method;" in verify, name
        assert "proxy_set_header X-Original-URI $request_uri;" in verify, name
        chip = _location(nginx, "= /__cockpit/current")  # 这条手写了门，没 include gate.inc
        for line in overwrite:
            assert line in chip, (name, line)
        # 限速：键只在「POST + 没有 Authorization + /api/core/agents/ 下」时非空；server 级生效、超了回 429
        assert 'map "$request_method:$http_authorization:$uri" $honeycomb_anon_key {' in nginx, name
        assert '"~^POST:[ \\t]*:/api/core/agents/" $binary_remote_addr;' in nginx, name
        assert "limit_req_zone $honeycomb_anon_key zone=honeycomb_anon:1m rate=120r/m;" in nginx, name
        assert nginx.index("limit_req_zone") < nginx.index("server {"), name
        assert "    limit_req zone=honeycomb_anon burst=60 nodelay;\n    limit_req_status 429;" in nginx, name
        # 每条转给后端的受保护路由都走 gate.inc（或上面那条手写的）：没有哪条漏掉覆盖
        for block in nginx.split("\n    location ")[1:]:
            if "auth_request /__auth_verify;" in block:
                assert "proxy_set_header X-Nexus-Scope $honeycomb_scope;" in block, (name, block[:60])


def _proxy_blocks(nginx: str) -> dict[str, str]:
    """每个带 proxy_pass 的 location → 它的块（命名位置 / 内部子请求也算）。"""
    blocks = {}
    for block in nginx.split("\n    location ")[1:]:
        block = block.split("\n    }", 1)[0]
        if "proxy_pass " in block:
            blocks[block.split(" {", 1)[0].strip()] = block
    return blocks


def test_request_body_limit_is_explicit_in_both_assemblies(out):
    """在场心跳的 app / title 不设长度上限（contract v2.17.2），靠网关的体上限兜底：1m 写明，不靠默认值。"""
    _, _, gen = out
    hand = _render((install.ROOT / "deploy" / "nginx" / "templates" / "default.conf.template").read_text(encoding="utf-8"))
    for conf in (hand, gen):
        assert "    client_max_body_size 1m;" in conf


def test_every_proxy_location_sets_tenant_scope_and_anonymous_headers(out, tmp_path):
    """gateway.v1 第九节：转给任何上游的 location 都不能让客户端自带的 X-Nexus-Tenant / Scope / Anonymous 过去。
    过了门的（auth_request，直接写或经 gate.inc）用认证服务的答复覆盖；没过门的（认证服务本身、验证子请求、
    不设门的路由）置空——nginx 不转发空值的头，客户端那份也一并丢掉。逐条枚举，新加的 location 漏了就红。"""
    _, _, gen = out
    hand = (install.ROOT / "deploy" / "nginx" / "templates" / "default.conf.template").read_text(encoding="utf-8")
    # 不设门的路由：生成器的 else 分支（模块声明 gated: false）
    mod = tmp_path / "root" / "modules" / "open-api"
    mod.mkdir(parents=True)
    (mod / "module.yaml").write_text("kind: backend\nservice: {image: svc, port: 80}\nroutes:\n  - {prefix: /open/, upstream: /open/, gated: false}\n",
                                     encoding="utf-8")
    (tmp_path / "root" / "contracts").mkdir()
    generate.emit(tmp_path / "root", {"modules": ["open-api"], "stubs": []}, tmp_path / "open-out")
    ungated = (tmp_path / "open-out" / "nginx" / "templates" / "default.conf.template").read_text(encoding="utf-8")
    gate = (install.ROOT / "modules" / "nginx-docker" / "nginx" / "gate.inc").read_text(encoding="utf-8")
    names = ("tenant", "scope", "anonymous")
    headers = ("X-Nexus-Tenant", "X-Nexus-Scope", "X-Nexus-Anonymous")
    same_host = "proxy_set_header X-Nexus-Same-Host $honeycomb_same_host;"   # 网关自己算的，不经 auth_request_set
    for name, tpl in (("hand", hand), ("generated", gen), ("ungated", ungated)):
        blocks = _proxy_blocks(_render(tpl))
        assert len(blocks) >= (4 if name != "ungated" else 1), (name, list(blocks))
        for head, block in blocks.items():
            if "include /etc/nginx/honeycomb/gate.inc;" in block:
                block += gate
            if "auth_request /__auth_verify;" in block:
                for n, h in zip(names, headers):
                    assert f"proxy_set_header {h} $honeycomb_{n};" in block, (name, head, h)
                    assert f"auth_request_set $honeycomb_{n} $upstream_http_{h.lower().replace('-', '_')};" in block, (name, head, h)
                assert same_host in block, (name, head)
            else:
                for h in (*headers, "X-Nexus-Same-Host"):
                    assert f'proxy_set_header {h} "";' in block, (name, head, h)
    assert "/open/" in _proxy_blocks(_render(ungated)) and "= /__auth_verify" not in _proxy_blocks(_render(ungated))
    # 没有 WebSocket / Upgrade 透传：范围拦截只管 HTTP，网关不替任何后端把连接升成 WebSocket
    for tpl in (hand, gen, gate):
        assert "Upgrade" not in tpl and "upgrade" not in tpl.replace("Upgrade-Insecure", "")


def test_generated_assembly_is_single_port_and_never_sends_the_port_header(out):
    """gateway.v1 第十三节：生成的组装只有 80。端口标记恒为空（空值的头 nginx 不转发），每条转发都把客户端自带的清掉：
    include gate.inc 的靠它那一行，别的各自写明。"""
    import re

    _, compose, nginx = out
    gen = _render(nginx)
    assert "listen 81" not in gen and "admin/" not in gen
    assert 'map $server_port $honeycomb_port { default ""; }' in gen and gen.count("$honeycomb_port {") == 1
    cleared = ('proxy_set_header X-Nexus-Port "";', "proxy_set_header X-Nexus-Port $honeycomb_port;",
               "include /etc/nginx/honeycomb/gate.inc;")
    blocks = re.split(r"(?m)^(?=    location )", gen)[1:]
    proxied = [b for b in blocks if "proxy_pass" in b]
    assert len(proxied) >= 4
    for block in proxied:
        assert sum(mark in block for mark in cleared) == 1, block.splitlines()[0]
    for head in ("= /__auth_verify", "/api/auth/"):
        assert 'proxy_set_header X-Nexus-Port "";' in _location(nginx, head), head
    assert len(compose["services"]["web"]["ports"]) == 1


def test_auth_upstream_and_extra_routes_are_replaceable(out):
    _, compose, nginx = out
    web = compose["services"]["web"]
    assert web["environment"]["AUTH_UPSTREAM"] == "${AUTH_UPSTREAM:-auth:8010}"
    for head, rw in (("/api/auth/", "rewrite (?s)^\\Q/api/auth/\\E(.*)$ /api/auth/$1 break;"),
                     ("= /__auth_verify", "rewrite ^ /api/auth/verify break;")):
        block = _location(nginx, head)
        assert 'set $honeycomb_auth "${AUTH_UPSTREAM}";' in block and rw in block, head
        assert "proxy_pass http://$honeycomb_auth;" in block, head
    assert "${HONEYCOMB_EXTRA_ROUTES_DIR:-../nginx/extra}:/etc/nginx/templates/extra:ro" in web["volumes"]
    assert "include /etc/nginx/conf.d/extra/*.conf;" in nginx
    assert "location @to_login" in nginx, "gateway.v1 冻结的名字"


def test_retired_assistant_pages_leave_no_tab_entry_in_the_meta(tmp_path):
    """没有 nav 的纯前端模块（assistant 两页已退役）不进 installed.json 的 tabs，不把整段 summary 当页签文字。"""
    _, meta = generate.emit(install.ROOT, install.resolve(["assistant"]), tmp_path)
    assert [t for t in meta["tabs"] if t["module"] == "assistant"] == []


def test_navbar_tabs_follow_installed_frontends(tmp_path):
    """只装 assistant：顶栏没有页签（两页已退役），计时芯片无去处，不出点了 404 的死页签。"""
    plan = install.resolve(["assistant"])
    generate.emit(install.ROOT, plan, tmp_path)
    nginx = _render((tmp_path / "nginx" / "templates" / "default.conf.template").read_text(encoding="utf-8"))
    assert """set $honeycomb_nav '{"home":"/","timer":null,"tabs":[]}';""" in nginx


def test_navbar_only_task_tab_same_in_hand_written_and_generated(out):
    """缺省组装的顶栏只有「任务」，手写与生成的两份逐字相同。"""
    _, _, nginx = out
    hand = _render((install.ROOT / "deploy" / "nginx" / "templates" / "default.conf.template").read_text(encoding="utf-8"))
    nav = """set $honeycomb_nav '{"home":"/hive/","timer":"/hive/","tabs":[{"href":"/hive/","label":"任务"}]}';"""
    assert nav in nginx and nav in hand


def test_ring_alone_no_longer_pulls_in_the_chat_backend():
    """聊天搬去待批准页之后，只装 ring 不再带上 agent / mcp；装 assistant 才带。"""
    assert "agent" not in install.resolve(["ring"])["modules"]
    assert {"agent", "mcp"} <= set(install.resolve(["assistant"])["modules"])


def test_hand_written_gateway_has_the_same_frozen_surface():
    hand = (install.ROOT / "deploy" / "nginx" / "templates" / "default.conf.template").read_text(encoding="utf-8")
    for needle in (
        "location = /__auth_verify {", "location @to_login {",
        'set $honeycomb_auth "${AUTH_UPSTREAM}";', 'set $honeycomb_base "${HONEYCOMB_BASE_PATH}";',
        "include /etc/nginx/conf.d/extra/*.conf;", 'proxy_set_header X-Nexus-Tenant "";',
    ):
        assert needle in hand, needle


def test_auth_accounts_file_lives_in_a_declared_named_volume(out):
    _, compose, _ = out
    auth = compose["services"]["auth"]
    assert "honeycomb_auth_data:/data" in auth["volumes"]
    assert auth["environment"]["AUTH_USERS_FILE"] == "/data/users.json"
    assert set(compose["volumes"]) == {"honeycomb_mongo_data", "honeycomb_auth_data", "honeycomb_agent_data", "honeycomb_pets_data"}
    hand = yaml.safe_load((install.ROOT / "deploy" / "docker-compose.yml").read_text(encoding="utf-8"))
    assert set(hand["volumes"]) == set(compose["volumes"])
    assert compose["services"]["nexus-core"]["environment"]["NEXUS_TENANT_STRICT"] == \
        hand["services"]["nexus-core"]["environment"]["NEXUS_TENANT_STRICT"]


def test_every_public_location_hangs_under_the_base_path(tmp_path):
    """挂子路径（/Cockpit/）时，对外的每一条 location 都在前缀下，转给后端时去掉前缀；
    只有容器健康检查与内部子请求例外。手写与生成的两份都查。"""
    plan = install.resolve(["hive", "ring", "assistant", "mcp"])
    generate.emit(install.ROOT, plan, tmp_path)
    hand = (install.ROOT / "deploy" / "nginx" / "templates" / "default.conf.template").read_text(encoding="utf-8")
    gen = (tmp_path / "nginx" / "templates" / "default.conf.template").read_text(encoding="utf-8")
    for name, tpl in (("hand", hand), ("generated", gen)):
        nginx = _render(tpl, "/Cockpit/")
        for line in nginx.splitlines():
            t = line.strip()
            if t.startswith("location ") and not t.startswith("location @"):
                path = t.split()[2] if t.split()[1] == "=" else t.split()[1]
                assert path.startswith("/Cockpit/") or path in ("/healthz", "/__auth_verify"), (name, t)
            if t.startswith("return 302"):
                assert t.split()[2].startswith("/Cockpit/"), (name, t)
        assert "rewrite (?s)^\\Q/Cockpit/api/core/\\E(.*)$ /api/core/$1 break;" in nginx, name
        assert "rewrite (?s)^\\Q/Cockpit/api/auth/\\E(.*)$ /api/auth/$1 break;" in nginx, name
        assert "proxy_redirect http://nexus-core:8000/api/core/ /Cockpit/api/core/;" in nginx, name
        assert '"home":"/Cockpit/hive/"' in nginx, name


def _bridge_checks(block: str, name: str) -> None:
    for needle in ("include /etc/nginx/honeycomb/gate.inc;", 'proxy_set_header Cookie "";',
                   'proxy_set_header Authorization "";', "proxy_buffering off;"):
        assert needle in block, (name, needle)
    assert "proxy_pass http://$" in block, (name, "上游须运行期解析（变量 proxy_pass）")


def test_ai_bridge_routes_hand_and_generated(out):
    """gateway.v1 第八节：过门、清凭据头、关缓冲、运行期解析；网关不等 mcp，mcp 与网关同在 AI 桥内网。"""
    _, compose, nginx = out
    hand = _render((install.ROOT / "deploy" / "nginx" / "templates" / "default.conf.template").read_text(encoding="utf-8"))
    for prefix in ("/api/mcp/", "/api/agent/"):
        _bridge_checks(_location(hand, prefix), "hand " + prefix)
    assert 'set $honeycomb_agent "${AGENT_UPSTREAM}";' in hand
    block = _location(nginx, "/api/mcp/")
    _bridge_checks(block, "generated")
    assert "rewrite (?s)^\\Q/api/mcp/\\E(.*)$ /api/mcp/$1 break;" in block
    web, mcp = compose["services"]["web"], compose["services"]["mcp"]
    assert "mcp" not in web["depends_on"], "缺了 mcp 网关也得起"
    assert set(web["networks"]) == set(mcp["networks"]) == {"honeycomb-net", "honeycomb-agent-net"}
    assert compose["networks"]["honeycomb-agent-net"] == {"driver": "bridge"}
    assert compose["services"]["nexus-core"]["networks"] == ["honeycomb-net"], "nexus-core 不上 AI 桥内网"
    # 聊天后端只在 AI 桥内网（够不着 nexus-core / auth / mongo），网关不等它；聊天记录在自己的卷里
    agent = compose["services"]["agent"]
    assert agent["networks"] == ["honeycomb-agent-net"] and "agent" not in web["depends_on"]
    assert agent["volumes"] == ["honeycomb_agent_data:/data"] and "honeycomb_agent_data" in compose["volumes"]
    assert 'set $honeycomb_up_' in _location(nginx, "/api/agent/") and "proxy_read_timeout 300s;" in _location(nginx, "/api/agent/")
    assert hand_c_agent_only_on_bridge()
    hand_c = yaml.safe_load((install.ROOT / "deploy" / "docker-compose.yml").read_text(encoding="utf-8"))
    assert "honeycomb-agent-net" in hand_c["networks"]
    for svc in ("nexus-core", "auth", "mongo"):
        assert "honeycomb-agent-net" not in hand_c["services"][svc]["networks"], svc
    assert "mcp" not in hand_c["services"]["web"].get("depends_on", {})
    assert hand_c["services"]["mcp"]["environment"]["NEXUS_TENANT_STRICT"] == \
        hand_c["services"]["nexus-core"]["environment"]["NEXUS_TENANT_STRICT"]


def test_builtin_chat_is_optional_in_all_three_composes(out):
    """2026-10-14（v0.4）：内置聊天缺省不起——手写 / 发布版 / 生成的 compose 里 agent 都在 profile agent 下；
    网关不等它（缺省组装里它根本不存在）；别的服务不能误挂这个 profile。"""
    _, gen, _ = out
    hand = yaml.safe_load((install.ROOT / "deploy" / "docker-compose.yml").read_text(encoding="utf-8"))
    rel = yaml.safe_load((install.ROOT / "release" / "docker-compose.yml").read_text(encoding="utf-8"))
    for name, c in (("generated", gen), ("hand", hand), ("release", rel)):
        assert c["services"]["agent"]["profiles"] == ["agent"], name
        assert [k for k, v in c["services"].items() if "profiles" in v and k not in ("agent", "pets-download")] == [], name
        assert "agent" not in c["services"]["web"].get("depends_on", {}), name


def test_empty_agent_upstream_never_reaches_dns_but_keeps_the_gate():
    """v0.4：AGENT_UPSTREAM 缺省为空 = 内置聊天没开。空值渲染出来必须改指回环死地址（不查 DNS、不转发）；
    且只能用 set——return 会跑在 auth_request 之前，未登录就不再 302。三份 compose 的缺省值都是空。"""
    hand = (install.ROOT / "deploy" / "nginx" / "templates" / "default.conf.template").read_text(encoding="utf-8")
    rendered = _render(hand).replace("${AGENT_UPSTREAM}", "")          # envsubst 把空值换进去
    block = _location(rendered, "/api/agent/")
    assert 'set $honeycomb_agent "";' in block
    assert 'if ($honeycomb_agent = "") { set $honeycomb_agent "127.0.0.1:1"; }' in block
    assert block.index("gate.inc") < block.index("proxy_pass")
    assert not [l for l in block.splitlines() if l.strip().startswith("return") or "{ return" in l]
    for f in ("deploy/docker-compose.yml", "release/docker-compose.yml"):
        c = yaml.safe_load((install.ROOT / f).read_text(encoding="utf-8"))
        assert c["services"]["web"]["environment"]["AGENT_UPSTREAM"] == "${AGENT_UPSTREAM:-}", f
    assert "AGENT_UPSTREAM= " in (install.ROOT / "release" / "web.Dockerfile").read_text(encoding="utf-8")


def hand_c_agent_only_on_bridge() -> bool:
    hand_c = yaml.safe_load((install.ROOT / "deploy" / "docker-compose.yml").read_text(encoding="utf-8"))
    rel = yaml.safe_load((install.ROOT / "release" / "docker-compose.yml").read_text(encoding="utf-8"))
    return all(c["services"]["agent"]["networks"] == ["honeycomb-agent-net"] for c in (hand_c, rel))


def test_bridge_route_upstream_env(tmp_path):
    """聊天后端那种可由 .env 换的上游：upstreamEnv → 模板里写变量、web 带缺省值、envsubst 放行。"""
    mod = tmp_path / "modules" / "agent"
    mod.mkdir(parents=True)
    (mod / "module.yaml").write_text(
        "kind: backend\nservice: {image: x, port: 8030, networks: [honeycomb-agent-net]}\n"
        "routes:\n  - {prefix: /api/agent/, upstream: /api/agent/, gated: true, bridge: true,"
        " upstreamEnv: AGENT_UPSTREAM, readTimeout: 300}\n", encoding="utf-8")
    stub = install.ROOT / "contracts" / "auth.gate.v1"
    (tmp_path / "contracts").mkdir()
    (tmp_path / "contracts" / "auth.gate.v1").symlink_to(stub)
    generate.emit(tmp_path, {"modules": ["agent"], "stubs": []}, tmp_path / "out")
    compose = yaml.safe_load((tmp_path / "out" / "docker-compose.yml").read_text(encoding="utf-8"))
    env = compose["services"]["web"]["environment"]
    assert env["AGENT_UPSTREAM"] == "${AGENT_UPSTREAM:-}"   # v0.4：缺省空 = 不转发，不能让网关去 DNS 找 agent
    assert env["NGINX_ENVSUBST_FILTER"] == "^(AUTH_UPSTREAM|AGENT_UPSTREAM|HONEYCOMB_)"
    block = _location(_render((tmp_path / "out" / "nginx" / "templates" / "default.conf.template").read_text(
        encoding="utf-8")), "/api/agent/")
    assert 'set $honeycomb_up_0 "${AGENT_UPSTREAM}";' in block and "proxy_read_timeout 300s;" in block
    assert 'if ($honeycomb_up_0 = "") { set $honeycomb_up_0 "127.0.0.1:1";' in block


def test_bridge_route_must_be_gated(tmp_path):
    mod = tmp_path / "modules" / "x"
    mod.mkdir(parents=True)
    (mod / "module.yaml").write_text(
        "kind: backend\nservice: {image: x, port: 1}\nroutes:\n  - {prefix: /api/x/, bridge: true}\n"
        "static:\n  - {prefix: /y/, root: ., gated: true}\n", encoding="utf-8")
    (tmp_path / "contracts").mkdir()
    (tmp_path / "contracts" / "auth.gate.v1").symlink_to(install.ROOT / "contracts" / "auth.gate.v1")
    with pytest.raises(generate.BadManifest, match="gated"):
        generate.emit(tmp_path, {"modules": ["x"], "stubs": []}, tmp_path / "out")


def test_every_upstream_is_resolved_at_runtime(tmp_path):
    """写死主机名的 proxy_pass 只在 nginx 启动时解析一次：后端被单独重建换了 IP，
    网关就一直 502（2026-09-30 真机）。每条 proxy_pass 都得是变量形式、配 Docker DNS。"""
    plan = install.resolve(["hive", "ring", "assistant"])   # 含 AI 桥路由（agent、mcp）
    generate.emit(install.ROOT, plan, tmp_path)
    hand = (install.ROOT / "deploy" / "nginx" / "templates" / "default.conf.template").read_text(encoding="utf-8")
    gen = (tmp_path / "nginx" / "templates" / "default.conf.template").read_text(encoding="utf-8")
    for name, tpl in (("hand", hand), ("generated", gen)):
        assert tpl.count("resolver 127.0.0.11 valid=10s ipv6=off;") == 1, name   # server 级一条管全部
        passes = [t.strip() for t in tpl.splitlines() if t.strip().startswith("proxy_pass ")]
        assert len(passes) >= 4, (name, passes)
        for t in passes:
            assert re.fullmatch(r"proxy_pass http://\$honeycomb_\w+;", t), (name, t)


def test_same_host_marker_in_every_assembly(out, tmp_path):
    """gateway.v1 第十节：X-Nexus-Same-Host 由网关按对端地址算（geo），开关 HONEYCOMB_SAME_HOST_TRUSTED；
    手写、生成、发布三份组装都要挂上同一个脚本、带同一个开关。"""
    import subprocess
    _, compose, _ = out
    mount = "same-host.sh:/docker-entrypoint.d/15-honeycomb-same-host.sh:ro"
    hand = yaml.safe_load((install.ROOT / "deploy" / "docker-compose.yml").read_text(encoding="utf-8"))["services"]["web"]
    rel = yaml.safe_load((install.ROOT / "release" / "docker-compose.yml").read_text(encoding="utf-8"))["services"]["web"]
    for name, web in (("hand", hand), ("generated", compose["services"]["web"]), ("release", rel)):
        assert web["environment"]["HONEYCOMB_SAME_HOST_TRUSTED"] == "${HONEYCOMB_SAME_HOST_TRUSTED:-true}", name
    for name, web in (("hand", hand), ("generated", compose["services"]["web"])):
        assert any(v.endswith(mount) for v in web["volumes"]), name
    assert "/docker-entrypoint.d/15-honeycomb-same-host.sh" in (install.ROOT / "release" / "web.Dockerfile").read_text(encoding="utf-8")
    # 脚本本身：缺省认回环（网关地址取决于容器里的路由），false 时只剩 default ""
    script = install.ROOT / "modules" / "nginx-docker" / "nginx" / "same-host.sh"
    text = script.read_text(encoding="utf-8").replace("/etc/nginx/conf.d/00-honeycomb-same-host.conf", str(tmp_path / "geo.conf"))
    (tmp_path / "sh.sh").write_text(text, encoding="utf-8")
    for env, want in (("true", True), ("false", False)):
        subprocess.run(["sh", str(tmp_path / "sh.sh")], check=True, env={"HONEYCOMB_SAME_HOST_TRUSTED": env, "PATH": "/usr/bin:/bin"})
        geo = (tmp_path / "geo.conf").read_text(encoding="utf-8")
        assert "geo $remote_addr $honeycomb_same_host {" in geo and 'default "";' in geo
        assert ("127.0.0.0/8 1;" in geo) is want, env


def test_same_host_trusts_only_loopback_and_exact_default_gateway(tmp_path):
    """不猜子网的 .1：只认默认路由 via 的确切地址；读不到就只剩回环；别的私网地址（如 172.18.0.5）不标。"""
    import subprocess
    script = install.ROOT / "modules" / "nginx-docker" / "nginx" / "same-host.sh"
    text = script.read_text(encoding="utf-8").replace("/etc/nginx/conf.d/00-honeycomb-same-host.conf", str(tmp_path / "geo.conf"))
    (tmp_path / "sh.sh").write_text(text, encoding="utf-8")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "ip").write_text("#!/bin/sh\ncase \"$*\" in\n *default*) echo 'default via 172.18.0.254 dev eth0';;\n"
                             " *) echo '172.18.0.0/16 dev eth0 scope link src 172.18.0.9';;\nesac\n", encoding="utf-8")
    (fake / "ip").chmod(0o755)
    run = lambda path: subprocess.run(["/bin/sh", str(tmp_path / "sh.sh")], check=True,
                                      env={"PATH": path}) and (tmp_path / "geo.conf").read_text(encoding="utf-8")
    geo = run(f"{fake}:/usr/bin:/bin")
    assert "172.18.0.254 1;" in geo and "127.0.0.0/8 1;" in geo
    for other in ("172.18.0.1 ", "172.18.0.5 ", "172.18.0.9 ", "172.18.0.0"):
        assert other not in geo, other
    (fake / "ip").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")   # 读不到默认网关：失败即关
    geo = run(f"{fake}:/usr/bin:/bin")
    assert "127.0.0.0/8 1;" in geo and "172." not in geo


def test_pets_download_is_one_shot_and_web_does_not_wait_for_it(out):
    """desktop.pet.v1「三·2」：一次性下载器，三份 compose 一致；素材只进命名卷，web 不依赖它。"""
    _, gen, _ = out
    hand = yaml.safe_load((install.ROOT / "deploy" / "docker-compose.yml").read_text(encoding="utf-8"))
    rel = yaml.safe_load((install.ROOT / "release" / "docker-compose.yml").read_text(encoding="utf-8"))
    for name, c, code in (("generated", gen, "../../modules/desktop-pet"), ("hand", hand, "../modules/desktop-pet"),
                          ("release", rel, "./pets-download")):
        svc = c["services"]["pets-download"]
        assert svc["image"] == "node:22-alpine", name
        assert svc["restart"] == "no", name
        assert svc["profiles"] == ["pets"], name
        assert svc["command"] == ["node", "/app/download-server.js"], name
        assert svc["volumes"] == [f"{code}:/app:ro", "honeycomb_pets_data:/pets"], name
        assert "honeycomb_pets_data" in c["volumes"], name
        assert "pets-download" not in c["services"]["web"].get("depends_on", {}), name
        assert "honeycomb_pets_data:/usr/share/nginx/html/hive-pets:ro" in c["services"]["web"]["volumes"], name
    shipped = (install.ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    # 下载器 require 的每个本目录文件都得随 Release 发出去、被两个安装脚本取下来——漏一个，pets-download 一启动就找不到模块
    pet = install.ROOT / "modules" / "desktop-pet"
    needed = {"download-server.js"}
    for js in ("download-server.js", "assets-download.js"):
        needed |= {m if "." in m else m + ".js" for m in re.findall(r"require\('\./([^']+)'\)", (pet / js).read_text(encoding="utf-8"))}
    assert needed == {"assets-download.js", "download-server.js", "manifest.json", "manifest-stills.json", "mood-map.json"}
    names = " ".join(sorted(needed))
    assert names in shipped
    assert names in (install.ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert names in (install.ROOT / "release" / "honeycomb-install.sh").read_text(encoding="utf-8")
    assert ", ".join(f"'{n}'" for n in sorted(needed)) in (install.ROOT / "release" / "honeycomb-install.ps1").read_text(encoding="utf-8")
    for f in ("honeycomb-install.sh", "honeycomb-install.ps1"):
        t = (install.ROOT / "release" / f).read_text(encoding="utf-8")
        assert t.index("up -d --wait") < t.index("--profile pets up -d pets-download"), f
