"""v2.72：管理员一处看全所有员工待批准的私人文件夹（跨租户，只在管理端口）。"""

from __future__ import annotations

import pytest

from _private_folders_common import A, ADMIN, B, PATH, URL, allow, ask, decide, listing

TEAM = "/api/core/team/private-folders"
C = {"X-Nexus-Tenant": "ch_cccc"}
_BODY = {"user": "ch_aaaa", "id": "x", "decision": "approved"}


def _db():
    from app.repo import get_db  # noqa: PLC0415

    return get_db()


def _team(client, tenant=None):
    resp = client.get(TEAM, headers={**ADMIN, **(tenant or {})})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _decide(client, user, folder_id, decision="approved", expect=200):
    resp = client.post(f"{TEAM}/decision", json={"user": user, "id": folder_id, "decision": decision}, headers=ADMIN)
    assert resp.status_code == expect, resp.text
    return resp.json()


# ───────────────────────────── 只在管理端口

_ODD = [{}, {"X-Nexus-Port": "employee"}, {"X-Nexus-Port": "Admin"}, {"X-Nexus-Port": "anything"}]


@pytest.mark.parametrize("headers", _ODD)
def test_both_are_403_off_the_admin_port(client, headers):
    assert client.get(TEAM, headers=headers).status_code == 403
    assert client.post(f"{TEAM}/decision", json=_BODY, headers=headers).status_code == 403


def test_duplicated_port_headers_are_403(client):
    for pair in ([("X-Nexus-Port", "admin"), ("X-Nexus-Port", "admin")], [("X-Nexus-Port", "admin"), ("X-Nexus-Port", "employee")]):
        assert client.get(TEAM, headers=pair).status_code == 403
        assert client.post(f"{TEAM}/decision", json=_BODY, headers=pair).status_code == 403


def test_403_comes_before_body_validation(client):
    for headers in ({}, {"X-Nexus-Port": "employee"}):
        assert client.post(f"{TEAM}/decision", json={"nonsense": 1}, headers=headers).status_code == 403
        assert client.post(f"{TEAM}/decision", json={**_BODY, "decision": "bogus"}, headers=headers).status_code == 403


# ───────────────────────────── 清单

def test_lists_only_pending_of_tenants_with_the_switch_on_oldest_first(client):
    allow(client, A)
    allow(client, B)
    first = ask(client, "/home/a/one", "m1", A)
    second = ask(client, "/home/b/two", "m1", B)
    third = ask(client, "/home/a/three", "m2", A)
    approved_one = ask(client, "/home/a/four", "m3", A)
    decide(client, approved_one["id"], "approved", A)
    allow(client, C)
    ask(client, "/home/c/off", "m1", C)
    allow(client, C, False)  # 开关关了：它的申请不列
    out = _team(client, C)  # 带哪个租户头都一样
    assert [(i["user"], i["id"]) for i in out["items"]] == [("ch_aaaa", first["id"]), ("ch_bbbb", second["id"]), ("ch_aaaa", third["id"])]
    assert out["total"] == 3
    assert out["items"][0] == {"user": "ch_aaaa", "id": first["id"], "path": "/home/a/one", "clientKey": "m1", "requestedAt": first["requestedAt"]}


def test_withdrawn_and_rejected_are_not_listed(client):
    allow(client, A)
    f = ask(client, "/home/a/x", "m1", A)
    decide(client, f["id"], "rejected", A)
    assert _team(client) == {"total": 0, "items": []}


def test_the_list_is_capped_at_500_but_total_counts_all(client):
    allow(client, A)
    docs = [{"user": "ch_aaaa", "id": f"{i:032x}", "path": f"/p/{i}", "clientKey": "m", "status": "pending",
             "requestedAt": f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}+00:00", "decidedAt": None} for i in range(501)]
    _db()["agent_private_folders"].insert_many(docs)
    out = _team(client)
    assert out["total"] == 501 and len(out["items"]) == 500 and out["items"][0]["path"] == "/p/0"


# ───────────────────────────── 决定

def test_decision_is_made_in_the_named_tenant_only(client):
    allow(client, A)
    allow(client, B)
    fa = ask(client, PATH, "m1", A)
    fb = ask(client, PATH, "m1", B)
    out = _decide(client, "ch_aaaa", fa["id"])
    assert out["user"] == "ch_aaaa" and out["status"] == "approved" and out["decidedAt"] and out["id"] == fa["id"]
    assert listing(client, A)["folders"][0]["status"] == "approved"
    assert listing(client, B)["folders"][0]["status"] == "pending" and fb["status"] == "pending"
    assert [i["user"] for i in _team(client)["items"]] == ["ch_bbbb"]
    _decide(client, "ch_bbbb", fb["id"], "rejected")
    assert listing(client, B)["folders"][0]["status"] == "rejected"
    assert _decide(client, "ch_aaaa", fa["id"])["status"] == "approved"  # 同一个决定再来一次结果相同


def test_the_wrong_tenant_for_an_id_is_404_and_changes_nothing(client):
    allow(client, A)
    allow(client, B)
    fa = ask(client, PATH, "m1", A)
    _decide(client, "ch_bbbb", fa["id"], expect=404)
    _decide(client, "ch_aaaa", "nope", expect=404)
    _decide(client, "ch_nobody", fa["id"], expect=404)
    assert listing(client, A)["folders"][0]["status"] == "pending"


def test_withdrawn_is_409(client):
    allow(client, A)
    fa = ask(client, PATH, "m1", A)
    client.post(f"{URL}/withdraw", json={"id": fa["id"]}, headers=A)
    _decide(client, "ch_aaaa", fa["id"], expect=409)


def test_extra_missing_and_malformed_fields_are_422(client):
    allow(client, A)
    fa = ask(client, PATH, "m1", A)
    for body in ({**_BODY, "id": fa["id"], "extra": 1}, {"id": fa["id"], "decision": "approved"},
                 {"user": "bad user!", "id": fa["id"], "decision": "approved"}, {"user": "", "id": fa["id"], "decision": "approved"},
                 {"user": "ch_aaaa", "id": fa["id"], "decision": "withdrawn"}):
        assert client.post(f"{TEAM}/decision", json=body, headers=ADMIN).status_code == 422, body


def test_after_approval_the_employee_sees_approved_and_can_report_private_usage(client):
    allow(client, A)
    fa = ask(client, PATH, "m1", A)
    _decide(client, "ch_aaaa", fa["id"])
    assert listing(client, A)["folders"][0]["status"] == "approved"
    from datetime import datetime, timezone  # noqa: PLC0415

    body = {"date": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "clientKey": "m1",
            "tokens": {"input": 5, "cachedInput": 0, "output": 0, "reasoningOutput": 0}}
    assert client.post("/api/core/agents/private-usage", json=body, headers=A).status_code == 200


def test_a_failed_decision_leaves_the_requests_own_tenant_in_place(client):
    """跨到别的租户里做决定，抛了错也要回到原来的租户：不然同一个请求后面的代码就落在别人名下。"""
    from app import scope, tenant  # noqa: PLC0415
    from app.modules.planner.errors import NotFoundError  # noqa: PLC0415
    from app.modules.private_folders import service  # noqa: PLC0415

    port = scope._current.set(scope.Caller(None, False, False, True, False))  # noqa: SLF001 —— 管理端口
    here = tenant._current.set("ch_admin")  # noqa: SLF001
    try:
        with pytest.raises(NotFoundError):
            service.decide_in_tenant("ch_someone", "0" * 8, "approved")
        assert tenant.current() == "ch_admin"
    finally:
        tenant._current.reset(here)  # noqa: SLF001
        scope._current.reset(port)  # noqa: SLF001
