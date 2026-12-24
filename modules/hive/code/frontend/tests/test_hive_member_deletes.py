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
    {"objectType": "projects", "objectId": "p_old", "name": "旧项目", "parentId": "z_a", "parentName": "学习", "deletedAt": "2026-12-23T06:32:00Z",
     "document": {"id": "p_old", "key": "P9", "zoneId": "z_a", "name": "旧项目", "status": "active", "progress": 0, "tasks": []}},
    {"objectType": "tasks", "objectId": "t_x", "name": EVIL, "parentId": "p_math", "parentName": "数学", "deletedAt": "2026-12-22T01:05:00Z",
     "document": {"id": "t_x", "key": "T9", "name": EVIL, "projectId": "p_math", "done": False, "kind": "normal"}},
    {"objectType": "zones", "objectId": "z_gone", "name": "没了的分区", "parentId": None, "parentName": None, "deletedAt": "2026-12-21T09:00:00Z",
     "document": {"id": "z_gone", "key": "Z9", "name": "没了的分区", "color": "#999999", "order": 7}},
    {"objectType": "projects", "objectId": "p_in_gone", "name": "没了的项目", "parentId": "z_gone", "parentName": "没了的分区", "deletedAt": "2026-12-21T09:00:00Z",
     "document": {"id": "p_in_gone", "key": "P8", "zoneId": "z_gone", "name": "没了的项目", "status": "active", "progress": 0, "tasks": []}},
    {"objectType": "tasks", "objectId": "t_y", "name": "旧项目里的任务", "parentId": "p_old", "parentName": "旧项目", "deletedAt": "2026-12-23T06:30:00Z",
     "document": {"id": "t_y", "key": "T8", "name": "旧项目里的任务", "projectId": "p_old", "done": False, "kind": "normal"}},
]


def _entry(seq: int, op: str, otype: str, oid: str, **over: Any) -> dict[str, Any]:
    return {"seq": seq, "at": "2026-12-23T06:32:00Z", "actor": "human", "op": op, "objectType": otype, "objectId": oid, "outcome": "applied", "changes": {}, "before": {}, **over}


AUDIT = [
    _entry(9, "update", "projects", "p_math", changes={"zoneId": "z_b"}, before={"zoneId": "z_a", "name": "数学"}),
    _entry(8, "update", "tasks", "t_p_math", actor="ai", changes={"projectId": "p_old"}, before={"projectId": "p_math", "name": "数学的任务"}),
    _entry(7, "update", "tasks", "t_p_math", changes={"name": EVIL}, before={"name": "数学的任务"}),
    _entry(6, "update", "tasks", "t_p_math", changes={"done": True}, before={"done": False}),
    _entry(5, "update", "tasks", "t_p_math", outcome="denied", changes={"name": "没成"}, before={}),
    _entry(4, "delete", "projects", "p_old", before={"name": "旧项目", "zoneId": "z_a"}),
    _entry(3, "approve", "proposals", "pr1", changes={"kind": "task", "name": "提案甲"}),
    _entry(2, "reject", "reports", "r1", actor="ai", changes={"kind": "daily", "name": "报告乙"}),
    _entry(1, "snapshot", "snapshot", "s1"),
    _entry(10, "purge", "tasks", "t_gone", before={"name": "清掉的任务", "projectId": "p_math"}),
    _entry(11, "restore", "zones", "z_a"),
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


def member_setup(*, viewing: bool = True, **kw: Any) -> tuple[Any, dict[str, PlannerStub]]:
    """页面加载前就桩好 auth/me（带不带 viewing）和 planner 的几个端点：蜂巢上画已删除的东西是页面一加载就读的。"""
    box: dict[str, PlannerStub] = {}

    def setup(st: Any) -> None:
        _day(st)
        me = {"ok": True, "user": {"id": "u1", "name": "管理员"}, "port": "admin", **({"viewing": {"id": "u2", "name": "小王"}} if viewing else {})}
        st.page.route(re.compile(r".*/api/auth/me$"), lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(me)))
        box["stub"] = PlannerStub(st.page, **kw)
    return setup, box


def _open_member(st: Any, *, viewing: bool = True) -> None:
    _open_settings(st, viewing={"id": "u2", "name": "小王"} if viewing else None)
    st.page.wait_for_selector('[data-card="permissions"]:not([hidden])')


def _shot(st: Any, name: str) -> None:
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        st.page.locator(CHANGES_CARD).screenshot(path=str(Path(SHOTS) / (name + "-changes.png")))


def _change_rows(st: Any) -> list[list[str]]:
    return st.page.locator(CHANGES_CARD + " .hs-item").evaluate_all("els => els.map(e => [...e.children].map(c => c.textContent))")




def test_the_deleted_card_is_gone_and_the_change_log_stays_after_the_private_folders(browser, base) -> None:  # noqa: F811  三十八·12（已被「四十」取代）、13
    setup, box = member_setup()
    with open_stage(browser, base, width=1600, setup=setup) as st:
        _open_member(st)
        st.page.wait_for_selector(CHANGES_CARD + ":not([hidden])")
        assert st.page.locator(".hs-card:not([hidden]) h3").all_inner_texts() == ["AI 权限", "活动检测", "分类", "改动记录"]
        assert st.page.locator(DELETED_CARD).count() == 0


def test_change_log_is_absent_for_an_ordinary_user_without_asking(browser, base) -> None:  # noqa: F811  三十八·13
    setup, box = member_setup(viewing=False)
    with open_stage(browser, base, width=1600, setup=setup) as st:
        _open_member(st, viewing=False)
        st.page.wait_for_selector('[data-card="tiers"]:not([hidden])')
        st.page.wait_for_timeout(300)
        assert st.page.locator(CHANGES_CARD).count() == 0
        assert st.page.locator(".hs-card:not([hidden]) h3").all_inner_texts() == ["Agent 令牌", "AI 权限", "活动检测", "分类", "密码"]
        assert [c for c in box["stub"].calls if "deleted" in c[1] or "limit=500" in c[1]] == []   # 蜂巢页自己读的 audit?limit=300 不算


def test_change_log_is_absent_when_the_audit_read_fails(browser, base) -> None:  # noqa: F811  三十八·13
    setup, box = member_setup(audit_status=403)
    with open_stage(browser, base, width=1600, setup=setup) as st:
        _open_member(st)
        st.page.wait_for_selector('[data-card="tiers"]:not([hidden])')
        st.page.wait_for_timeout(300)
        assert st.page.locator(CHANGES_CARD).count() == 0 and len([c for c in box["stub"].calls if "limit=500" in c[1]]) == 1


def test_change_log_filters_and_words_every_kind_with_names_for_ids(browser, base) -> None:  # noqa: F811  三十八·13
    setup, box = member_setup()
    with open_stage(browser, base, width=1600, setup=setup) as st:
        _open_member(st)
        st.page.wait_for_selector(CHANGES_CARD + " .hs-item")
        assert _change_rows(st) == [
            ["12-23 14:32", "人", "移动", "项目 数学", "学习 → 制作"],                    # z_a / z_b：页面的树里的分区名
            ["12-23 14:32", "AI", "改归属", "任务 数学的任务", "数学 → 旧项目"],             # p_old 不在树里：从蜂巢上画着的已删除清单里找
            ["12-23 14:32", "人", "改名", "任务", "数学的任务 → " + EVIL],               # 改名行不重复名字
            ["12-23 14:32", "人", "删除", "项目 旧项目"],
            ["12-23 14:32", "人", "批准", "提案甲"],
            ["12-23 14:32", "AI", "不要", "报告乙"],
            ["12-23 14:32", "人", "彻底清除", "任务 清掉的任务"],
            ["12-23 14:32", "人", "恢复", "分区 学习"],                                  # 没有 before.name：查树里的名字
        ]                                                                              # done、denied、snapshot 都没有
        assert st.page.locator("[data-card] img").count() == 0
        _shot(st, "cards-admin-viewing")


def test_change_log_words_the_ai_permission_switches_and_the_administrator(browser, base) -> None:  # noqa: F811  四十二·3
    audit = [_entry(3, "update", "settings", "agentDirect", port="admin", changes={"honeycombCreate": True}, before={"honeycombCreate": False}),
             _entry(2, "update", "settings", "agentDirect", port="employee", changes={"enabled": False, "honeycombRecords": False}, before={"enabled": True, "honeycombRecords": True}),
             _entry(1, "delete", "projects", "p_old", port="admin", before={"name": "旧项目"}),
             _entry(0, "delete", "projects", "p_old", before={"name": "旧项目"})]   # 老记录没有 port
    setup, box = member_setup(audit=audit)
    with open_stage(browser, base, width=1600, setup=setup) as st:
        _open_member(st)
        st.page.wait_for_selector(CHANGES_CARD + " .hs-item")
        assert _change_rows(st) == [
            ["12-23 14:32", "管理员", "可以直接新建项目和任务", "AI 权限", "关 → 开"],
            ["12-23 14:32", "人", "允许 agent 直接施加、可以直接改我的项目和任务", "AI 权限", "允许 agent 直接施加：开 → 关", "可以直接改我的项目和任务：开 → 关"],
            ["12-23 14:32", "管理员", "删除", "项目 旧项目"],
            ["12-23 14:32", "人", "删除", "项目 旧项目"]]
        _shot(st, "settings-by-admin")


def test_change_log_shows_all_keys_of_one_entry_in_one_row_and_falls_back_to_the_raw_id(browser, base) -> None:  # noqa: F811  三十八·13
    audit = [_entry(2, "update", "projects", "p_math", changes={"name": "B", "zoneId": "z_nowhere"}, before={"name": "A", "zoneId": "z_a"}),
             _entry(1, "restore", "tasks", "t_unknown")]
    setup, box = member_setup(audit=audit)
    with open_stage(browser, base, width=1600, setup=setup) as st:
        _open_member(st)
        st.page.wait_for_selector(CHANGES_CARD + " .hs-item")
        assert _change_rows(st) == [["12-23 14:32", "人", "改名、移动", "项目", "改名：A → B", "移动：学习 → z_nowhere"],
                                     ["12-23 14:32", "人", "恢复", "任务 t_unknown"]]


def test_change_log_keeps_only_the_latest_hundred(browser, base) -> None:  # noqa: F811  三十八·13
    audit = [_entry(500 - i, "delete", "tasks", f"t{i}", before={"name": f"n{i}"}) for i in range(130)]
    setup, box = member_setup(audit=audit)
    with open_stage(browser, base, width=1600, setup=setup) as st:
        _open_member(st)
        st.page.wait_for_selector(CHANGES_CARD + " .hs-item")
        rows = _change_rows(st)
        assert len(rows) == 100 and rows[0][3] == "任务 n0" and rows[-1][3] == "任务 n99"
        assert any(c[1] == "planner/audit?limit=500" for c in box["stub"].calls)


def test_xss_names_are_text_in_the_change_log(browser, base) -> None:  # noqa: F811  三十八·13
    setup, box = member_setup()
    with open_stage(browser, base, width=1600, setup=setup) as st:
        dialogs: list[str] = []
        st.page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        _open_member(st)
        st.page.wait_for_selector(CHANGES_CARD + " .hs-item")
        assert st.page.locator(CHANGES_CARD + " img").count() == 0 and EVIL in st.page.locator(CHANGES_CARD).inner_text()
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
