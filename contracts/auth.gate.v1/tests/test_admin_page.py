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
        self.bad_type: list[str] = []  # 没带 JSON Content-Type 的 POST
        self.team_reply: tuple[int, str, str] | None = None  # GET team 的状态码、类型、正文
        self.view_fail: tuple[int, str] | None = None
        self.raw_fail: tuple[int, str] | None = None  # 非 JSON 的错误正文
        self.hold_reads = False
        self.reads: list = []

    def handle(self, route) -> None:
        req = route.request
        path = req.url.split("/api/auth/", 1)[1]
        body = json.loads(req.post_data) if req.post_data else None
        self.calls.append((req.method, path, body))
        if req.method == "POST" and req.headers.get("content-type") != "application/json":
            self.bad_type.append(path)
        if req.method == "GET" and path == "team" and self.hold_reads:  # 当下的名单先拍照，释放时再回
            self.reads.append((route, json.dumps({"ok": True, "members": self.members, "viewing": self.viewing})))
            return
        if path == self.hold:  # 同步 API 的处理函数不能阻塞：先扣下，release() 时再回
            self.held.append((route, path, body))
            return
        self.answer(route, req.method, path, body)

    def release_read(self, index: int) -> None:
        route, body = self.reads[index]
        route.fulfill(status=200, content_type="application/json", body=body)

    def release(self) -> None:
        self.hold = None
        for route, path, body in self.held:
            self.answer(route, "POST", path, body)
        self.held = []

    def answer(self, route, method: str, path: str, body) -> None:
        if method == "GET" and path == "team" and self.team_reply:
            status, kind, text = self.team_reply
            return route.fulfill(status=status, content_type=kind, body=text)
        if method == "GET" and path == "team" and not self.admin:
            return self._json(route, 403, {"ok": False, "error": "not_team_admin"})
        if method == "GET" and path == "team":
            return self._json(route, 200, {"ok": True, "members": self.members, "viewing": self.viewing})
        if path == "team/view" and self.view_fail:
            return self._json(route, self.view_fail[0], {"ok": False, "error": self.view_fail[1]})
        if path == "team/view":
            who = next((m for m in self.members if m["id"] == (body or {}).get("user")), None)
            self.viewing = {"id": who["id"], "name": who["name"]} if who else None
            return route.fulfill(status=204)
        if self.raw_fail:
            return route.fulfill(status=self.raw_fail[0], content_type="text/html", body=self.raw_fail[1])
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
        assert pg.fake.bad_type == []
        pg.close()


@pytest.fixture
def page(make_page):
    return make_page()


def card(page, name: str):
    return page.locator("#people .person", has=page.locator("h3", has_text=re.compile(f"^{name}$")))


def frame_url(page) -> str:
    page.wait_for_timeout(150)
    return page.evaluate("document.getElementById('frame').contentWindow.location.href")


def go_staff(page) -> None:
    page.click("#go-staff")
    page.wait_for_selector("#staff:not([hidden])")


def test_error_lines(page) -> None:
    assert page.evaluate("TeamPage.errorLine(409, 'name_taken')") == "这个账号已经有了"
    assert page.evaluate("TeamPage.errorLine(422, 'weak_password')") == "密码至少 8 位"
    assert page.evaluate("TeamPage.errorLine(422, 'bad_name')").startswith("账号只能用小写字母")
    assert page.evaluate("TeamPage.errorLine(0)") == "网络请求失败"
    assert page.evaluate("TeamPage.errorLine(500, 'surprise')") == "没成功（HTTP 500）"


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
    assert "/hive/" in frame_url(page)
    assert page.inner_text("#title") == "bob" and page.inner_text("#viewing-pill") == "正在看 bob"
    assert page.locator("#body").is_hidden() and page.locator("#rail").is_visible()
    page.click("#stop-view")
    page.wait_for_selector("#hive-view", state="hidden")
    assert page.fake.posts("team/view")[-1] == {} and page.url.endswith("#staff")
    assert page.locator("#viewing-pill").is_hidden() and frame_url(page) == "about:blank"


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
    assert page.locator("#hive-view").is_hidden() and frame_url(page) == "about:blank" and page.url.endswith("#staff")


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
    assert pg.fake.posts("logout") == [{}]


def test_logout_posts_and_goes_to_login(page) -> None:
    page.click("#logout")
    page.wait_for_url(re.compile(r".*/login/$"))
    assert page.fake.posts("logout") == [{}]


@pytest.mark.parametrize("hash_", ["", "#staff", "#hive"])
def test_no_horizontal_scroll_at_390px(make_page, hash_) -> None:
    pg = make_page(width=390, height=844, hash_=hash_)
    pg.fake.members.append({"id": "u_l", "name": "a-very-long-account-name-that-keeps-going-and-going", "disabled": False})
    pg.reload()
    pg.wait_for_selector("#rail:not([hidden])")
    if hash_ == "#hive":
        pg.fake.viewing = {"id": "u_l", "name": "a-very-long-account-name-that-keeps-going-and-going"}
        pg.reload()
        pg.wait_for_selector("#rail:not([hidden])")
        pg.evaluate("location.hash = '#hive'")
        pg.wait_for_selector("#hive-view:not([hidden])")
        assert pg.locator("#title").bounding_box()["width"] > 120 and pg.locator("#stop-view").is_visible()
    assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert pg.evaluate("[...document.querySelectorAll('body *')].every(e => e.getBoundingClientRect().width === 0 || e.closest('#body, #rail, #top') === null || e.getBoundingClientRect().right <= window.innerWidth + 1 || e.closest('table') !== null)")
    assert pg.locator("#rail").bounding_box()["width"] == 390


def test_back_after_stop_viewing_does_not_loop(make_page) -> None:
    pg = make_page()
    pg.locator("#table-rows tr").nth(0).locator("button").click()
    pg.wait_for_selector("#hive-view:not([hidden])")
    pg.click("#stop-view")
    pg.wait_for_selector("#hive-view", state="hidden")
    urls = [pg.url.split("/admin/index.html")[1]]  # 期望 ["#staff"]
    pg.evaluate("history.back()")  # 同文档内的回退，go_back 会一直等 load
    pg.wait_for_selector("#overview:not([hidden])")
    urls.append(pg.url.split("/admin/index.html")[1])
    assert urls == ["#staff", ""]


def test_opening_hive_directly_with_nobody_viewed_leaves_no_trap(make_page) -> None:
    pg = make_page(hash_="#hive")
    pg.wait_for_selector("#staff:not([hidden])")
    pg.go_back()
    assert not pg.url.endswith("#hive") and not pg.url.endswith("#staff")


def test_failed_view_stays_put_shows_one_line_and_never_shows_another_hive(page) -> None:
    page.fake.members.append({"id": "u_d", "name": "dave", "disabled": False})
    page.locator("#table-rows tr").nth(0).locator("button").click()
    page.wait_for_selector("#hive-view:not([hidden])")
    page.click("#go-overview")
    page.fake.view_fail = (409, "no_such_member")
    page.locator("#table-rows tr").nth(2).locator("button").click()
    page.wait_for_function("() => document.querySelector('#problem').textContent !== ''")
    assert page.inner_text("#problem") == "没有这个账号" and page.locator("#overview").is_visible()
    assert page.locator("#hive-view").is_hidden() and page.url.endswith("#overview")
    page.fake.view_fail = (500, "surprise")
    page.locator("#table-rows tr").nth(2).locator("button").click()
    page.wait_for_function("() => document.querySelector('#problem').textContent.startsWith('没成功')")
    assert page.locator("#hive-view").is_hidden()


def test_failed_stop_viewing_keeps_the_hive(page) -> None:
    page.locator("#table-rows tr").nth(0).locator("button").click()
    page.wait_for_selector("#hive-view:not([hidden])")
    page.fake.view_fail = (500, "x")
    page.click("#stop-view")
    page.wait_for_function("() => document.querySelector('#problem').textContent !== ''")
    assert page.locator("#hive-view").is_visible() and page.url.endswith("#hive") and page.locator("#stop-view").is_enabled()


@pytest.mark.parametrize(
    "reply",
    [(500, "text/html", "<h1>oops</h1>"), (429, "application/json", "{\"ok\": false}"), (200, "application/json", "{\"ok\": true}")],
)
def test_bad_team_answer_on_first_load_shows_shell_with_line_and_retry(browser, site, reply) -> None:
    pg = browser.new_page()
    fake = Fake()
    fake.team_reply = reply
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.route(re.compile(r".*/api/auth/.*"), fake.handle)
    pg.goto(site + "/admin/index.html")
    pg.wait_for_selector("#retry:not([hidden])")
    assert pg.inner_text("#problem").startswith("没成功（HTTP ") and pg.locator("#retry-go").inner_text() == "重试"
    assert pg.locator("#rail").is_visible() and errors == []
    fake.team_reply = None
    pg.click("#retry-go")
    pg.wait_for_selector("#overview:not([hidden])")
    assert pg.inner_text("#n-all") == "2" and pg.locator("#retry").is_hidden() and pg.inner_text("#problem") == ""
    pg.close()


def test_bad_team_answer_on_later_refresh_keeps_the_previous_state(page) -> None:
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    go_staff(page)
    page.fake.team_reply = (500, "text/html", "<h1>oops</h1>")
    card(page, "carol").locator("button", has_text="启用").click()
    page.wait_for_function("() => document.querySelector('#problem').textContent !== ''")
    assert page.inner_text("#problem") == "没成功（HTTP 500）" and page.locator("#people .person").count() == 2
    assert page.inner_text("#n-all") == "2" and errors == []


def test_team_401_goes_to_login(browser, site) -> None:
    pg = browser.new_page()
    fake = Fake()
    fake.team_reply = (401, "application/json", "{}")
    pg.route(re.compile(r".*/api/auth/.*"), fake.handle)
    pg.route(re.compile(r".*/login/$"), lambda r: r.fulfill(status=200, content_type="text/html", body="login"))
    pg.goto(site + "/admin/index.html")
    pg.wait_for_url(re.compile(r".*/login/$"))
    pg.close()


def test_non_json_error_body_on_post_gives_generic_line_and_reenables_the_button(page) -> None:
    go_staff(page)
    page.fake.raw_fail = (502, "<html>bad gateway</html>")
    btn = card(page, "carol").locator("button", has_text="启用")
    btn.click()
    page.wait_for_function("() => document.querySelector('#problem').textContent !== ''")
    assert page.inner_text("#problem") == "没成功（HTTP 502）" and btn.is_enabled()


def test_open_reset_row_survives_an_action_on_another_member(page) -> None:
    go_staff(page)
    card(page, "bob").locator("button", has_text="重设密码").click()
    page.get_by_label("新密码").fill("half-typed")
    card(page, "carol").locator("button", has_text="启用").click()
    page.wait_for_function("() => document.querySelectorAll('#people .tag.off').length === 0")
    assert page.get_by_label("新密码").input_value() == "half-typed"
    assert card(page, "bob").locator("button").all_inner_texts() == ["确定", "取消"]
    card(page, "bob").locator("button", has_text="取消").click()
    assert page.locator("input[type=password][id^=pw-]").count() == 0


def test_reset_row_closes_and_input_leaves_the_dom_on_success(page) -> None:
    go_staff(page)
    card(page, "bob").locator("button", has_text="重设密码").click()
    page.get_by_label("新密码").fill("fresh-pass-1")
    card(page, "bob").locator("button", has_text="确定").click()
    page.wait_for_selector("#people .person:has-text('bob') button:has-text('重设密码')")
    assert page.locator("input[id^=pw-]").count() == 0


def focused(page) -> str:
    return page.evaluate("() => document.activeElement.tagName + ':' + (document.activeElement.textContent || document.activeElement.id)")


def test_focus_after_cancel_failed_reset_and_successful_action(page) -> None:
    go_staff(page)
    card(page, "bob").locator("button", has_text="重设密码").click()
    assert page.evaluate("document.activeElement.id") == "pw-u_b"
    card(page, "bob").locator("button", has_text="取消").click()
    assert focused(page) == "BUTTON:重设密码"
    card(page, "bob").locator("button", has_text="重设密码").click()
    page.fake.fail = (422, "weak_password")
    page.get_by_label("新密码").fill("short")
    card(page, "bob").locator("button", has_text="确定").click()
    page.wait_for_function("() => document.querySelector('#problem').textContent !== ''")
    assert page.evaluate("document.activeElement.id") == "pw-u_b"
    page.fake.fail = None
    page.get_by_label("新密码").fill("long-enough-1")
    card(page, "bob").locator("button", has_text="确定").click()
    page.wait_for_function("() => document.activeElement.tagName === 'BUTTON' && document.activeElement.textContent === '重设密码'")
    card(page, "carol").locator("button", has_text="启用").click()
    page.wait_for_function("() => document.activeElement.tagName === 'BUTTON' && document.activeElement.textContent === '停用' && document.activeElement.closest('.person').querySelector('h3').textContent === 'carol'")


def test_an_older_refresh_cannot_overwrite_a_newer_one(page) -> None:
    page.fake.members.append({"id": "u_d", "name": "dave", "disabled": False})
    page.reload()
    page.wait_for_selector("#table-rows tr:nth-child(3)")
    page.fake.hold_reads = True
    page.locator("#table-rows tr").nth(0).locator("button").click()
    page.wait_for_timeout(200)
    page.locator("#table-rows tr").nth(2).locator("button").click()
    page.wait_for_timeout(200)
    assert len(page.fake.reads) == 2
    page.fake.release_read(1)  # 新的先到
    page.wait_for_selector("#hive-view:not([hidden])")
    page.fake.release_read(0)
    page.wait_for_timeout(200)
    assert page.inner_text("#viewing-pill") == "正在看 dave" and page.inner_text("#title") == "dave"
