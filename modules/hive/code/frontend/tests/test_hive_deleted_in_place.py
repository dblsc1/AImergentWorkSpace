"""管理员看成员时，员工删掉的分区 / 项目 / 任务按原位画在蜂巢与任务列表里（hive.stage.v1「四十」）。接口在浏览器侧桩掉。"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from test_hive_member_deletes import DELETED, EVIL, PlannerStub, member_setup
from test_hive_stage import base, browser, open_stage  # noqa: F401

SHOTS = os.environ.get("DELETED_IN_PLACE_SHOTS", "")
GONE_CELL = ".hex-cell.is-deleted[data-deleted-id={}]"
LIVE_CELLS = ".hex-cell[data-project-id]"


def _shot(st: Any, name: str, selector: str | None = None) -> None:
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        target = st.page.locator(selector).first if selector else st.page
        target.screenshot(path=str(Path(SHOTS) / name))


def _wait_gone(st: Any) -> None:
    st.page.wait_for_selector(".hex-cell.is-deleted")


def _open_cell(st: Any, selector: str) -> None:
    st.page.locator(selector).click()
    st.page.wait_for_selector(selector + ".is-expanded")
    st.page.clock.run_for(600)


def test_nothing_is_asked_or_drawn_for_an_ordinary_user_or_on_the_employee_port(browser, base) -> None:  # noqa: F811  四十
    for viewing, port in ((False, "admin"), (False, None), (True, "employee")):
        setup, box = member_setup(viewing=viewing)
        def with_port(st: Any, setup=setup, port=port) -> None:
            setup(st)
            me = {"ok": True, "user": {"id": "u1", "name": "bob"}, **({"port": port} if port else {}), **({"viewing": {"id": "u2", "name": "x"}} if viewing else {})}
            st.page.route(re.compile(r".*/api/auth/me$"), lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(me)))
        with open_stage(browser, base, width=1280, setup=with_port) as st:
            st.page.wait_for_timeout(400)
            assert [c for c in box["stub"].calls if "deleted" in c[1]] == [], (viewing, port)
            assert st.page.locator(".hex-cell.is-deleted, .hex-zone-label.is-deleted, [data-deleted-id]").count() == 0


def test_deleted_cells_and_zone_are_drawn_greyed_in_place_and_nothing_else_moves(browser, base) -> None:  # noqa: F811  四十·1、2、5
    plain, _ = member_setup(viewing=False)
    with open_stage(browser, base, width=1280, setup=plain) as st:
        st.page.wait_for_timeout(300)
        before = st.page.evaluate("""() => { const A = window.NexusTableHexApp.getState(); return {
            tree: JSON.stringify(A.tree), todos: JSON.stringify(A.todos), status: document.querySelector('#hexStatus').textContent,
            ids: [...document.querySelectorAll('.hex-cell[data-project-id]')].map(e => e.dataset.projectId), zones: A.hive.zones.map(z => z.id)} }""")
    setup, box = member_setup()
    with open_stage(browser, base, width=1280, setup=setup) as st:
        _wait_gone(st)
        st.page.wait_for_selector(".hex-zone-label.is-deleted")
        after = st.page.evaluate("""() => { const A = window.NexusTableHexApp.getState(); return {
            tree: JSON.stringify(A.tree), todos: JSON.stringify(A.todos), status: document.querySelector('#hexStatus').textContent,
            ids: [...document.querySelectorAll('.hex-cell[data-project-id]')].map(e => e.dataset.projectId), zones: A.hive.zones.map(z => z.id)} }""")
        assert after == before and "2 个分区 · 3 个项目" in after["status"]            # 树、待办、「N 个分区 · M 个项目」、项目格、分区一个没变
        # 选择器、分区规划、拖着排序读的那份分区清单（hive.zones）里没有已删除的；画标签用的另一份里才有
        assert st.page.evaluate("() => window.NexusTableHexApp.getState().hive.drawnZones.map(z => z.id)") == [*after["zones"], "z_gone"]
        gone = st.page.locator(".hex-cell.is-deleted[data-deleted-id]")
        assert sorted(gone.evaluate_all("els => els.map(e => [e.dataset.deletedId, e.dataset.zoneId])")) == [["p_in_gone", "z_gone"], ["p_old", "z_a"]]
        assert st.page.locator(".hex-cell.is-deleted .hd-gone-mark").all_inner_texts() == ["员工已删除", "员工已删除"]
        assert st.page.locator(".hex-cell.is-deleted[data-project-id]").count() == 0   # 不是项目格：计时、拖放、悬停卡都认 data-project-id
        label = st.page.locator(".hex-zone-label.is-deleted")
        assert label.count() == 1 and "没了的分区" in label.inner_text() and "员工已删除" in label.inner_text()
        grey = st.page.locator(GONE_CELL.format("p_old")).evaluate("e => [getComputedStyle(e).opacity, e.style.getPropertyValue('--zone-raw')]")
        assert grey == ["0.6", "var(--line)"]
        _shot(st, "honeycomb-deleted-project-and-zone.png", "#hive")


def test_a_deleted_project_cannot_be_dragged_timed_or_grown_into_a_new_project(browser, base) -> None:  # noqa: F811  四十·5
    setup, box = member_setup()
    with open_stage(browser, base, width=1280, setup=setup) as st:
        _wait_gone(st)
        cell = GONE_CELL.format("p_old")
        x, y = st.center(cell)
        st.page.mouse.move(x, y); st.page.mouse.down(); st.page.clock.run_for(900); st.page.mouse.up(); st.page.clock.run_for(100)
        assert [p for p in st.posts if p[0].startswith("timer") or p[0].startswith("planner")] == []      # 长按没开计时、没建东西
        assert st.page.locator(".hex-cell.is-placeholder, .hex-sprout").count() == 0                       # 已删除的格子不是能长按新建的占位格


def test_a_deleted_task_is_listed_greyed_in_its_live_project_and_acts_on_click(browser, base) -> None:  # noqa: F811  四十·3、4
    setup, box = member_setup()
    with open_stage(browser, base, width=1280, setup=setup) as st:
        _wait_gone(st)
        _open_cell(st, ".hex-cell[data-project-id=p_math]")
        st.page.wait_for_selector(".hex-ruler-slot .hd-gone-task")
        row = st.page.locator(".hex-ruler-slot .hd-gone-task")
        assert row.count() == 1 and row.locator(".hd-gone-name").inner_text() == EVIL and row.locator(".hd-gone-mark").inner_text() == "员工已删除"
        assert st.page.locator(".hex-ruler-slot img").count() == 0
        assert row.locator("button").evaluate_all("els => els.map(e => e.offsetParent !== null)") == [False, False]
        assert st.page.locator(".hex-ruler-slot .pr-row[data-task-id]").evaluate_all("els => els.map(e => e.dataset.taskId)") == ["t_p_math"]   # 活的任务行里没有它
        row.locator(".hd-gone-name").click()
        st.page.wait_for_function("() => document.querySelectorAll('.hd-gone-task .hex-mini').length === 2 && document.querySelector('.hd-gone-task').classList.contains('is-open')")
        assert row.locator(".hd-gone-time").inner_text() == "12-22 09:05"
        assert row.locator("button").all_inner_texts() == ["恢复", "彻底清除"]
        _shot(st, "project-with-deleted-task.png", ".hex-cell.is-expanded")


def test_opening_a_deleted_project_gives_two_actions_and_its_deleted_tasks(browser, base) -> None:  # noqa: F811  四十·3、4
    setup, box = member_setup()
    with open_stage(browser, base, width=1280, setup=setup) as st:
        _wait_gone(st)
        _open_cell(st, GONE_CELL.format("p_old"))
        panel = st.page.locator(".hex-cell.is-expanded .hd-gone-panel")
        assert panel.locator(".hd-gone-head .hd-gone-mark").inner_text() == "员工已删除"
        assert panel.locator(".hd-gone-head .hd-gone-time").inner_text() == "12-23 14:32"
        assert panel.locator(".hd-gone-head button").all_inner_texts() == ["恢复", "彻底清除"]
        assert panel.locator(".hd-gone-list .hd-gone-name").all_inner_texts() == ["旧项目里的任务"]
        assert st.page.locator(".hex-cell.is-expanded .hex-ruler-slot, .hex-cell.is-expanded [data-hex-action]").count() == 0   # 不能改名、建任务
        _shot(st, "deleted-project-opened.png", ".hex-cell.is-expanded")


def test_restore_posts_the_body_rereads_and_the_cell_becomes_a_live_one(browser, base) -> None:  # noqa: F811  四十·4
    setup, box = member_setup()
    with open_stage(browser, base, width=1280, setup=setup) as st:
        _wait_gone(st)
        stub = box["stub"]
        # 桩：恢复之后 views/tree 里也真有了这个项目
        restored_tree = json.loads(json.dumps(st.tree))
        restored_tree["projects"].append({"id": "p_old", "key": "P9", "zoneId": "z_a", "name": "旧项目", "status": "active", "progress": 0,
                                          "progressSource": "computed", "deadline": None, "unclassifiedTaskId": None, "tasks": []})
        _open_cell(st, GONE_CELL.format("p_old"))
        reads = stub.reads("deleted")
        st.tree = restored_tree
        st.page.locator(".hex-cell.is-expanded .hd-gone-head button:has-text('恢复')").click()
        st.page.wait_for_selector(".hex-cell[data-project-id=p_old]")
        assert stub.writes() == [("POST", "planner/deleted/restore", {"objectType": "projects", "objectId": "p_old"})]
        assert stub.reads("deleted") == reads + 1
        assert st.page.locator(GONE_CELL.format("p_old")).count() == 0
        assert st.page.locator(".hex-cell[data-project-id=p_old]").count() == 1


def test_purge_needs_a_confirm_sends_the_body_and_the_cell_is_gone(browser, base) -> None:  # noqa: F811  四十·4
    setup, box = member_setup()
    with open_stage(browser, base, width=1280, setup=setup) as st:
        _wait_gone(st)
        stub = box["stub"]
        answers = [False, True]
        seen: list[str] = []
        st.page.on("dialog", lambda d: (seen.append(d.message), d.accept() if answers.pop(0) else d.dismiss()))
        _open_cell(st, GONE_CELL.format("p_old"))
        button = st.page.locator(".hex-cell.is-expanded .hd-gone-head button:has-text('彻底清除')")
        button.click()
        st.page.wait_for_timeout(200)
        assert stub.writes() == [] and seen == ["彻底清除「旧项目」？\n清除后不能再恢复。"]
        button.click()
        st.page.wait_for_function("() => !document.querySelector('.hex-cell[data-deleted-id=p_old]')")
        assert stub.writes() == [("POST", "planner/deleted/purge", {"objectType": "projects", "objectId": "p_old"})]


def test_a_deleted_zone_has_a_greyed_label_with_the_same_two_actions(browser, base) -> None:  # noqa: F811  四十·2、4
    setup, box = member_setup()
    with open_stage(browser, base, width=1280, setup=setup) as st:
        st.page.wait_for_selector(".hex-zone-label.is-deleted")
        label = st.page.locator(".hex-zone-label.is-deleted")
        assert label.locator("button").evaluate_all("els => els.map(e => e.offsetParent !== null)") == [False, False]
        label.locator(".hd-gone-name").click()
        st.page.wait_for_function("() => document.querySelector('.hex-zone-label.is-deleted').classList.contains('is-open')")
        assert label.locator("button").all_inner_texts() == ["恢复", "彻底清除"] and label.locator(".hd-gone-time").inner_text() == "12-21 17:00"
        _shot(st, "deleted-zone.png", ".hex-zone-label.is-deleted")
        _shot(st, "honeycomb-deleted-zone-opened.png", "#hive")
        st.page.once("dialog", lambda d: d.accept())
        label.locator("button:has-text('彻底清除')").click()
        st.page.wait_for_selector(".hex-zone-label.is-deleted", state="detached")
        assert box["stub"].writes() == [("POST", "planner/deleted/purge", {"objectType": "zones", "objectId": "z_gone"})]
        assert st.page.locator(".hex-cell.is-deleted[data-deleted-id=p_in_gone]").count() == 0


def test_a_server_error_is_shown_as_text_next_to_the_action(browser, base) -> None:  # noqa: F811  四十·4
    setup, box = member_setup(write_status=409)
    with open_stage(browser, base, width=1280, setup=setup) as st:
        _wait_gone(st)
        _open_cell(st, GONE_CELL.format("p_old"))
        st.page.locator(".hex-cell.is-expanded .hd-gone-head button:has-text('恢复')").click()
        st.page.wait_for_selector(".hex-cell.is-expanded .hd-gone-head .hd-gone-err:not([hidden])")
        assert st.page.locator(".hex-cell.is-expanded .hd-gone-head .hd-gone-err").inner_text() == "上级项目已被清除，恢复不了 <b>x</b>"
        assert st.page.locator(".hex-cell.is-expanded .hd-gone-head .hd-gone-err b").count() == 0
        assert st.page.locator(".hex-cell.is-expanded .hd-gone-head button:disabled").count() == 0


def test_names_with_markup_stay_inert_in_cells_lists_and_labels(browser, base) -> None:  # noqa: F811  四十
    items = [dict(d) for d in DELETED]
    items[0] = {**items[0], "name": EVIL}
    items[2] = {**items[2], "name": EVIL}
    setup, box = member_setup(deleted=items)
    with open_stage(browser, base, width=1280, setup=setup) as st:
        dialogs: list[str] = []
        st.page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        _wait_gone(st)
        _open_cell(st, ".hex-cell[data-project-id=p_math]")
        st.page.wait_for_selector(".hd-gone-task")
        st.page.wait_for_timeout(200)
        assert st.page.locator("#hive img").count() == 0
        assert EVIL in st.page.locator(".hex-zone-label.is-deleted").inner_text()
        assert dialogs == []
