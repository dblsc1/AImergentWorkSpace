"""管理员看着员工的蜂巢时，页面不摆会被拒的写入口、固定一行「正在看 X 的蜂巢，只能看」（hive.stage.v1「四十一」）。普通用户与员工端口一点不变。"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from test_hive_member_deletes import member_setup
from test_hive_settings_card import FolderStub, _open_settings
from test_hive_stage import base, browser, open_stage  # noqa: F401

SHOTS = os.environ.get("DELETED_IN_PLACE_SHOTS", "")
LOCKED_CARDS = ["permissions", "tiers", "detector"]


def _setup(viewing: bool, port: str | None = "admin") -> Any:
    inner, box = member_setup(viewing=viewing)

    def setup(st: Any) -> None:
        inner(st)
        me = {"ok": True, "user": {"id": "u1", "name": "管理员"}, **({"port": port} if port else {}), **({"viewing": {"id": "u2", "name": "小王"}} if viewing else {})}
        st.page.route(re.compile(r".*/api/auth/me$"), lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(me)))
        box["folders"] = FolderStub(st.page)
    setup.box = box   # type: ignore[attr-defined]
    return setup


def _controls(st: Any, card: str) -> list[bool]:
    return st.page.locator(f'[data-card="{card}"] input, [data-card="{card}"] select, [data-card="{card}"] textarea, [data-card="{card}"] button').evaluate_all("els => els.map(e => e.matches(':disabled'))")


def test_viewing_hides_the_write_entry_points_shows_the_line_and_disables_the_write_cards(browser, base) -> None:  # noqa: F811  四十一
    with open_stage(browser, base, width=1600, setup=_setup(True)) as st:
        st.page.wait_for_function("() => document.body.classList.contains('is-viewing')")
        assert st.page.locator("#viewingLine").inner_text() == "正在看 小王 的蜂巢，只能看"
        assert not st.page.locator("#newZone").is_visible() and not st.page.locator("#importData").is_visible()
        assert st.page.locator("#exportData").is_visible() and st.page.locator("#refreshTree").is_visible()
        st.page.locator(".hex-cell[data-project-id=p_math]").click()
        st.page.wait_for_selector(".hex-cell.is-expanded .pr-row")
        assert st.page.locator(".pr-newslot").count() == 1 and not st.page.locator(".pr-newslot").is_visible()
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            st.page.screenshot(path=str(Path(SHOTS) / "viewing-top-line.png"), clip={"x": 0, "y": 0, "width": 1600, "height": 200})
        st.page.keyboard.press("Escape")
        st.page.clock.run_for(100)
        _open_settings(st, viewing={"id": "u2", "name": "小王"})
        st.page.wait_for_selector('[data-card="private-folders"]:not([hidden])')
        st.page.wait_for_selector('[data-card="permissions"] .hs-lock')
        for card in LOCKED_CARDS:
            flags = _controls(st, card)
            assert flags and all(flags), (card, flags)           # 禁用，不是藏
            assert st.page.locator(f'[data-card="{card}"]').is_visible()
        folders = _controls(st, "private-folders")
        assert folders and not any(folders)                      # 管理员自己的：开关、批准、拒绝照常可点


def test_ordinary_user_and_employee_port_see_everything_as_before(browser, base) -> None:  # noqa: F811  四十一
    for viewing, port in ((False, "admin"), (False, None), (False, "employee")):
        with open_stage(browser, base, width=1600, setup=_setup(viewing, port)) as st:
            st.page.wait_for_timeout(400)
            assert not st.page.evaluate("() => document.body.classList.contains('is-viewing')")
            assert st.page.locator("#viewingLine").evaluate("e => e.hidden && e.textContent === ''")
            assert st.page.locator("#newZone").is_visible()
            if port != "employee":
                assert st.page.locator("#importData").is_visible()
            st.page.locator(".hex-cell[data-project-id=p_math]").click()
            st.page.wait_for_selector(".hex-cell.is-expanded .pr-row")
            assert st.page.locator(".pr-newslot").is_visible()
            st.page.keyboard.press("Escape")
            st.page.clock.run_for(100)
            _open_settings(st)
            st.page.wait_for_selector('[data-card="permissions"]:not([hidden])')
            assert st.page.locator(".hs-lock").count() == 0 and not any(_controls(st, "permissions"))


def test_a_403_without_detail_reads_cannot_edit_only_while_viewing(browser, base) -> None:  # noqa: F811  四十一
    for viewing, want in ((True, "正在看别人的蜂巢，不能改"), (False, "请求失败（HTTP 403）")):
        with open_stage(browser, base, width=1280, setup=_setup(viewing)) as st:
            st.replies["planner/zones"] = (403, {})
            if viewing:
                st.page.wait_for_function("() => document.body.classList.contains('is-viewing')")
            result = st.page.evaluate("() => window.NexusTableData.createZone('x')")
            assert result["ok"] is False and result["message"] == want
