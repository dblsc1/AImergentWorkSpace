"""管理面板（stub/admin/index.html）：真浏览器打开静态文件，auth 的接口全部在浏览器侧桩掉。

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
        self.admin = True
        self.hold: str | None = None  # 要拦住的端点：release 之前不回
        self.held: list = []

    def handle(self, route) -> None:
        req = route.request
        path = req.url.split("/api/auth/", 1)[1]
        body = json.loads(req.post_data) if req.post_data else None
        self.calls.append((req.method, path, body))
        if path == self.hold:  # 同步 API 的处理函数不能阻塞：先扣下，release() 时再回
            self.held.append((route, path, body))
            return
        self.answer(route, req.method, path, body)

    def release(self) -> None:
        self.hold = None
        for route, path, body in self.held:
            self.answer(route, "POST", path, body)
        self.held = []

    def answer(self, route, method: str, path: str, body) -> None:
        if method == "GET" and path == "team" and not self.admin:
            return self._json(route, 403, {"ok": False, "error": "not_team_admin"})
        if method == "GET" and path == "team":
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
def make_page(browser, site):
    opened = []

    def make(admin: bool = True, width: int = 1440, height: int = 900, hash_: str = ""):
        pg = browser.new_page(viewport={"width": width, "height": height})
        fake = Fake()
        fake.admin = admin
        pg.route(re.compile(r".*/api/auth/.*"), fake.handle)
        pg.route(re.compile(r".*/hive/.*"), lambda r: r.fulfill(status=200, content_type="text/html", body="hive"))
        pg.route(re.compile(r".*/login/$"), lambda r: r.fulfill(status=200, content_type="text/html", body="login"))
        pg.fake = fake  # type: ignore[attr-defined]
        pg.goto(site + "/admin/index.html" + hash_)
        pg.wait_for_selector("#rail:not([hidden]), #denied:not([hidden])")
        opened.append(pg)
        return pg

    yield make
    for pg in opened:
        pg.close()


@pytest.fixture
def page(make_page):
    return make_page()


def card(page, name: str):
    return page.locator("#people .person", has=page.locator("h3", has_text=re.compile(f"^{name}$")))


def go_staff(page) -> None:
    page.click("#go-staff")
    page.wait_for_selector("#staff:not([hidden])")


def test_error_lines_and_row_model(page) -> None:
    assert page.evaluate("TeamPage.errorLine(409, 'name_taken')") == "这个账号已经有了"
    assert page.evaluate("TeamPage.errorLine(422, 'weak_password')") == "密码至少 8 位"
    assert page.evaluate("TeamPage.errorLine(422, 'bad_name')").startswith("账号只能用小写字母")
    assert page.evaluate("TeamPage.errorLine(0)") == "网络请求失败"
    assert page.evaluate("TeamPage.errorLine(500, 'surprise')") == "没成功（HTTP 500）"
    assert page.evaluate("TeamPage.rowOf({id: 'u', name: 'x', disabled: true})") == {"id": "u", "name": "x", "statusText": "已停用", "toggle": "启用"}
    assert page.evaluate("TeamPage.rowOf({id: 'u', name: 'x', disabled: false})")["toggle"] == "停用"


def test_default_view_is_overview_with_three_numbers_and_table(page) -> None:
    assert page.title() == "管理面板"
    assert page.inner_text("#title") == "概览" and page.inner_text("#count-pill") == "员工 2"
    assert page.locator("#viewing-pill").is_hidden()
    assert [page.inner_text(i) for i in ("#n-all", "#n-on", "#n-off")] == ["2", "1", "1"]
    rows = page.locator("#table-rows tr")
    assert rows.count() == 2
    assert rows.nth(0).locator("td").all_inner_texts() == ["bob", "在用", "看蜂巢"]
    assert rows.nth(1).locator("td").all_inner_texts()[1] == "已停用"
    assert rows.nth(1).locator("button").is_disabled() and rows.nth(0).locator("button").is_enabled()


def test_rail_navigation_and_aria_current(page) -> None:
    assert page.get_attribute("#go-overview", "aria-current") == "page" and page.get_attribute("#go-staff", "aria-current") is None
    assert page.locator("nav a").all_inner_texts() == ["概览", "员工"]
    go_staff(page)
    assert page.inner_text("#title") == "员工" and page.url.endswith("#staff")
    assert page.get_attribute("#go-staff", "aria-current") == "page" and page.get_attribute("#go-overview", "aria-current") is None
    assert page.locator("#overview").is_hidden()
    page.click("#go-overview")
    page.wait_for_selector("#overview:not([hidden])")
    assert page.get_attribute("#go-overview", "aria-current") == "page"


def test_staff_cards_show_name_tags_and_actions(page) -> None:
    go_staff(page)
    assert page.locator("#people .person").count() == 2
    assert card(page, "bob").locator(".tag").inner_text() == "在用"
    assert card(page, "bob").locator("button").all_inner_texts() == ["看蜂巢", "停用", "重设密码"]
    assert card(page, "carol").locator(".tag").inner_text() == "已停用"
    assert card(page, "carol").locator("button").all_inner_texts() == ["看蜂巢", "启用", "重设密码"]
    assert card(page, "carol").locator("button").first.is_disabled()


def test_create_account_posts_name_and_password_clears_the_password_and_refreshes(page) -> None:
    go_staff(page)
    assert page.locator("#new-password").get_attribute("autocomplete") == "new-password"
    page.fill("#new-name", " dave ")
    page.fill("#new-password", "dave-pass-1")
    page.click("#create-go")
    page.wait_for_selector("#people .person:has-text('dave')")
    assert page.fake.posts("team/accounts") == [{"name": "dave", "password": "dave-pass-1"}]
    assert page.input_value("#new-password") == "" and page.input_value("#new-name") == ""
    assert page.inner_text("#count-pill") == "员工 3" and page.inner_text("#n-all") == "3" and page.inner_text("#n-on") == "2"


@pytest.mark.parametrize(
    "status,code,line",
    [
        (409, "name_taken", "这个账号已经有了"),
        (422, "weak_password", "密码至少 8 位"),
        (422, "bad_name", "账号只能用小写字母、数字、_ . -，字母或数字开头，最多 32 位"),
        (409, "too_many_accounts", "账号太多了（最多 200 个）"),
        (403, "not_team_admin", "这个账号不是团队管理员"),
        (500, "accounts_unavailable", "账号文件读不出"),
        (500, "surprise", "没成功（HTTP 500）"),
    ],
)
def test_create_failure_shows_one_line_and_still_clears_the_password(page, status, code, line) -> None:
    go_staff(page)
    page.fake.fail = (status, code)
    page.fill("#new-name", "bob")
    page.fill("#new-password", "whatever-123")
    page.click("#create-go")
    page.wait_for_function("() => document.querySelector('#problem').textContent !== ''")
    assert page.inner_text("#problem") == line and page.get_attribute("#problem", "role") == "status"
    assert page.input_value("#new-password") == "" and page.input_value("#new-name") == "bob"


def test_disable_asks_with_the_name_then_posts_and_refreshes_enable_does_not_ask(page) -> None:
    go_staff(page)
    seen: list[str] = []
    page.once("dialog", lambda d: (seen.append(d.message), d.dismiss()))
    card(page, "bob").locator("button", has_text="停用").click()
    assert seen and "bob" in seen[0] and page.fake.posts("team/accounts/disable") == []
    page.once("dialog", lambda d: (seen.append(d.message), d.accept()))
    card(page, "bob").locator("button", has_text="停用").click()
    page.wait_for_selector("#people .person:has-text('bob') .tag.off")
    assert page.fake.posts("team/accounts/disable") == [{"user": "u_b"}]
    assert page.inner_text("#n-off") == "2" and page.inner_text("#n-on") == "0"
    card(page, "bob").locator("button", has_text="启用").click()
    page.wait_for_function("() => document.querySelectorAll('#people .tag.off').length === 1")
    assert page.fake.posts("team/accounts/enable") == [{"user": "u_b"}] and len(seen) == 2
    assert page.inner_text("#n-on") == "1"


def test_reset_password_turns_the_action_row_into_an_input_and_cancel_restores_it(page) -> None:
    go_staff(page)
    bob = card(page, "bob")
    bob.locator("button", has_text="重设密码").click()
    assert bob.locator("button").all_inner_texts() == ["确定", "取消"]
    assert page.get_by_label("新密码").get_attribute("type") == "password"
    page.get_by_label("新密码").fill("typed-1234")
    bob.locator("button", has_text="取消").click()
    assert bob.locator("button").all_inner_texts() == ["看蜂巢", "停用", "重设密码"]
    assert page.fake.posts("team/accounts/password") == []
    bob.locator("button", has_text="重设密码").click()
    page.get_by_label("新密码").fill("fresh-pass-1")
    bob.locator("button", has_text="确定").click()
    page.wait_for_selector("#people .person:has-text('bob') button:has-text('重设密码')")
    assert page.fake.posts("team/accounts/password") == [{"user": "u_b", "password": "fresh-pass-1"}]


def test_reset_failure_shows_the_error_line(page) -> None:
    go_staff(page)
    page.fake.fail = (422, "weak_password")
    card(page, "bob").locator("button", has_text="重设密码").click()
    page.get_by_label("新密码").fill("short")
    card(page, "bob").locator("button", has_text="确定").click()
    page.wait_for_function("() => document.querySelector('#problem').textContent !== ''")
    assert page.inner_text("#problem") == "密码至少 8 位" and card(page, "bob").locator("button", has_text="确定").is_enabled()


def test_look_at_hive_posts_the_view_shows_the_iframe_and_the_pill_and_stop_returns(page) -> None:
    page.locator("#table-rows tr").nth(0).locator("button").click()
    page.wait_for_selector("#hive-view:not([hidden])")
    assert page.fake.posts("team/view") == [{"user": "u_b"}] and page.url.endswith("#hive")
    assert "/hive/" in page.get_attribute("#frame", "src")
    assert page.inner_text("#title") == "bob" and page.inner_text("#viewing-pill") == "正在看 bob"
    assert page.locator("#body").is_hidden() and page.locator("#rail").is_visible()
    page.click("#stop-view")
    page.wait_for_selector("#hive-view", state="hidden")
    assert page.fake.posts("team/view")[-1] == {} and page.url.endswith("#staff")
    assert page.locator("#viewing-pill").is_hidden() and page.get_attribute("#frame", "src") == "about:blank"


def test_look_at_hive_works_from_the_staff_card_too(page) -> None:
    go_staff(page)
    card(page, "bob").locator("button", has_text="看蜂巢").click()
    page.wait_for_selector("#hive-view:not([hidden])")
    assert page.inner_text("#viewing-pill") == "正在看 bob"


def test_disabling_the_viewed_member_stops_viewing_and_returns_to_staff(page) -> None:
    go_staff(page)
    card(page, "bob").locator("button", has_text="看蜂巢").click()
    page.wait_for_selector("#hive-view:not([hidden])")
    page.click("#go-staff")
    page.wait_for_selector("#staff:not([hidden])")
    page.once("dialog", lambda d: d.accept())
    card(page, "bob").locator("button", has_text="停用").click()
    page.wait_for_function("() => document.querySelector('#viewing-pill').hidden")
    assert page.fake.posts("team/accounts/disable") == [{"user": "u_b"}] and page.fake.posts("team/view")[-1] == {}
    assert page.locator("#hive-view").is_hidden() and page.get_attribute("#frame", "src") == "about:blank" and page.url.endswith("#staff")


def test_hive_with_nobody_viewed_goes_to_staff(make_page) -> None:
    pg = make_page(hash_="#hive")
    pg.wait_for_selector("#staff:not([hidden])")
    assert pg.url.endswith("#staff") and pg.inner_text("#title") == "员工"


def test_a_button_cannot_fire_twice_while_its_request_is_in_flight(page) -> None:
    go_staff(page)
    page.fake.hold = "team/accounts/enable"
    btn = card(page, "carol").locator("button", has_text="启用")
    btn.click()
    page.wait_for_function("() => [...document.querySelectorAll('#people button')].some(b => b.textContent === '启用' && b.disabled)")
    btn.click(force=True)
    page.wait_for_timeout(150)
    assert len(page.fake.posts("team/accounts/enable")) == 1
    page.fake.release()
    page.wait_for_function("() => document.querySelectorAll('#people .tag.off').length === 0")
    assert len(page.fake.posts("team/accounts/enable")) == 1


def test_create_cannot_be_submitted_twice_while_in_flight(page) -> None:
    go_staff(page)
    page.fake.hold = "team/accounts"
    page.fill("#new-name", "erin")
    page.fill("#new-password", "erin-pass-1")
    page.click("#create-go")
    page.wait_for_selector("#create-go:disabled")
    page.fill("#new-name", "erin")
    page.fill("#new-password", "erin-pass-1")
    page.press("#new-password", "Enter")
    page.wait_for_timeout(150)
    assert len(page.fake.posts("team/accounts")) == 1
    page.fake.release()
    page.wait_for_selector("#people .person:has-text('erin')")
    assert page.locator("#create-go").is_enabled()


def test_names_from_the_server_are_text_never_markup(make_page) -> None:
    evil = "<img src=x onerror=alert(1)>"
    pg = make_page()
    pg.fake.members.append({"id": "u_x", "name": evil, "disabled": False})
    fired = []
    pg.on("dialog", lambda d: (fired.append(d.message), d.dismiss()))
    pg.reload()
    pg.wait_for_selector("#rail:not([hidden])")
    go_staff(pg)
    assert pg.locator("#people h3", has_text=evil).count() == 1 and pg.locator("#people img, #table-rows img").count() == 0
    pg.locator("#people .person", has_text=evil).locator("button", has_text="看蜂巢").click()
    pg.wait_for_selector("#hive-view:not([hidden])")
    assert pg.inner_text("#title") == evil and pg.inner_text("#viewing-pill") == "正在看 " + evil
    pg.wait_for_timeout(200)
    assert fired == [] and pg.locator("#top img").count() == 0


def test_not_a_team_admin_shows_one_card_with_logout(make_page) -> None:
    pg = make_page(admin=False)
    assert pg.locator("#denied").is_visible() and pg.inner_text("#denied p") == "这个账号不是团队管理员"
    assert pg.locator("#rail").is_hidden() and pg.locator("#main").is_hidden()
    pg.click("#denied-logout")
    pg.wait_for_url(re.compile(r".*/login/$"))
    assert pg.fake.posts("logout") == [None]


def test_logout_posts_and_goes_to_login(page) -> None:
    page.click("#logout")
    page.wait_for_url(re.compile(r".*/login/$"))
    assert page.fake.posts("logout") == [None]


@pytest.mark.parametrize("hash_", ["", "#staff"])
def test_no_horizontal_scroll_at_390px(make_page, hash_) -> None:
    pg = make_page(width=390, height=844, hash_=hash_)
    pg.fake.members.append({"id": "u_l", "name": "a-very-long-account-name-that-keeps-going-and-going", "disabled": False})
    pg.reload()
    pg.wait_for_selector("#rail:not([hidden])")
    assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert pg.evaluate("[...document.querySelectorAll('body *')].every(e => e.getBoundingClientRect().width === 0 || e.closest('#body, #rail, #top') === null || e.getBoundingClientRect().right <= window.innerWidth + 1 || e.closest('table') !== null)")
    assert pg.locator("#rail").bounding_box()["width"] == 390
