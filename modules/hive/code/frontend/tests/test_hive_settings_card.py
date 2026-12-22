"""人的页面里的「设置」卡（hive.stage.v1「三十八」）：Agent 令牌、活动检测的权限。

认证服务与 nexus-core 的几个端点在浏览器侧桩掉；点击用真鼠标。
"""

from __future__ import annotations

import json
import re
from typing import Any

from test_hive_human_page import _day, _open
from test_hive_stage import base, browser, open_stage  # noqa: F401

EXISTING = [{"id": "aaaaaaaaaaaaaaaa", "scope": "read", "name": "旧笔记本", "createdAt": "2026-12-01T08:00:00Z", "expiresAt": "2027-03-01T08:00:00Z"}]
ACCOUNT = {"version": 3, "tiers": True, "highConfidenceThresholdPercent": 90,
           "agentDirect": {"enabled": True, "windowsClassify": False, "honeycombRecords": False}}


DETECTOR_DOC = {"schemaVersion": 1, "autoTrack": False, "inputActivity": False, "presence": False,
                "idle": {"afkThresholdMinutes": 5, "audibleAsPresent": False, "focusAppsEnabled": False, "focusApps": None, "focusMaxMinutes": 60, "idleSuggestions": False},
                "segmentByTitle": True, "segmentByTitleApps": None,
                "privacy": {"paths": "half", "pathWhitelist": ["garden/\\S+"], "titles": "keep", "appOnly": True, "appOnlyApps": None, "browser": "domain",
                            "queryStrings": True, "emails": False, "phones": True, "addresses": True, "ips": True, "usernames": True, "longNumbers": True}}


class Backend:
    """令牌与权限用到的全部端点。calls 里每条 = (方法, 路径, 体, If-Match)。"""

    def __init__(self, page: Any, *, tokens_status: int = 200, account: dict | None = None, rules_direct: bool | None = False, put_status: int = 200,
                 devices: list[str] | None = None, viewing: dict | None = None, device_put: tuple[int, str] | None = None, revoke_status: int = 204,
                 me_user: dict | None = None, password_status: int = 204) -> None:
        self.viewing, self.device_put, self.revoke_status = viewing, device_put, revoke_status
        self.me_user, self.password_status = me_user or {"id": "u1", "name": "管理员"}, password_status
        self.tokens = [dict(t) for t in EXISTING]
        self.account = json.loads(json.dumps(ACCOUNT if account is None else account))
        self.rules_direct = rules_direct
        self.tokens_status, self.put_status = tokens_status, put_status
        self.calls: list[tuple[str, str, Any, str | None]] = []
        # 用正则不用 "tokens**"：playwright 1.49（CI）里词尾的 ** 不跨 "/"，tokens/revoke 落不进桩，打到静态服务器上是 501
        page.route(re.compile(r".*/api/auth/me$"), lambda r: (self._log(r), self._reply(r, 200, {"ok": True, "user": self.me_user, **({"viewing": self.viewing} if self.viewing else {})}))[1])
        page.route(re.compile(r".*/api/auth/tokens(/revoke)?(\?.*)?$"), self.auth)
        page.route(re.compile(r".*/api/auth/password$"), self.password)
        self.devices = ["laptop", "desktop"] if devices is None else devices
        self.device_docs: dict[str, Any] = {"laptop": {**DETECTOR_DOC}, "desktop": None}
        page.route("**/api/core/detector/devices", lambda r: (self._log(r), self._reply(r, 200, {"devices": [{"deviceId": d} for d in self.devices]}))[1])
        page.route(re.compile(r".*/api/core/detector/settings\?deviceId=.*"), self.device_settings)
        page.route("**/api/core/activity/settings", self.settings)
        page.route("**/api/core/detector/rules", self.rules)
        page.route("**/api/core/detector/rules/ai-direct", self.ai_direct)

    @staticmethod
    def _reply(route: Any, status: int, body: Any) -> None:
        if status == 204:   # 同真的服务端：没有 body、没有 Content-Type
            route.fulfill(status=204)
            return
        route.fulfill(status=status, content_type="application/json", body=json.dumps(body, ensure_ascii=False))

    def _log(self, route: Any) -> tuple[Any, str]:
        r = route.request
        body = json.loads(r.post_data) if r.post_data else None
        self.calls.append((r.method, r.url.split("/api/", 1)[1], body, r.headers.get("if-match")))
        return body, r.method

    def auth(self, route: Any) -> None:
        body, method = self._log(route)
        path = route.request.url.split("/api/auth/", 1)[1]
        if path == "tokens" and method == "GET":
            self._reply(route, self.tokens_status, {"tokens": self.tokens} if self.tokens_status == 200 else {"ok": False})
        elif path == "tokens" and method == "POST":
            meta = {"id": "bbbbbbbbbbbbbbbb", "scope": body["scope"], "name": body["name"], "createdAt": "2026-12-22T08:00:00Z", "expiresAt": "2027-03-22T08:00:00Z"}
            self.tokens.append(meta)
            self._reply(route, 201, {**meta, "token": "hc_secret_once"})
        elif path == "tokens/revoke":
            self.tokens = [t for t in self.tokens if t["id"] != body["tokenId"]]
            self._reply(route, self.revoke_status, None if self.revoke_status == 204 else {"ok": False})
        else:
            self._reply(route, 404, {})

    def password(self, route: Any) -> None:
        self._log(route)
        self._reply(route, self.password_status, None if self.password_status == 204 else {"ok": False, "error": "wrong_password"})

    def settings(self, route: Any) -> None:
        body, method = self._log(route)
        if method == "PUT" and self.put_status == 200:
            self.account = {**body, "version": self.account["version"] + 1}
        if method == "PUT" and self.put_status != 200:
            self._reply(route, self.put_status, {"detail": "高置信度之外的原因"})
        else:
            self._reply(route, 200, self.account)

    def device_settings(self, route: Any) -> None:
        body, method = self._log(route)
        dev = route.request.url.split("deviceId=")[1]
        if method == "PUT" and self.device_put:
            route.fulfill(status=self.device_put[0], content_type="text/html", body=self.device_put[1])
            return
        if method == "PUT":
            self.device_docs[dev] = body
        elif method == "DELETE":
            self.device_docs[dev] = None
        self._reply(route, 200, {"deviceId": dev, "settings": self.device_docs.get(dev), "updatedAt": "2026-12-22T08:00:00Z"})

    def rules(self, route: Any) -> None:
        self._log(route)
        self._reply(route, 200, {"version": 1, "rules": [], **({} if self.rules_direct is None else {"aiDirectRules": self.rules_direct})})

    def ai_direct(self, route: Any) -> None:
        body, _ = self._log(route)
        self.rules_direct = body["enabled"]
        self._reply(route, 200, {"version": 1, "rules": [], "aiDirectRules": self.rules_direct})

    def posts(self, path: str) -> list[tuple[str, str, Any, str | None]]:
        return [c for c in self.calls if c[0] != "GET" and c[1] == path]


def _open_settings(st: Any, **kw: Any) -> Backend:
    backend = Backend(st.page, **kw)
    _open(st)
    st.page.wait_for_selector('.hs-section[data-card="settings"]')
    return backend


def test_settings_section_holds_four_separate_cards_after_the_three(browser, base) -> None:  # noqa: F811  三十八·1
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_settings(st)
        st.page.wait_for_selector('[data-card="tokens"]:not([hidden])')
        st.page.wait_for_selector('[data-card="permissions"]:not([hidden])')
        st.page.wait_for_selector('[data-card="detector"]:not([hidden])')
        assert st.page.locator(".hs-title").inner_text() == "设置"
        assert st.page.locator(".hp-card h3").all_inner_texts() == ["用时", "逐任务用时", "窗口记录", "Agent 令牌", "AI 权限", "活动检测", "分类", "密码"]
        assert st.page.locator(".hs-card p").count() == 0 or all(not p.is_visible() for p in st.page.locator(".hs-card p").all())   # 没有说明段落：只有（藏着的）结果提示
        assert st.page.locator(".hs-scopes .hs-opt").all_inner_texts() == ["只上报", "只读", "读写"]
        assert st.page.locator(".hs-scopes input:checked").evaluate("e => e.value") == "write"   # 三十八·9：缺省读写
        assert st.page.locator(".hs-item").count() == 1 and st.page.locator(".hs-item-name").inner_text() == "旧笔记本"
        assert st.page.locator(".hs-section").evaluate("e => e.parentElement.lastElementChild === e")      # 在三张卡后面
        assert st.posts == []


def test_generating_a_token_posts_scope_and_note_and_shows_the_secret_once(browser, base) -> None:  # noqa: F811  三十八·2
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = _open_settings(st)
        st.page.wait_for_selector(".hs-form")
        st.page.locator('.hs-scopes label:has-text("只上报")').click()
        st.page.fill(".hs-note", "沙箱里的编码代理")
        st.page.click(".hs-primary")
        st.page.wait_for_selector(".hs-fresh:not([hidden])")
        assert backend.posts("auth/tokens") == [("POST", "auth/tokens", {"scope": "report", "name": "沙箱里的编码代理"}, None)]
        assert st.page.locator(".hs-secret").inner_text() == "hc_secret_once"
        assert st.page.locator(".hs-secret-copy").inner_text() == "复制"
        assert st.page.locator(".hs-snip").count() == 2                                # 只上报：钩子配置 + 环境变量
        assert "hc_secret_once" in st.page.locator(".hs-snips").inner_text()
        assert st.page.locator(".hs-note").input_value() == ""
        st.page.wait_for_function("() => document.querySelectorAll('.hs-item').length === 2")
        assert "hc_secret_once" not in st.page.locator(".hs-list").inner_text()          # 列表里没有令牌本身
        storage = st.page.evaluate("() => JSON.stringify([localStorage, sessionStorage, document.cookie, location.href])")
        assert "hc_secret_once" not in storage
        st.page.click(".hs-fresh .hs-btn:has-text('我已保存好')")                          # 点掉就忘
        assert st.page.locator(".hs-fresh").is_hidden() and st.page.locator(".hs-secret").inner_text() == ""
        st.page.click(".hs-primary")                                                    # 再发一个：选的权限留着，备注空
        st.page.wait_for_selector(".hs-fresh:not([hidden])")
        assert backend.posts("auth/tokens")[-1][2] == {"scope": "report", "name": ""}          # 选的权限留着，备注清空了
        assert st.posts == []


def test_a_token_is_revoked_only_after_confirming(browser, base) -> None:  # noqa: F811  三十八·2
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = _open_settings(st)
        st.page.wait_for_selector(".hs-item")
        # 按钮用 dispatch_event 点，不按坐标点：上面三张卡的数据陆续到、版面在动，CI 上按坐标的那一下会点空，
        # 确认框没弹出来，留下的「取消」处理器就把下一次的确认框也取消掉了（表现为列表等不到变空）。
        asked: list[str] = []
        st.page.once("dialog", lambda d: (asked.append(d.message), d.dismiss()))
        st.page.locator(".hs-item .hs-danger").dispatch_event("click")
        assert len(asked) == 1 and "吊销" in asked[0]
        assert backend.posts("auth/tokens/revoke") == [] and st.page.locator(".hs-item").count() == 1
        st.page.once("dialog", lambda d: (asked.append(d.message), d.accept()))
        st.page.locator(".hs-item .hs-danger").dispatch_event("click")
        assert len(asked) == 2
        st.page.wait_for_selector('[data-card="tokens"] .hs-msg:not([hidden])')
        assert st.page.locator('[data-card="tokens"] .hs-msg').first.inner_text() == "已吊销。", backend.posts("auth/tokens/revoke")   # 不是这句就把页面说的原因带出来
        st.page.wait_for_function("() => document.querySelectorAll('.hs-item').length === 0")
        assert backend.posts("auth/tokens/revoke") == [("POST", "auth/tokens/revoke", {"tokenId": "aaaaaaaaaaaaaaaa"}, None)]


def test_token_block_is_absent_without_an_auth_service_that_lists_tokens(browser, base) -> None:  # noqa: F811  三十八·2
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_settings(st, tokens_status=404)
        st.page.wait_for_selector('[data-card="permissions"]:not([hidden])')
        assert st.page.locator('[data-card="tokens"]').is_hidden()
        assert st.page.locator('[data-card="tokens"] .hs-form').is_hidden()


def test_503_says_why_and_offers_no_form(browser, base) -> None:  # noqa: F811  三十八·2
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_settings(st, tokens_status=503)
        st.page.wait_for_selector('[data-card="tokens"]:not([hidden])')
        assert st.page.locator(".hs-form").is_hidden() and "AUTH_SECRET" in st.page.locator('[data-card="tokens"] .hs-msg').inner_text()


def test_permission_switches_read_and_write_the_right_endpoints(browser, base) -> None:  # noqa: F811  三十八·3
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = _open_settings(st)
        st.page.wait_for_selector('[data-card="permissions"]:not([hidden])')
        labels = st.page.locator('[data-card="permissions"] .hs-opt').all_inner_texts()
        assert labels == ["允许 agent 直接施加", "可以直接施加窗口分类", "可以直接增删改我的项目记录", "允许 AI 直接改分类规则"]
        state = lambda: st.page.locator('[data-card="permissions"] input').evaluate_all("els => els.map(e => e.checked)")  # noqa: E731
        assert state() == [True, False, False, False]
        st.page.locator('label:has-text("可以直接施加窗口分类") input').check()
        st.page.wait_for_function("() => document.querySelector('[data-key=\"agentDirect.windowsClassify\"]').checked && !document.querySelector('[data-key=\"agentDirect.windowsClassify\"]').disabled")
        put = backend.posts("core/activity/settings")
        assert put == [("PUT", "core/activity/settings", {"tiers": True, "highConfidenceThresholdPercent": 90,
                                                         "agentDirect": {"enabled": True, "windowsClassify": True, "honeycombRecords": False}}, '"3"')]
        st.page.locator('label:has-text("允许 AI 直接改分类规则") input').check()
        st.page.wait_for_function("() => document.querySelector('[data-key=\"aiDirectRules\"]').checked")
        assert backend.posts("core/detector/rules/ai-direct") == [("PUT", "core/detector/rules/ai-direct", {"enabled": True}, None)]
        st.page.locator('label:has-text("允许 agent 直接施加") input').uncheck()          # 总开关关了：两个分开关不可改
        st.page.wait_for_function("() => document.querySelector('[data-key=\"agentDirect.honeycombRecords\"]').disabled")
        assert backend.posts("core/activity/settings")[-1][3] == '"4"'                 # 带的是上一次写回的新版本
        assert backend.posts("core/activity/settings")[-1][2]["agentDirect"]["enabled"] is False


def test_a_refused_permission_snaps_back_and_shows_the_servers_reason(browser, base) -> None:  # noqa: F811  三十八·3
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_settings(st, put_status=409)
        st.page.wait_for_selector('[data-card="permissions"]:not([hidden])')
        st.page.locator('label:has-text("可以直接增删改我的项目记录") input').click()
        st.page.wait_for_selector('[data-card="permissions"] .hs-msg:not([hidden])')
        assert st.page.locator('[data-card="permissions"] .hs-msg').inner_text() == "没打开：高置信度之外的原因"
        assert st.page.locator('[data-key="agentDirect.honeycombRecords"]').is_checked() is False


def test_old_backend_without_settings_or_rules_shows_no_permission_switch(browser, base) -> None:  # noqa: F811  三十八·3
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = Backend(st.page, rules_direct=None)
        st.page.unroute("**/api/core/activity/settings")
        st.page.route("**/api/core/activity/settings", lambda r: r.fulfill(status=404, body=""))
        _open(st)
        st.page.wait_for_selector('.hs-section[data-card="settings"]')
        st.page.wait_for_selector('[data-card="tokens"]:not([hidden])')
        assert st.page.locator('[data-card="permissions"]').is_hidden() and backend.rules_direct is None


def test_tier_switch_reads_and_writes_activity_settings_and_asks_before_opening(browser, base) -> None:  # noqa: F811  三十八·分类
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = _open_settings(st, account={**ACCOUNT, "tiers": False})
        st.page.wait_for_selector('[data-card="tiers"]:not([hidden])')
        assert st.page.locator('[data-card="tiers"] .hs-opt').all_inner_texts() == ["三级分类"] and not st.page.locator('[data-card="tiers"] input').is_checked()
        st.page.once("dialog", lambda d: d.dismiss())
        st.page.locator('[data-card="tiers"] input').click()
        assert not st.page.locator('[data-card="tiers"] input').is_checked() and backend.posts("core/activity/settings") == []
        st.page.once("dialog", lambda d: d.accept())
        st.page.locator('[data-card="tiers"] input').click()
        st.page.wait_for_function("() => document.querySelector('[data-card=\"tiers\"] input').checked && !document.querySelector('[data-card=\"tiers\"] input').disabled")
        put = backend.posts("core/activity/settings")
        assert put == [("PUT", "core/activity/settings", {"tiers": True, "highConfidenceThresholdPercent": 90,
                                                         "agentDirect": {"enabled": True, "windowsClassify": False, "honeycombRecords": False}}, '"3"')]
        st.page.locator('[data-card="tiers"] input').click()                           # 关：不再问
        st.page.wait_for_function("() => !document.querySelector('[data-card=\"tiers\"] input').checked")
        assert backend.posts("core/activity/settings")[-1][2]["tiers"] is False and backend.posts("core/activity/settings")[-1][3] == '"4"'


def test_detector_card_picks_a_device_and_reads_and_writes_that_devices_settings(browser, base) -> None:  # noqa: F811  三十八·活动检测
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = _open_settings(st)
        st.page.wait_for_selector('[data-card="detector"] form:not([hidden])')
        card = st.page.locator('[data-card="detector"]')
        assert card.locator("select option").all_inner_texts()[0].startswith("laptop") and card.locator("select").input_value() == "laptop"
        assert ("GET", "core/detector/settings?deviceId=laptop", None, None) in backend.calls
        assert card.locator('input[name="hs-privacy.paths"]:checked').evaluate("e => e.value") == "half"      # 读出来的值
        assert card.locator("textarea").first.input_value() == "garden/\\S+"
        assert not card.locator("label:has-text('邮箱') input").is_checked() and card.locator("label:has-text('电话') input").is_checked()
        assert card.locator("label:has-text('记录键盘和鼠标活动时间')").is_visible() and card.locator("label:has-text('允许 AI 管理进行中的任务')").is_hidden()   # 三级分类开着
        card.locator("legend:has-text('强制清洗') ~ label input").first.is_disabled()
        assert card.locator("legend:has-text('强制清洗') ~ label").all_inner_texts() == ["密码", "密钥 / 令牌", "私钥", "银行卡号", "身份证号"]
        assert card.locator("button:has-text('保存')").is_disabled()
        card.locator("label:has-text('电话') input").uncheck()
        card.locator('input[name="hs-privacy.titles"][value="drop"]').check()
        st.page.once("dialog", lambda d: d.accept())                                        # 打开键盘和鼠标前先问
        card.locator("label:has-text('记录键盘和鼠标活动时间') input").check()
        assert card.locator("text=有没保存的改动").is_visible()
        card.locator("button:has-text('保存')").click()
        st.page.wait_for_function("() => document.querySelector('[data-card=\"detector\"] .hs-msg:not([hidden])') && document.querySelector('[data-card=\"detector\"] .hs-msg:not([hidden])').textContent.startsWith('已保存')")
        puts = backend.posts("core/detector/settings?deviceId=laptop")
        assert len(puts) == 1 and puts[0][1] == "core/detector/settings?deviceId=laptop"
        doc = puts[0][2]
        assert doc["privacy"]["phones"] is False and doc["privacy"]["titles"] == "drop" and doc["privacy"]["paths"] == "half" and doc["privacy"]["emails"] is False
        assert doc["idle"] == DETECTOR_DOC["idle"] and doc["segmentByTitle"] is True       # 不在页面上的键原样带回（含离开判定 5 分钟）
        assert doc["inputActivity"] is True and doc["autoTrack"] is False
        card.locator("select").select_option("desktop")                                     # 换设备：读另一台，没设过用缺省
        st.page.wait_for_function("() => document.querySelector('[data-card=\"detector\"] input[name=\"hs-privacy.paths\"]:checked').value === 'full'")
        assert ("GET", "core/detector/settings?deviceId=desktop", None, None) in backend.calls
        assert card.locator('input[name="hs-privacy.paths"]:checked').evaluate("e => e.value") == "full"
        assert card.locator("button:has-text('恢复默认')").is_disabled()


def test_detector_card_without_a_device_shows_the_one_line_and_no_form(browser, base) -> None:  # noqa: F811  三十八·活动检测
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_settings(st, devices=[])
        st.page.wait_for_selector('[data-card="detector"]:not([hidden])')
        assert st.page.locator('[data-card="detector"] .hs-msg').first.inner_text() == "还没有设备。在电脑上装好 ai-detector、打开同步之后，它会出现在这里。"
        assert st.page.locator('[data-card="detector"] form').is_hidden() and st.page.locator('[data-card="detector"] select').is_hidden()


def test_detector_card_shows_auto_track_instead_when_tiers_are_off(browser, base) -> None:  # noqa: F811  三十八·活动检测
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = _open_settings(st, account={**ACCOUNT, "tiers": False})
        st.page.wait_for_selector('[data-card="detector"] form:not([hidden])')
        card = st.page.locator('[data-card="detector"]')
        assert card.locator("label:has-text('允许 AI 管理进行中的任务')").is_visible() and card.locator("label:has-text('记录键盘和鼠标活动时间')").is_hidden()
        card.locator("label:has-text('允许 AI 管理进行中的任务') input").check()
        card.locator("button:has-text('保存')").click()
        st.page.wait_for_function("() => document.querySelector('[data-card=\"detector\"] .hs-msg:not([hidden])')")
        doc = backend.posts("core/detector/settings?deviceId=laptop")[0][2]
        assert doc["autoTrack"] is True and doc["presence"] is False      # 文档里已有布尔 presence：不改它


def test_dropped_settings_and_old_page_leftovers_are_absent(browser, base) -> None:  # noqa: F811  三十八·4
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_settings(st)
        st.page.wait_for_selector('[data-card="detector"] form:not([hidden])')
        text = st.page.locator(".hs-section").inner_text()
        for gone in ("置信", "阈值", "可靠", "离开", "无操作", "终端按标签页", "分段", "重启 ActivityWatch", "检测程序状态", "最近事故", "启动日志", "分类规则编辑", "自动记下", "第一级", "第二级"):
            assert gone not in text, gone
        assert st.page.locator(".hs-section input[type=number]").count() == 0


def _save_and_wait(st: Any, card: Any) -> None:
    card.locator("button:has-text('保存')").click()
    st.page.wait_for_function("() => { const m = document.querySelector('[data-card=\"detector\"] .hs-msg:not([hidden])'); return !!m && m.textContent.length > 0; }")


def test_only_the_tokens_card_is_absent_while_an_admin_views_a_member(browser, base) -> None:  # noqa: F811  三十八·团队
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = Backend(st.page, viewing={"id": "u2", "name": "小王"})
        _open(st)
        st.page.wait_for_selector('[data-card="detector"]:not([hidden])')
        st.page.wait_for_selector('[data-card="permissions"]:not([hidden])')
        st.page.wait_for_selector('[data-card="tiers"]:not([hidden])')
        assert st.page.locator('[data-card="tokens"]').is_hidden()
        assert not [c for c in backend.calls if c[1].startswith("auth/tokens")]          # 没有请求令牌接口
        # 三十八·7：其余三张卡照常能改（auth.gate v1.7 放行这几处写入，改的是成员的设置）
        st.page.locator('label:has-text("可以直接施加窗口分类") input').check()
        st.page.wait_for_function("() => document.querySelector('[data-key=\"agentDirect.windowsClassify\"]').checked && !document.querySelector('[data-key=\"agentDirect.windowsClassify\"]').disabled")
        assert [c[:2] for c in backend.posts("core/activity/settings")] == [("PUT", "core/activity/settings")]


def test_section_shows_when_me_fails(browser, base) -> None:  # noqa: F811  三十八·团队
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_settings(st)
        st.page.unroute(re.compile(r".*/api/auth/me$"))
        st.page.route(re.compile(r".*/api/auth/me$"), lambda r: r.fulfill(status=500, body="x"))
        st.page.keyboard.press("Escape")
        _open(st)
        st.page.wait_for_selector('[data-card="tokens"]:not([hidden])')


def test_a_403_with_a_non_json_body_shows_a_message_and_the_buttons_come_back(browser, base) -> None:  # noqa: F811  三十八·活动检测
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = _open_settings(st, device_put=(403, "<html>Forbidden</html>"))
        st.page.wait_for_selector('[data-card="detector"] form:not([hidden])')
        card = st.page.locator('[data-card="detector"]')
        card.locator("label:has-text('电话') input").uncheck()
        _save_and_wait(st, card)
        assert "403" in card.locator(".hs-msg:not([hidden])").first.inner_text()
        assert card.locator("button:has-text('保存')").is_enabled() and card.locator("select").is_enabled()


def test_save_for_a_device_without_stored_settings_writes_the_two_defaults_and_backend_defaults(browser, base) -> None:  # noqa: F811  三十八·活动检测
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = _open_settings(st)
        st.page.wait_for_selector('[data-card="detector"] form:not([hidden])')
        card = st.page.locator('[data-card="detector"]')
        card.locator("select").select_option("desktop")
        st.page.wait_for_function("() => document.querySelector('[data-card=\"detector\"] button.hs-primary') && !document.querySelector('[data-card=\"detector\"] button.hs-primary').disabled")
        assert not card.locator(".hs-msg:not([hidden])").count()                    # 没有「用本机配置文件」之类的说明句
        _save_and_wait(st, card)
        doc = backend.posts("core/detector/settings?deviceId=desktop")[0][2]
        assert doc["idle"] == {"afkThresholdMinutes": 3, "audibleAsPresent": False, "focusAppsEnabled": False, "focusApps": None, "focusMaxMinutes": 60, "idleSuggestions": False}
        assert doc["segmentByTitle"] is True and doc["segmentByTitleApps"] is None


def test_save_for_a_device_with_stored_settings_carries_hidden_fields_back_unchanged(browser, base) -> None:  # noqa: F811  三十八·活动检测
    stored = {**DETECTOR_DOC, "segmentByTitle": False, "segmentByTitleApps": ["kitty"], "extra": {"x": 1},
              "idle": {**DETECTOR_DOC["idle"], "afkThresholdMinutes": 10, "focusApps": ["Zoom"], "idleSuggestions": True}}
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = Backend(st.page)
        backend.device_docs["laptop"] = stored
        _open(st)
        st.page.wait_for_selector('[data-card="detector"] form:not([hidden])')
        card = st.page.locator('[data-card="detector"]')
        card.locator("label:has-text('电话') input").uncheck()
        _save_and_wait(st, card)
        doc = backend.posts("core/detector/settings?deviceId=laptop")[0][2]
        assert doc["idle"] == stored["idle"] and doc["segmentByTitle"] is False
        assert doc["segmentByTitleApps"] == ["kitty"] and doc["extra"] == {"x": 1}


def test_a_412_on_an_ai_permission_switch_rereads_the_account(browser, base) -> None:  # noqa: F811  三十八·AI 权限
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = _open_settings(st, put_status=412)
        st.page.wait_for_selector('[data-card="permissions"]:not([hidden])')
        before = len([c for c in backend.calls if c[0] == "GET" and c[1] == "core/activity/settings"])
        st.page.locator('label:has-text("可以直接施加窗口分类") input').click()
        st.page.wait_for_function("() => document.querySelector('[data-card=\"permissions\"] .hs-msg:not([hidden])')")
        assert "刷新到最新" in st.page.locator('[data-card="permissions"] .hs-msg').inner_text()
        assert len([c for c in backend.calls if c[0] == "GET" and c[1] == "core/activity/settings"]) == before + 1
        assert st.page.locator('[data-key="agentDirect.windowsClassify"]').is_checked() is False


def test_a_revoke_answered_404_refreshes_the_list(browser, base) -> None:  # noqa: F811  三十八·令牌
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_settings(st, revoke_status=404)
        st.page.wait_for_selector(".hs-item")
        st.page.once("dialog", lambda d: d.accept())
        st.page.click(".hs-item .hs-danger")
        st.page.wait_for_function("() => document.querySelectorAll('.hs-item').length === 0")
        assert "没有这个令牌" in st.page.locator('[data-card="tokens"] .hs-msg').inner_text()


def _fill_password(st: Any, old: str, new: str) -> None:
    card = st.page.locator('[data-card="password"]')
    card.locator('input[autocomplete="current-password"]').fill(old)
    card.locator('input[autocomplete="new-password"]').fill(new)
    card.locator("button:has-text('修改密码')").click()


def test_password_card_posts_old_and_new_and_goes_to_the_login_page(browser, base) -> None:  # noqa: F811  三十八·10
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = _open_settings(st)
        st.page.wait_for_selector('[data-card="password"]:not([hidden])')
        card = st.page.locator('[data-card="password"]')
        assert card.locator("h3").inner_text() == "密码"
        assert card.locator("input").evaluate_all("els => els.map(e => [e.type, e.autocomplete])") == [["password", "current-password"], ["password", "new-password"]]
        st.page.route(re.compile(r".*/login/$"), lambda r: r.fulfill(status=200, content_type="text/html", body="login"))
        _fill_password(st, "old-pass-123", "new-pass-456")
        st.page.wait_for_url(re.compile(r".*/login/$"))
        assert [c[2] for c in backend.posts("auth/password")] == [{"old": "old-pass-123", "new": "new-pass-456"}]


def test_password_card_wrong_password_shows_one_line_and_clears_both_inputs(browser, base) -> None:  # noqa: F811  三十八·10
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = _open_settings(st, password_status=403)
        st.page.wait_for_selector('[data-card="password"]:not([hidden])')
        _fill_password(st, "wrong-one-1", "new-pass-456")
        st.page.wait_for_selector('[data-card="password"] .hs-msg:not([hidden])')
        card = st.page.locator('[data-card="password"]')
        assert card.locator(".hs-msg").inner_text() == "当前密码不对。"
        assert card.locator("input").evaluate_all("els => els.map(e => e.value)") == ["", ""]
        assert len(backend.posts("auth/password")) == 1
        assert "new-pass-456" not in st.page.evaluate("() => JSON.stringify([localStorage, sessionStorage]) + document.body.innerHTML")


def test_password_card_is_absent_while_viewing_and_for_the_shared_password_identity(browser, base) -> None:  # noqa: F811  三十八·10
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_settings(st, viewing={"id": "u2", "name": "小王"})
        st.page.wait_for_selector('[data-card="permissions"]:not([hidden])')
        assert st.page.locator('[data-card="password"]').is_hidden()
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_settings(st, me_user={"id": "u_local", "name": "local"})
        st.page.wait_for_selector('[data-card="permissions"]:not([hidden])')
        assert st.page.locator('[data-card="password"]').is_hidden()
