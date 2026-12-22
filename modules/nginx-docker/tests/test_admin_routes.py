"""管理端口与员工端口的网关路由（gateway.v1 第十三节、auth.gate v1.10）。写法同 test_hive_routes.py，不起 nginx：
把模板按 envsubst 的口径渲染，按 nginx 的 location 选择规则找出每个请求落在哪一段，核对那一段写了什么。真起网关的核对在
deploy/smoke.sh 与 deploy/test/gateway_contract.sh（CI 的「组装冒烟」「发布包」「网关契约」）。"""

from __future__ import annotations

import re

import pytest

from test_hive_routes import COMPOSE, ROOT, TEMPLATE, _blocks, _pick

RELEASE_COMPOSE = ROOT / "release" / "docker-compose.yml"
WEB_DOCKERFILE = ROOT / "release" / "web.Dockerfile"
ADMIN_PAGE = ROOT / "contracts" / "auth.gate.v1" / "stub" / "admin" / "index.html"
BASES = ["/", "/Cockpit/"]


def _template() -> str:
    return TEMPLATE.read_text(encoding="utf-8")


def _refused(base: str, port: str, uri: str) -> bool:
    """按 nginx 的 map 规则（先字面、再按书写顺序第一条匹配的正则、最后 default）算 $honeycomb_port_refused。"""
    text = _template().replace("${HONEYCOMB_BASE_PATH}", base)
    table = re.search(r'map "\$honeycomb_port:\$uri" \$honeycomb_port_refused \{(.*?)\n\}', text, re.S).group(1)
    default, key = None, f"{port}:{uri}"
    for line in table.strip().splitlines():
        if line.split()[0] == "default":
            default = line.split()[1].rstrip(";")
    for pattern, value in re.findall(r'^\s*"~(.*)" ([01]);$', table, re.M):
        if re.search(re.sub(r"\\Q(.*?)\\E", lambda m: re.escape(m.group(1)), pattern), key):
            return value == "1"
    return default == "1"


def test_two_listeners_and_the_side_comes_from_the_listener_not_the_client() -> None:
    text = _template()
    assert re.search(r"^\s*listen 80;", text, re.M) and re.search(r"^\s*listen 81;", text, re.M)
    m = re.search(r"map \$server_port \$honeycomb_port \{(.*?)\}", text, re.S)
    assert m and re.search(r"\b81\s+admin;", m.group(1)) and re.search(r"default\s+employee;", m.group(1))
    # 变量的值只来自 map；没有任何地方用客户端的头（$http_*）去定它
    assert not re.search(r"set \$honeycomb_port|\$http_x_nexus_port", text)


def test_port_header_is_set_in_every_location_that_proxies() -> None:
    """过门的路由由 gate.inc 带上端口头；不 include 它的转发（verify 子请求、api/auth/、__cockpit/current）各自写明。"""
    header = "proxy_set_header X-Nexus-Port $honeycomb_port;"
    gate = (ROOT / "modules/nginx-docker/nginx/gate.inc").read_text(encoding="utf-8")
    assert [l for l in gate.splitlines() if not l.startswith("#")].count(header) == 1
    for base in BASES:
        seen, explicit = [], []
        for mod, path, body in _blocks(base):
            if "proxy_pass" not in body:
                continue
            seen.append(path)
            gated = "include /etc/nginx/honeycomb/gate.inc;" in body
            assert gated != (header in body), (base, path)  # 恰好一处：两处都写会发两遍，都不写客户端自带的就漏过去
            if not gated:
                explicit.append(path)
        assert {"/__auth_verify", base + "api/auth/", base + "__cockpit/current", base + "api/core/",
                base + "api/mcp/", base + "api/agent/"} <= set(seen)
        assert sorted(explicit) == sorted(["/__auth_verify", base + "api/auth/", base + "__cockpit/current"])


@pytest.mark.parametrize("base", BASES)
def test_admin_page_is_gated_and_not_injected(base: str) -> None:
    body = _pick(base, base + "admin/")
    assert "include /etc/nginx/honeycomb/gate.inc;" in body
    assert "inject.inc" not in body  # 页面自带顶栏
    assert "alias /usr/share/nginx/html/admin/;" in body and f"{base}admin/index.html" in body
    assert f"return 302 {base}admin/;" in _pick(base, base + "admin")
    assert "admin/" not in _pick(base, base + "hive/app.js")


@pytest.mark.parametrize("base", BASES)
@pytest.mark.parametrize("uri", ["team", "team/", "team/index.html"])
def test_team_redirects_to_admin(base: str, uri: str) -> None:
    body = _pick(base, base + uri)
    assert f"return 302 {base}admin/;" in body and "alias" not in body and "gate.inc" not in body


@pytest.mark.parametrize("base", BASES)
def test_site_root_goes_to_admin_page_on_the_admin_port_and_to_hive_on_the_employee_port(base: str) -> None:
    body = _pick(base, base)
    assert f"if ($honeycomb_port = admin) {{ return 302 {base}admin/; }}" in body and f"return 302 {base}hive/;" in body


def test_refusal_is_decided_once_before_any_location() -> None:
    text = _template()
    check = "if ($honeycomb_port_refused) { return 404; }"
    assert text.count(check) == 1 and text.index(check) < text.index("    location ")
    assert text.index("server {") < text.index(check)
    assert "$honeycomb_port = employee" not in text and text.count("$honeycomb_port = admin") == 1  # 只剩站点根那一处


@pytest.mark.parametrize("base", BASES)
@pytest.mark.parametrize("uri", ["admin", "admin/", "admin/index.html", "team", "team/", "team/index.html"])
def test_employee_port_refuses_admin_and_team(base: str, uri: str) -> None:
    assert _refused(base, "employee", base + uri)


@pytest.mark.parametrize("base", BASES)
@pytest.mark.parametrize("uri", ["", "hive/", "login/", "api/auth/login", "api/core/views/tree", "api/mcp/", "api/agent/x",
                                 "ring/", "timer", "assistant/x", "__cockpit/current", "administrator", "teams/x",
                                 "__echo_tenant", "anything-else"])
def test_employee_port_refuses_nothing_else(base: str, uri: str) -> None:
    assert not _refused(base, "employee", base + uri)
    assert not _refused(base, "employee", "/healthz") and not _refused(base, "employee", "/__auth_verify")


@pytest.mark.parametrize("base", BASES)
@pytest.mark.parametrize("uri", ["", "admin", "admin/", "admin/index.html", "team", "team/", "team/x", "login", "login/",
                                 "login/login.js", "api/auth/login", "api/auth/team/accounts", "api/core/views/tree",
                                 "__cockpit/navbar.js", "__cockpit/current", "favicon.ico", "favicon.svg", "hive", "hive/",
                                 "hive/mini", "hive/pets/x/pack.json", "hive/index.html"])
def test_admin_port_serves_its_own_routes(base: str, uri: str) -> None:
    assert not _refused(base, "admin", base + uri)
    assert not _refused(base, "admin", "/healthz") and not _refused(base, "admin", "/__auth_verify")


@pytest.mark.parametrize("base", BASES)
@pytest.mark.parametrize("uri", ["api/mcp/", "api/mcp/x", "api/agent/health", "ring/", "timer", "timer/", "assistant",
                                 "assistant/x", "auto", "auto/x", "index.html", "anything-else", "administrator", "hivex",
                                 "api/core", "api/corex/y", "api/authx", "favicon.icox", "__echo_tenant", "my-app/",
                                 "hive/a\nb", "admin\n/x"])
def test_admin_port_refuses_everything_else(base: str, uri: str) -> None:
    assert _refused(base, "admin", base + uri)


def test_admin_port_refuses_paths_outside_the_site_prefix() -> None:
    for uri in ["/", "/admin/", "/hive/", "/api/core/x", "/login/"]:
        assert _refused("/Cockpit/", "admin", uri)
    assert _refused("/Cockpit/", "admin", "/__echo_backend") and _refused("/", "admin", "/healthzz")


@pytest.mark.parametrize("base", BASES)
def test_failed_gate_goes_to_the_login_of_the_same_port(base: str) -> None:
    text = _template().replace("${HONEYCOMB_BASE_PATH}", base)
    assert f"location @to_login {{\n        return 302 {base}login/;" in text
    assert not re.search(r"return 30\d \S*(://|:8[0-9]{3})", text)  # 跳转全是相对地址，不写死端口


def test_gateway_does_not_forbid_same_origin_framing() -> None:
    text = _template() + (ROOT / "modules/nginx-docker/nginx/inject.inc").read_text(encoding="utf-8")
    directives = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    assert not re.search(r"X-Frame-Options|frame-ancestors", directives, re.I)


def test_admin_directory_is_mounted_and_baked_into_the_image() -> None:
    assert "../contracts/auth.gate.v1/stub/admin:/usr/share/nginx/html/admin:ro" in COMPOSE.read_text(encoding="utf-8")
    assert "COPY contracts/auth.gate.v1/stub/admin /usr/share/nginx/html/admin" in WEB_DOCKERFILE.read_text(encoding="utf-8")
    assert ADMIN_PAGE.is_file() and not (ADMIN_PAGE.parents[1] / "team").exists()


@pytest.mark.parametrize("path", [COMPOSE, RELEASE_COMPOSE])
def test_compose_maps_the_admin_port_and_tells_the_auth_service_both_addresses(path) -> None:
    text = path.read_text(encoding="utf-8")
    assert '- "${HONEYCOMB_BIND:-127.0.0.1:8800}:80"' in text
    assert '- "${HONEYCOMB_ADMIN_BIND:-127.0.0.1:8831}:81"' in text
    assert "AUTH_EMPLOYEE_BIND: ${HONEYCOMB_BIND:-127.0.0.1:8800}" in text
    assert "AUTH_ADMIN_BIND: ${HONEYCOMB_ADMIN_BIND:-127.0.0.1:8831}" in text


def test_env_example_documents_the_admin_bind() -> None:
    assert re.search(r"^HONEYCOMB_ADMIN_BIND=127\.0\.0\.1:8831$", (ROOT / "deploy" / ".env.example").read_text(encoding="utf-8"), re.M)


@pytest.mark.parametrize("path", [COMPOSE, RELEASE_COMPOSE])
def test_auth_service_gets_team_admins(path) -> None:
    assert "AUTH_TEAM_ADMINS: ${AUTH_TEAM_ADMINS:-}" in path.read_text(encoding="utf-8")


def test_admin_page_uses_only_relative_urls_and_no_external_resources() -> None:
    text = ADMIN_PAGE.read_text(encoding="utf-8")
    assert not re.search(r"""(?:src|href)=["']?(?:https?:)?//""", text) and "http://" not in text and "https://" not in text
    assert "../hive/" in text and "../api/auth/team" in text and "这个账号不是团队管理员" in text
    assert "我的蜂巢" not in text and "不看了" in text
