"""「团队」页的网关路由（auth.gate v1.6、gateway.v1 第十一节）。写法同 test_hive_routes.py，不起 nginx。"""

from __future__ import annotations

import re

import pytest

from test_hive_routes import COMPOSE, ROOT, TEMPLATE, _pick

RELEASE_COMPOSE = ROOT / "release" / "docker-compose.yml"
WEB_DOCKERFILE = ROOT / "release" / "web.Dockerfile"
TEAM_PAGE = ROOT / "contracts" / "auth.gate.v1" / "stub" / "team" / "index.html"


@pytest.mark.parametrize("base", ["/", "/Cockpit/"])
def test_team_page_is_gated_and_served_from_its_own_directory(base: str) -> None:
    body = _pick(base, base + "team/")
    assert "include /etc/nginx/honeycomb/gate.inc;" in body
    assert "inject.inc" not in body  # 页面自带顶栏，不再注入网关顶栏
    assert "alias /usr/share/nginx/html/team/;" in body
    assert f"{base}team/index.html" in body
    assert "team/" not in _pick(base, base + "hive/app.js")


def test_gateway_does_not_forbid_same_origin_framing() -> None:
    text = TEMPLATE.read_text(encoding="utf-8") + (ROOT / "modules/nginx-docker/nginx/inject.inc").read_text(encoding="utf-8")
    directives = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    assert not re.search(r"X-Frame-Options|frame-ancestors", directives, re.I)


def test_team_directory_is_mounted_and_baked_into_the_image() -> None:
    assert "../contracts/auth.gate.v1/stub/team:/usr/share/nginx/html/team:ro" in COMPOSE.read_text(encoding="utf-8")
    assert "COPY contracts/auth.gate.v1/stub/team /usr/share/nginx/html/team" in WEB_DOCKERFILE.read_text(encoding="utf-8")
    assert TEAM_PAGE.is_file()


@pytest.mark.parametrize("path", [COMPOSE, RELEASE_COMPOSE])
def test_auth_service_gets_team_admins(path) -> None:
    assert "AUTH_TEAM_ADMINS: ${AUTH_TEAM_ADMINS:-}" in path.read_text(encoding="utf-8")


def test_team_page_uses_only_relative_urls_and_no_external_resources() -> None:
    text = TEAM_PAGE.read_text(encoding="utf-8")
    assert not re.search(r"""(?:src|href)=["']?(?:https?:)?//""", text) and "http://" not in text and "https://" not in text
    assert "../hive/" in text and "../api/auth/team" in text and "这个账号不是团队管理员" in text
