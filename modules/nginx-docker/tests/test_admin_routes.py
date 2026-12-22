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
ADMIN_ONLY_404 = "if ($honeycomb_port = admin) { return 404; }"
BASES = ["/", "/Cockpit/"]


def _template() -> str:
    return TEMPLATE.read_text(encoding="utf-8")


def test_two_listeners_and_the_side_comes_from_the_listener_not_the_client() -> None:
    text = _template()
    assert re.search(r"^\s*listen 80;", text, re.M) and re.search(r"^\s*listen 81;", text, re.M)
    m = re.search(r"map \$server_port \$honeycomb_port \{(.*?)\}", text, re.S)
    assert m and re.search(r"\b81\s+admin;", m.group(1)) and re.search(r"default\s+employee;", m.group(1))
    # 变量的值只来自 map；没有任何地方用客户端的头（$http_*）去定它
    assert not re.search(r"set \$honeycomb_port|\$http_x_nexus_port", text)


def test_port_header_is_set_in_every_location_that_proxies() -> None:
    header = re.compile(r"proxy_set_header X-Nexus-Port \$honeycomb_port;")
    for base in BASES:
        seen = []
        for mod, path, body in _blocks(base):
            if "proxy_pass" not in body:
                continue
            seen.append(path)
            assert header.search(body), (base, path)
        assert {"/__auth_verify", base + "api/auth/", base + "__cockpit/current", base + "api/core/",
                base + "api/mcp/", base + "api/agent/"} <= set(seen)
    assert len(header.findall(_template())) == 6  # 每个转出去的 location 一处；新加了转发的 location 要补


@pytest.mark.parametrize("base", BASES)
def test_admin_page_is_gated_not_injected_and_employee_gets_404(base: str) -> None:
    body = _pick(base, base + "admin/")
    assert "if ($honeycomb_port = employee) { return 404; }" in body
    assert "include /etc/nginx/honeycomb/gate.inc;" in body
    assert "inject.inc" not in body  # 页面自带顶栏
    assert "alias /usr/share/nginx/html/admin/;" in body and f"{base}admin/index.html" in body
    assert body.index("return 404") < body.index("gate.inc")
    bare = _pick(base, base + "admin")
    assert "if ($honeycomb_port = employee) { return 404; }" in bare and f"return 302 {base}admin/;" in bare
    assert "admin/" not in _pick(base, base + "hive/app.js")


@pytest.mark.parametrize("base", BASES)
@pytest.mark.parametrize("uri", ["team", "team/", "team/index.html"])
def test_team_redirects_to_admin_on_the_admin_port_and_is_404_on_the_employee_port(base: str, uri: str) -> None:
    body = _pick(base, base + uri)
    assert f"if ($honeycomb_port = admin) {{ return 302 {base}admin/; }}" in body
    assert "return 404;" in body and "alias" not in body and "gate.inc" not in body


@pytest.mark.parametrize("base", BASES)
def test_site_root_goes_to_admin_page_on_the_admin_port_and_to_hive_on_the_employee_port(base: str) -> None:
    body = _pick(base, base)
    assert f"if ($honeycomb_port = admin) {{ return 302 {base}admin/; }}" in body and f"return 302 {base}hive/;" in body


@pytest.mark.parametrize("base", BASES)
@pytest.mark.parametrize("uri", ["api/mcp/", "api/agent/", "ring/", "timer", "timer/", "assistant", "assistant/x",
                                 "auto", "auto/x", "index.html", "anything-else"])
def test_admin_port_has_no_other_routes(base: str, uri: str) -> None:
    assert ADMIN_ONLY_404 in _pick(base, base + uri)


@pytest.mark.parametrize("base", BASES)
@pytest.mark.parametrize("uri", ["login/", "api/auth/login", "__cockpit/navbar.js", "favicon.ico", "hive/", "hive/mini",
                                 "hive/pets/x/pack.json", "api/core/health"])
def test_routes_shared_by_both_ports_are_not_blocked_on_either(base: str, uri: str) -> None:
    assert ADMIN_ONLY_404 not in _pick(base, base + uri)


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
