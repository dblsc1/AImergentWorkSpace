"""管理员看着员工的蜂巢时，页面不摆会被拒的两个新建入口（hive.stage.v1「四十一」）；管理员能做的（导入数据、三张设置卡、私人文件夹）照常。普通用户与员工端口一点不变。"""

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
ADMIN_MAY_WRITE_CARDS = ["permissions", "private-folders"]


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


def test_viewing_hides_the_two_create_entry_points_and_leaves_what_the_admin_may_do(browser, base) -> None:  # noqa: F811  四十一
    with open_stage(browser, base, width=1600, setup=_setup(True)) as st:
        st.page.wait_for_function("() => document.body.classList.contains('is-viewing')")
        assert not st.page.locator("#newZone").is_visible()
        assert st.page.locator("#importData").is_visible()       # 导入数据只在管理端口做（v2.67）：管理员看着成员时要用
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
        for card in ADMIN_MAY_WRITE_CARDS:                         # 三张设置卡改的是成员的设置（auth.gate v1.7），私人文件夹卡是管理员自己的
            flags = _controls(st, card)
            assert flags and not any(flags), (card, flags)


def test_ordinary_user_and_employee_port_see_everything_as_before(browser, base) -> None:  # noqa: F811  四十一
    for viewing, port in ((False, "admin"), (False, None), (False, "employee")):
        with open_stage(browser, base, width=1600, setup=_setup(viewing, port)) as st:
            st.page.wait_for_timeout(400)
            assert not st.page.evaluate("() => document.body.classList.contains('is-viewing')")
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
            assert not any(_controls(st, "permissions"))


def test_a_403_without_detail_reads_cannot_edit_only_while_viewing(browser, base) -> None:  # noqa: F811  四十一
    for viewing, want in ((True, "正在看别人的蜂巢，不能改"), (False, "请求失败（HTTP 403）")):
        with open_stage(browser, base, width=1280, setup=_setup(viewing)) as st:
            st.replies["planner/zones"] = (403, {})
            if viewing:
                st.page.wait_for_function("() => document.body.classList.contains('is-viewing')")
            result = st.page.evaluate("() => window.NexusTableData.createZone('x')")
            assert result["ok"] is False and result["message"] == want
