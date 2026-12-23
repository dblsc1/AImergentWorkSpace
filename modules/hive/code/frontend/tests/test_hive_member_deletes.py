"""管理员看成员时「设置」里的「员工已删除」「改动记录」（hive.stage.v1「三十八」12、13），
和员工端口蜂巢页顶上的「已同步到管理员」一行（「三十九」）。接口全在浏览器侧桩掉；点击用真鼠标。"""

from __future__ import annotations

import json
import os
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

from test_hive_human_page import _day, _open
from test_hive_settings_card import _open_settings
from test_hive_stage import _iso, base, browser, open_stage  # noqa: F401

SHOTS = os.environ.get("MEMBER_DELETES_SHOTS", "")
DELETED_CARD, CHANGES_CARD = '[data-card="deleted"]', '[data-card="changes"]'
EVIL = "<img src=x onerror=alert(1)>"
DELETED = [
    {"objectType": "projects", "objectId": "p_old", "name": "旧项目", "parentId": "z_a", "parentName": "学习", "deletedAt": "2026-12-23T06:32:00Z"},
    {"objectType": "tasks", "objectId": "t_x", "name": EVIL, "parentId": "p_old", "parentName": "旧项目", "deletedAt": "2026-12-22T01:05:00Z"},
    {"objectType": "zones", "objectId": "z_gone", "name": "没了的分区", "parentId": None, "parentName": None, "deletedAt": "2026-12-21T09:00:00Z"},
]


def _entry(seq: int, op: str, otype: str, oid: str, **over: Any) -> dict[str, Any]:
    return {"seq": seq, "at": "2026-12-23T06:32:00Z", "actor": "human", "op": op, "objectType": otype, "objectId": oid, "outcome": "applied", "changes": {}, "before": {}, **over}


AUDIT = [
    _entry(9, "update", "projects", "p_math", changes={"zoneId": "z_b"}, before={"zoneId": "z_a"}),
    _entry(8, "update", "tasks", "t_p_math", actor="ai", changes={"projectId": "p_old"}, before={"projectId": "p_math"}),
    _entry(7, "update", "tasks", "t_p_math", changes={"name": EVIL}, before={"name": "数学的任务"}),
    _entry(6, "update", "tasks", "t_p_math", changes={"done": True}, before={"done": False}),
    _entry(5, "update", "tasks", "t_p_math", outcome="denied", changes={"name": "没成"}, before={}),
    _entry(4, "delete", "projects", "p_old", before={"name": "旧项目", "zoneId": "z_a"}),
    _entry(3, "approve", "proposals", "pr1", changes={"kind": "task", "name": "提案甲"}),
    _entry(2, "reject", "reports", "r1", actor="ai", changes={"kind": "daily", "name": "报告乙"}),
    _entry(1, "snapshot", "snapshot", "s1"),
]


class PlannerStub:
    """planner/deleted、restore、purge、audit。calls = (方法, 路径, 体)。"""

    def __init__(self, page: Any, *, deleted: list[dict] | None = None, audit: list[dict] | None = None, deleted_status: int = 200,
                 audit_status: int = 200, write_status: int = 200, restored: list[dict] | None = None) -> None:
        self.deleted = [dict(d) for d in (DELETED if deleted is None else deleted)]
        self.audit, self.deleted_status, self.audit_status, self.write_status = AUDIT if audit is None else audit, deleted_status, audit_status, write_status
        self.restored = restored
        self.calls: list[tuple[str, str, Any]] = []
        page.route(re.compile(r".*/api/core/planner/(deleted(/restore|/purge)?|audit)(\?.*)?$"), self.answer)

    def answer(self, route: Any) -> None:
        r = route.request
        path = r.url.split("/api/core/", 1)[1]
        body = json.loads(r.post_data) if r.post_data else None
        self.calls.append((r.method, path, body))
        if r.method == "GET":
            status = self.audit_status if path.startswith("planner/audit") else self.deleted_status
            out: Any = {"total": 1, "items": self.audit if path.startswith("planner/audit") else self.deleted} if status == 200 else {"detail": "forbidden"}
            route.fulfill(status=status, content_type="application/json", body=json.dumps(out, ensure_ascii=False))
        elif self.write_status != 200 and self.write_status != 204:
            route.fulfill(status=self.write_status, content_type="application/json", body=json.dumps({"detail": "上级项目已被清除，恢复不了 <b>x</b>"}, ensure_ascii=False))
        elif path.endswith("/purge"):
            self.deleted = [d for d in self.deleted if d["objectId"] != body["objectId"]]
            route.fulfill(status=204)
        else:
            gone = [d for d in self.deleted if d["objectId"] == body["objectId"]]
            self.deleted = [d for d in self.deleted if d["objectId"] != body["objectId"]]
            out = {"restored": self.restored or [{"objectType": d["objectType"], "objectId": d["objectId"], "name": d["name"]} for d in gone]}
            route.fulfill(status=200, content_type="application/json", body=json.dumps(out, ensure_ascii=False))

    def writes(self) -> list[tuple[str, str, Any]]:
        return [c for c in self.calls if c[0] != "GET"]

    def reads(self, kind: str) -> int:
        return len([c for c in self.calls if c[0] == "GET" and c[1].startswith("planner/" + kind)])


def _open_member(st: Any, *, viewing: bool = True, **kw: Any) -> PlannerStub:
    stub = PlannerStub(st.page, **kw)
    _open_settings(st, viewing={"id": "u2", "name": "小王"} if viewing else None)
    st.page.wait_for_selector('[data-card="permissions"]:not([hidden])')
    return stub


def _shot(st: Any, name: str) -> None:
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        st.page.locator(DELETED_CARD).screenshot(path=str(Path(SHOTS) / (name + "-deleted.png")))
        st.page.locator(CHANGES_CARD).screenshot(path=str(Path(SHOTS) / (name + "-changes.png")))


def _deleted_rows(st: Any) -> list[list[str]]:
    return st.page.locator(DELETED_CARD + " .hs-item").evaluate_all("els => els.map(e => [...e.children].map(c => c.textContent))")


def _change_rows(st: Any) -> list[list[str]]:
    return st.page.locator(CHANGES_CARD + " .hs-item").evaluate_all("els => els.map(e => [...e.children].map(c => c.textContent))")


def test_cards_follow_private_folders_and_show_the_deleted_rows(browser, base) -> None:  # noqa: F811  三十八·12
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_member(st)
        st.page.wait_for_selector(DELETED_CARD + ":not([hidden])")
        st.page.wait_for_selector(CHANGES_CARD + ":not([hidden])")
        assert st.page.locator(".hs-card:not([hidden]) h3").all_inner_texts() == ["AI 权限", "活动检测", "分类", "员工已删除", "改动记录"]   # 私人文件夹卡此桩里没有；管理员看成员不出令牌卡与密码卡
        assert _deleted_rows(st) == [["项目", "旧项目", "学习", "12-23 14:32", "恢复", "彻底清除"],
                                      ["任务", EVIL, "旧项目", "12-22 09:05", "恢复", "彻底清除"],
                                      ["分区", "没了的分区", "12-21 17:00", "恢复", "彻底清除"]]
        _shot(st, "cards-admin-viewing")


def test_cards_are_hidden_for_an_ordinary_user_without_asking(browser, base) -> None:  # noqa: F811  三十八·12
    with open_stage(browser, base, width=1600, setup=_day) as st:
        stub = _open_member(st, viewing=False)
        st.page.wait_for_selector('[data-card="tiers"]:not([hidden])')
        st.page.wait_for_timeout(300)
        assert st.page.locator(DELETED_CARD + ", " + CHANGES_CARD).count() == 0      # DOM 里都没有
        assert st.page.locator(".hs-card:not([hidden]) h3").all_inner_texts() == ["Agent 令牌", "AI 权限", "活动检测", "分类", "密码"]
        assert stub.calls == []


def test_cards_are_hidden_on_403_or_a_failed_read(browser, base) -> None:  # noqa: F811  三十八·12
    for kw in ({"deleted_status": 403}, {"deleted_status": 500}, {"audit_status": 403}):
        with open_stage(browser, base, width=1600, setup=_day) as st:
            stub = _open_member(st, **kw)
            st.page.wait_for_selector('[data-card="tiers"]:not([hidden])')
            st.page.wait_for_timeout(400)
            hidden = st.page.locator(DELETED_CARD).count() == 0, st.page.locator(CHANGES_CARD).count() == 0
            assert hidden == ((True, False) if "deleted_status" in kw else (False, True)), (kw, hidden)
            assert stub.reads("audit") <= 1 and stub.reads("deleted") == 1


def test_empty_lists_keep_the_cards_with_one_line(browser, base) -> None:  # noqa: F811  三十八·12、13
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_member(st, deleted=[], audit=[])
        st.page.wait_for_selector(DELETED_CARD + ":not([hidden])")
        st.page.wait_for_selector(CHANGES_CARD + ":not([hidden])")
        assert _deleted_rows(st) == [["没有"]] and _change_rows(st) == [["没有"]]


def test_restore_sends_the_body_rereads_and_refreshes_the_page_tree(browser, base) -> None:  # noqa: F811  三十八·12
    with open_stage(browser, base, width=1600, setup=_day) as st:
        stub = _open_member(st, restored=[{"objectType": "zones", "objectId": "z_a", "name": "学习"}, {"objectType": "projects", "objectId": "p_old", "name": "旧项目"}])
        st.page.wait_for_selector(DELETED_CARD + ":not([hidden])")
        trees, deleted_reads = len([u for u in st.requests if "views/tree" in u]), stub.reads("deleted")
        st.page.locator(DELETED_CARD + " .hs-item").nth(0).locator("button:has-text('恢复')").click()
        st.page.wait_for_function("() => document.querySelectorAll('[data-card=\"deleted\"] .hs-item').length === 2")
        assert stub.writes() == [("POST", "planner/deleted/restore", {"objectType": "projects", "objectId": "p_old"})]
        assert stub.reads("deleted") == deleted_reads + 1
        st.page.wait_for_timeout(300)
        assert len([u for u in st.requests if "views/tree" in u]) > trees      # 页面自己的树也重读了
        assert [r[1] for r in _deleted_rows(st)] == [EVIL, "没了的分区"]


def test_purge_needs_a_confirm_and_sends_the_body(browser, base) -> None:  # noqa: F811  三十八·12
    with open_stage(browser, base, width=1600, setup=_day) as st:
        stub = _open_member(st)
        st.page.wait_for_selector(DELETED_CARD + ":not([hidden])")
        answers = [False, True]
        seen: list[str] = []
        st.page.on("dialog", lambda d: (seen.append(d.message), d.accept() if answers.pop(0) else d.dismiss()))
        button = st.page.locator(DELETED_CARD + " .hs-item").nth(2).locator("button:has-text('彻底清除')")
        button.click()
        st.page.wait_for_timeout(200)
        assert stub.writes() == [] and len(seen) == 1 and "没了的分区" in seen[0]      # 取消：什么也没发
        button.click()
        st.page.wait_for_function("() => document.querySelectorAll('[data-card=\"deleted\"] .hs-item').length === 2")
        assert stub.writes() == [("POST", "planner/deleted/purge", {"objectType": "zones", "objectId": "z_gone"})]


def test_a_server_error_is_shown_as_text_in_the_card(browser, base) -> None:  # noqa: F811  三十八·12
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_member(st, write_status=409)
        st.page.wait_for_selector(DELETED_CARD + ":not([hidden])")
        st.page.locator(DELETED_CARD + " .hs-item").nth(0).locator("button:has-text('恢复')").click()
        st.page.wait_for_selector(DELETED_CARD + " .hs-msg.is-error:not([hidden])")
        assert st.page.locator(DELETED_CARD + " .hs-msg").inner_text() == "上级项目已被清除，恢复不了 <b>x</b>"
        assert st.page.locator(DELETED_CARD + " b").count() == 0
        assert len(_deleted_rows(st)) == 3 and st.page.locator(DELETED_CARD + " button:disabled").count() == 0


def test_change_log_filters_and_words_every_kind_with_names_for_ids(browser, base) -> None:  # noqa: F811  三十八·13
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_member(st)
        st.page.wait_for_selector(CHANGES_CARD + " .hs-item")
        assert _change_rows(st) == [
            ["12-23 14:32", "人", "移动", "学习 → 制作"],                               # z_a / z_b：页面的树里的分区名
            ["12-23 14:32", "AI", "改归属", "数学 → 旧项目"],                             # p_old 不在树里：从已删除清单里找
            ["12-23 14:32", "人", "改名", "数学的任务 → " + EVIL],
            ["12-23 14:32", "人", "删除", "旧项目"],
            ["12-23 14:32", "人", "批准", "提案甲"],
            ["12-23 14:32", "AI", "不要", "报告乙"],
        ]                                                                              # done、denied、snapshot 都没有
        assert st.page.locator(CARD_IMG).count() == 0


CARD_IMG = "[data-card] img"


def test_change_log_shows_all_keys_of_one_entry_in_one_row_and_falls_back_to_the_raw_id(browser, base) -> None:  # noqa: F811  三十八·13
    audit = [_entry(2, "update", "projects", "p_math", changes={"name": "B", "zoneId": "z_nowhere"}, before={"name": "A", "zoneId": "z_a"}),
             _entry(1, "restore", "tasks", "t_unknown")]
    with open_stage(browser, base, width=1600, setup=_day) as st:
        _open_member(st, audit=audit)
        st.page.wait_for_selector(CHANGES_CARD + " .hs-item")
        assert _change_rows(st) == [["12-23 14:32", "人", "改名、移动", "改名：A → B", "移动：学习 → z_nowhere"],
                                     ["12-23 14:32", "人", "恢复", "→ t_unknown"]]


def test_change_log_keeps_only_the_latest_hundred(browser, base) -> None:  # noqa: F811  三十八·13
    audit = [_entry(500 - i, "delete", "tasks", f"t{i}", before={"name": f"n{i}"}) for i in range(130)]
    with open_stage(browser, base, width=1600, setup=_day) as st:
        stub = _open_member(st, audit=audit)
        st.page.wait_for_selector(CHANGES_CARD + " .hs-item")
        rows = _change_rows(st)
        assert len(rows) == 100 and rows[0][3] == "n0" and rows[-1][3] == "n99"
        assert any(c[1] == "planner/audit?limit=500" for c in stub.calls)


def test_xss_names_are_text_everywhere_in_both_cards(browser, base) -> None:  # noqa: F811  三十八·12、13
    with open_stage(browser, base, width=1600, setup=_day) as st:
        dialogs: list[str] = []
        st.page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        _open_member(st)
        st.page.wait_for_selector(CHANGES_CARD + " .hs-item")
        assert st.page.locator(DELETED_CARD + " img, " + CHANGES_CARD + " img").count() == 0
        assert EVIL in st.page.locator(DELETED_CARD).inner_text() and EVIL in st.page.locator(CHANGES_CARD).inner_text()
        st.page.wait_for_timeout(200)
        assert dialogs == []


# ── 三十九：员工端口顶上的同步行 ──

def _sync_setup(port: str | None, report: Any, status: int = 200) -> Any:
    def setup(st: Any) -> None:
        _day(st)
        st.last_report_reads = 0
        me = {"ok": True, "user": {"id": "u1", "name": "bob"}, **({"port": port} if port else {})}
        st.page.route(re.compile(r".*/api/auth/me$"), lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(me)))

        def last_report(r: Any) -> None:
            st.last_report_reads += 1
            body = report() if callable(report) else report
            r.fulfill(status=status, content_type="application/json", body=json.dumps(body))
        st.page.route(re.compile(r".*/api/core/agents/last-report$"), last_report)
    return setup


def test_sync_line_shows_today_as_clock_and_other_days_with_the_date(browser, base) -> None:  # noqa: F811  三十九
    holder: dict[str, str] = {}
    def report() -> dict[str, str]:
        return {"at": holder["at"]}
    with open_stage(browser, base, width=1280, height=720, setup=lambda st: (_sync_setup("employee", report)(st), holder.update(at=_iso(st.now() - timedelta(minutes=30))))) as st:
        st.page.reload()
        st.page.wait_for_function("() => !document.querySelector('#syncLine').hidden")
        now = st.now().astimezone(__import__("zoneinfo").ZoneInfo("Asia/Shanghai"))
        assert st.page.locator("#syncLine").inner_text() == "已同步到管理员，最近一次 " + (now - timedelta(minutes=30)).strftime("%H:%M")
        holder["at"] = _iso(st.now() - timedelta(days=2, hours=1))
        st.page.clock.run_for(60000)
        st.page.wait_for_function("() => /最近一次 \\d\\d-\\d\\d \\d\\d:\\d\\d$/.test(document.querySelector('#syncLine').textContent)")
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            st.page.screenshot(path=str(Path(SHOTS) / "top-line-1280x720.png"), clip={"x": 0, "y": 0, "width": 1280, "height": 200})


def test_sync_line_for_nothing_reported_yet_and_rereads_every_minute(browser, base) -> None:  # noqa: F811  三十九
    with open_stage(browser, base, width=390, height=844, setup=_sync_setup("employee", {"at": None})) as st:
        st.page.reload()
        st.page.wait_for_function("() => !document.querySelector('#syncLine').hidden")
        assert st.page.locator("#syncLine").inner_text() == "还没有同步到管理员"
        reads = st.last_report_reads
        st.page.clock.run_for(60000)
        st.page.wait_for_timeout(200)
        assert st.last_report_reads == reads + 1
        box, brand, actions = st.box("#syncLine"), st.box(".brand"), st.box(".top-actions")
        assert box["x"] >= 0 and box["x"] + box["width"] <= 390, box
        assert brand["y"] + brand["height"] <= actions["y"] + 1 or box["x"] + box["width"] <= actions["x"] + 1, (brand, actions)   # 窄屏换到操作按钮上面，不压在它们上
        assert st.page.evaluate("() => document.documentElement.scrollWidth <= document.documentElement.clientWidth")
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            st.page.screenshot(path=str(Path(SHOTS) / "top-line-390x844.png"), clip={"x": 0, "y": 0, "width": 390, "height": 260})


def test_sync_line_is_absent_off_the_employee_port_and_when_the_read_fails(browser, base) -> None:  # noqa: F811  三十九
    for port, report, status in (("admin", {"at": None}, 200), (None, {"at": None}, 200), ("employee", {"detail": "x"}, 500), ("employee", {"total": 0}, 200)):
        with open_stage(browser, base, width=1280, setup=_sync_setup(port, report, status)) as st:
            st.page.reload()
            st.page.wait_for_timeout(500)
            assert st.page.locator("#syncLine").evaluate("e => e.hidden && e.textContent === ''"), (port, status)
            if port != "employee":
                assert st.last_report_reads == 0
