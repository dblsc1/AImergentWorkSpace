"""管理页（stub/admin/index.html，原「团队」页）的账号区：真浏览器打开静态文件，auth 的接口全部在浏览器侧桩掉。

没装 playwright 时整份跳过（安装器那一组只装了 pytest）；CI 里由「assistant 页面测试」那个 job 跑。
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

STUB_DIR = Path(__file__).resolve().parents[1] / "stub"


class Fake:
    """auth 的几个端点：成员表在内存里，改账号的请求照契约的状态码回。"""

    def __init__(self) -> None:
        self.members = [{"id": "u_b", "name": "bob", "disabled": False}, {"id": "u_c", "name": "carol", "disabled": True}]
        self.calls: list[tuple[str, str, dict | None]] = []
        self.fail: tuple[int, str] | None = None
        self.viewing: dict | None = None

    def handle(self, route) -> None:
        req = route.request
        path = req.url.split("/api/auth/", 1)[1]
        body = json.loads(req.post_data) if req.post_data else None
        self.calls.append((req.method, path, body))
        if req.method == "GET" and path == "team":
            return self._json(route, 200, {"ok": True, "members": self.members, "viewing": self.viewing})
        if path == "team/view":
            who = next((m for m in self.members if m["id"] == (body or {}).get("user")), None)
            self.viewing = {"id": who["id"], "name": who["name"]} if who else None
            return route.fulfill(status=204)
        if self.fail:
            return self._json(route, self.fail[0], {"ok": False, "error": self.fail[1]})
        if path == "team/accounts":
            self.members.append({"id": "u_new", "name": body["name"], "disabled": False})
            return self._json(route, 201, {"ok": True, "user": {"id": "u_new", "name": body["name"]}})
        if path in ("team/accounts/disable", "team/accounts/enable"):
            for m in self.members:
                if m["id"] == body["user"]:
                    m["disabled"] = path.endswith("disable")
        route.fulfill(status=204)

    @staticmethod
    def _json(route, status: int, body: dict) -> None:
        route.fulfill(status=status, content_type="application/json", body=json.dumps(body))

    def posts(self, path: str) -> list[dict | None]:
        return [b for m, p, b in self.calls if m == "POST" and p == path]


@pytest.fixture(scope="module")
def site():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(STUB_DIR))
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


@pytest.fixture
def page(browser, site):
    pg = browser.new_page()
    fake = Fake()
    pg.route(re.compile(r".*/api/auth/.*"), fake.handle)
    pg.route(re.compile(r".*/hive/.*"), lambda r: r.fulfill(status=200, content_type="text/html", body="hive"))
    pg.route(re.compile(r".*/login/$"), lambda r: r.fulfill(status=200, content_type="text/html", body="login"))
    pg.fake = fake  # type: ignore[attr-defined]
    pg.goto(site + "/admin/index.html")
    pg.wait_for_selector("#accounts:not([hidden])")
    pg.click("#accounts summary")
    yield pg
    pg.close()


def test_error_lines_and_row_model(page) -> None:
    assert page.evaluate("TeamPage.errorLine(409, 'name_taken')") == "这个账号已经有了"
    assert page.evaluate("TeamPage.errorLine(422, 'weak_password')") == "密码至少 8 位"
    assert page.evaluate("TeamPage.errorLine(422, 'bad_name')").startswith("账号只能用小写字母")
    assert page.evaluate("TeamPage.errorLine(0)") == "网络请求失败"
    assert page.evaluate("TeamPage.errorLine(500, 'surprise')") == "没成功（HTTP 500）"
    assert page.evaluate("TeamPage.rowOf({id: 'u', name: 'x', disabled: true})") == {"id": "u", "name": "x", "statusText": "已停用", "toggle": "启用"}
    assert page.evaluate("TeamPage.rowOf({id: 'u', name: 'x', disabled: false})")["toggle"] == "停用"


def test_rows_show_name_disabled_text_and_buttons_and_member_buttons_still_work(page) -> None:
    rows = page.locator("#rows .row")
    assert rows.count() == 2
    assert rows.nth(0).locator("span").first.inner_text() == "bob"
    assert rows.nth(0).locator("button").all_inner_texts() == ["停用", "重设密码", "确定"]
    assert rows.nth(1).locator(".off").inner_text() == "已停用" and rows.nth(1).locator("button").first.inner_text() == "启用"
    assert rows.nth(0).locator(".off").count() == 0
    assert page.locator("#buttons button").all_inner_texts() == ["bob", "carol", "不看了"]  # 管理员自己没有蜂巢
    assert page.locator("#frame").is_hidden()  # 没在看谁：不显示 iframe
    page.click("#buttons button:has-text('carol')")  # 被停用的成员照样能看
    page.wait_for_function("() => document.querySelector('#buttons button.on') && document.querySelector('#buttons button.on').textContent === 'carol'")
    assert {"user": "u_c"} in page.fake.posts("team/view") and page.locator("#frame").is_visible()
    page.click("#buttons button:has-text('不看了')")
    page.wait_for_function("() => document.querySelector('#frame').hidden")
    assert page.fake.posts("team/view")[-1] == {} and page.locator("#buttons button.on").count() == 0


def test_create_account_posts_name_and_password_clears_the_password_and_rereads(page) -> None:
    page.fill("#new-name", " dave ")
    page.fill("#new-password", "dave-pass-1")
    page.click("#create button")
    page.wait_for_selector("#rows .row:has-text('dave')")
    assert page.fake.posts("team/accounts") == [{"name": "dave", "password": "dave-pass-1"}]
    assert page.input_value("#new-password") == "" and page.input_value("#new-name") == ""
    assert page.locator("#new-password").get_attribute("type") == "password"


def test_create_failure_shows_one_line_and_still_clears_the_password(page) -> None:
    page.fake.fail = (409, "name_taken")
    page.fill("#new-name", "bob")
    page.fill("#new-password", "whatever-123")
    page.click("#create button")
    page.wait_for_function("() => document.querySelector('#problem').textContent !== ''")
    assert page.inner_text("#problem") == "这个账号已经有了"
    assert page.input_value("#new-password") == "" and page.input_value("#new-name") == "bob"


def test_disable_asks_with_the_name_then_posts_and_rereads_enable_does_not_ask(page) -> None:
    seen: list[str] = []
    page.once("dialog", lambda d: (seen.append(d.message), d.dismiss()))
    page.locator("#rows .row").nth(0).locator("button", has_text="停用").click()
    assert seen and "bob" in seen[0] and page.fake.posts("team/accounts/disable") == []
    page.once("dialog", lambda d: (seen.append(d.message), d.accept()))
    page.locator("#rows .row").nth(0).locator("button", has_text="停用").click()
    page.wait_for_selector("#rows .row:has-text('bob') .off")
    assert page.fake.posts("team/accounts/disable") == [{"user": "u_b"}]
    page.locator("#rows .row").nth(0).locator("button", has_text="启用").click()
    page.wait_for_function("() => document.querySelectorAll('#rows .off').length === 1")
    assert page.fake.posts("team/accounts/enable") == [{"user": "u_b"}] and len(seen) == 2


def test_reset_password_reveals_an_input_posts_and_clears_it(page) -> None:
    row = page.locator("#rows .row").nth(0)
    assert row.locator(".reset").is_hidden()
    row.locator("button", has_text="重设密码").click()
    assert row.locator(".reset").is_visible()
    row.locator(".reset input").fill("fresh-pass-1")
    row.locator(".reset button", has_text="确定").click()
    page.wait_for_function("() => document.querySelector('#rows .row input').value === ''")
    assert page.fake.posts("team/accounts/password") == [{"user": "u_b", "password": "fresh-pass-1"}]
    assert page.locator("#rows .row").nth(0).locator("input").get_attribute("type") == "password"
