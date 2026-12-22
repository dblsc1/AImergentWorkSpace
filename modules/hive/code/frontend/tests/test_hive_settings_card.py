"""人的页面里的「设置」卡（hive.stage.v1「三十八」）：Agent 令牌、活动检测的权限。

认证服务与 nexus-core 的几个端点在浏览器侧桩掉；点击用真鼠标。
"""

from __future__ import annotations

import json
from typing import Any

from test_hive_human_page import _day, _open
from test_hive_stage import base, browser, open_stage  # noqa: F401

EXISTING = [{"id": "aaaaaaaaaaaaaaaa", "scope": "read", "name": "旧笔记本", "createdAt": "2026-12-01T08:00:00Z", "expiresAt": "2027-03-01T08:00:00Z"}]
ACCOUNT = {"version": 3, "tiers": True, "highConfidenceThresholdPercent": 90,
           "agentDirect": {"enabled": True, "windowsClassify": False, "honeycombRecords": False}}


class Backend:
    """令牌与权限用到的全部端点。calls 里每条 = (方法, 路径, 体, If-Match)。"""

    def __init__(self, page: Any, *, tokens_status: int = 200, account: dict | None = None, rules_direct: bool | None = False, put_status: int = 200) -> None:
        self.tokens = [dict(t) for t in EXISTING]
        self.account = json.loads(json.dumps(ACCOUNT if account is None else account))
        self.rules_direct = rules_direct
        self.tokens_status, self.put_status = tokens_status, put_status
        self.calls: list[tuple[str, str, Any, str | None]] = []
        page.route("**/api/auth/tokens**", self.auth)
        page.route("**/api/core/activity/settings", self.settings)
        page.route("**/api/core/detector/rules", self.rules)
        page.route("**/api/core/detector/rules/ai-direct", self.ai_direct)

    @staticmethod
    def _reply(route: Any, status: int, body: Any) -> None:
        route.fulfill(status=status, content_type="application/json", body="" if status == 204 else json.dumps(body, ensure_ascii=False))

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
            self._reply(route, 204, None)
        else:
            self._reply(route, 404, {})

    def settings(self, route: Any) -> None:
        body, method = self._log(route)
        if method == "PUT" and self.put_status == 200:
            self.account = {**body, "version": self.account["version"] + 1}
        if method == "PUT" and self.put_status != 200:
            self._reply(route, self.put_status, {"detail": "高置信度之外的原因"})
        else:
            self._reply(route, 200, self.account)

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
    st.page.wait_for_selector('.hs-card[data-card="settings"]')
    return backend


def test_settings_card_is_the_fourth_card_with_only_the_two_blocks(browser, base) -> None:  # noqa: F811  三十八·1
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_settings(st)
        st.page.wait_for_selector('[data-block="tokens"]:not([hidden])')
        st.page.wait_for_selector('[data-block="permissions"]:not([hidden])')
        assert st.page.locator(".hp-card h3").all_inner_texts()[-1] == "设置"
        assert st.page.locator(".hs-card h4").all_inner_texts() == ["Agent 令牌", "活动检测的权限"]
        assert st.page.locator(".hs-card p").count() == 0 or all(not p.is_visible() for p in st.page.locator(".hs-card p").all())   # 没有说明段落：只有（藏着的）结果提示
        assert st.page.locator(".hs-scopes .hs-opt").all_inner_texts() == ["只上报", "只读", "读写"]
        assert st.page.locator(".hs-scopes input:checked").evaluate("e => e.value") == "read"
        assert st.page.locator(".hs-item").count() == 1 and st.page.locator(".hs-item-name").inner_text() == "旧笔记本"
        assert st.page.locator(".hs-card").evaluate("e => e.parentElement.lastElementChild === e")      # 在三张卡后面
        assert st.posts == []


def test_generating_a_token_posts_scope_and_note_and_shows_the_secret_once(browser, base) -> None:  # noqa: F811  三十八·2
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = _open_settings(st)
        st.page.wait_for_selector(".hs-form")
        st.page.locator('.hs-scopes label:has-text("只上报")').click()
        st.page.fill(".hs-name", "沙箱里的编码代理")
        st.page.click(".hs-primary")
        st.page.wait_for_selector(".hs-fresh:not([hidden])")
        assert backend.posts("auth/tokens") == [("POST", "auth/tokens", {"scope": "report", "name": "沙箱里的编码代理"}, None)]
        assert st.page.locator(".hs-secret").inner_text() == "hc_secret_once"
        assert st.page.locator(".hs-secret-copy").inner_text() == "复制"
        assert st.page.locator(".hs-snip").count() == 2                                # 只上报：钩子配置 + 环境变量
        assert "hc_secret_once" in st.page.locator(".hs-snips").inner_text()
        assert st.page.locator(".hs-name").input_value() == ""
        st.page.wait_for_function("() => document.querySelectorAll('.hs-item').length === 2")
        assert "hc_secret_once" not in st.page.locator(".hs-list").inner_text()          # 列表里没有令牌本身
        storage = st.page.evaluate("() => JSON.stringify([localStorage, sessionStorage, document.cookie, location.href])")
        assert "hc_secret_once" not in storage
        st.page.click(".hs-fresh .hs-btn:has-text('我已保存好')")                          # 点掉就忘
        assert st.page.locator(".hs-fresh").is_hidden() and st.page.locator(".hs-secret").inner_text() == ""
        st.page.click(".hs-primary")                                                    # 再发一个：缺省权限只读，备注空
        st.page.wait_for_selector(".hs-fresh:not([hidden])")
        assert backend.posts("auth/tokens")[-1][2] == {"scope": "report", "name": ""}          # 选的权限留着，备注清空了
        assert st.posts == []


def test_a_token_is_revoked_only_after_confirming(browser, base) -> None:  # noqa: F811  三十八·2
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = _open_settings(st)
        st.page.wait_for_selector(".hs-item")
        st.page.once("dialog", lambda d: d.dismiss())
        st.page.click(".hs-item .hs-danger")
        assert backend.posts("auth/tokens/revoke") == [] and st.page.locator(".hs-item").count() == 1
        st.page.once("dialog", lambda d: d.accept())
        st.page.click(".hs-item .hs-danger")
        st.page.wait_for_function("() => document.querySelectorAll('.hs-item').length === 0")
        assert backend.posts("auth/tokens/revoke") == [("POST", "auth/tokens/revoke", {"tokenId": "aaaaaaaaaaaaaaaa"}, None)]


def test_token_block_is_absent_without_an_auth_service_that_lists_tokens(browser, base) -> None:  # noqa: F811  三十八·2
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_settings(st, tokens_status=404)
        st.page.wait_for_selector('[data-block="permissions"]:not([hidden])')
        assert st.page.locator('[data-block="tokens"]').is_hidden() and st.page.locator(".hs-card h4").all_inner_texts()[0] == "Agent 令牌"
        assert st.page.locator('[data-block="tokens"] .hs-form').is_hidden()


def test_503_says_why_and_offers_no_form(browser, base) -> None:  # noqa: F811  三十八·2
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_settings(st, tokens_status=503)
        st.page.wait_for_selector('[data-block="tokens"]:not([hidden])')
        assert st.page.locator(".hs-form").is_hidden() and "AUTH_SECRET" in st.page.locator('[data-block="tokens"] .hs-msg').inner_text()


def test_permission_switches_read_and_write_the_right_endpoints(browser, base) -> None:  # noqa: F811  三十八·3
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = _open_settings(st)
        st.page.wait_for_selector('[data-block="permissions"]:not([hidden])')
        labels = st.page.locator('[data-block="permissions"] .hs-opt').all_inner_texts()
        assert labels == ["允许 agent 直接施加", "可以直接施加窗口分类", "可以直接增删改我的项目记录", "允许 AI 直接改分类规则"]
        state = lambda: st.page.locator('[data-block="permissions"] input').evaluate_all("els => els.map(e => e.checked)")  # noqa: E731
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
        st.page.wait_for_selector('[data-block="permissions"]:not([hidden])')
        st.page.locator('label:has-text("可以直接增删改我的项目记录") input').click()
        st.page.wait_for_selector('[data-block="permissions"] .hs-msg:not([hidden])')
        assert st.page.locator('[data-block="permissions"] .hs-msg').inner_text() == "没打开：高置信度之外的原因"
        assert st.page.locator('[data-key="agentDirect.honeycombRecords"]').is_checked() is False


def test_old_backend_without_settings_or_rules_shows_no_permission_switch(browser, base) -> None:  # noqa: F811  三十八·3
    with open_stage(browser, base, width=1600, setup=_day) as st:
        backend = Backend(st.page, rules_direct=None)
        st.page.unroute("**/api/core/activity/settings")
        st.page.route("**/api/core/activity/settings", lambda r: r.fulfill(status=404, body=""))
        _open(st)
        st.page.wait_for_selector('.hs-card[data-card="settings"]')
        st.page.wait_for_selector('[data-block="tokens"]:not([hidden])')
        assert st.page.locator('[data-block="permissions"]').is_hidden() and backend.rules_direct is None


def test_no_reliability_or_other_old_auto_page_settings_in_the_card(browser, base) -> None:  # noqa: F811  三十八·4
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_settings(st)
        st.page.wait_for_selector('[data-block="permissions"]:not([hidden])')
        text = st.page.locator(".hs-card").inner_text()
        for gone in ("置信", "阈值", "可靠", "三级分类", "进行中的任务", "键盘和鼠标", "隐私", "离开", "分类规则编辑", "重启 ActivityWatch", "自动记下"):
            assert gone not in text, gone
        assert st.page.locator(".hs-card input[type=number], .hs-card select, .hs-card textarea").count() == 0
