"""私人文件夹清单（契约 v2.66）：管理端口 / 员工一边、租户、范围、并发、导出与恢复。"""

from __future__ import annotations

import pytest

from _private_folders_common import (
    A, ADMIN, ANON, B, PATH, READ, REPORT, URL, WRITE, allow, approved, ask, decide, listing, withdraw,
)


# ---------------------------------------------------------------- 管理端口 / 员工一边


def test_admin_port_rules_both_sides(client):
    allow(client)
    folder = ask(client)
    body = {"path": "/q", "clientKey": "m1"}
    for headers in (A, {**A, **ADMIN}):
        assert client.get(URL, headers=headers).status_code == 200  # 读两边都行
    # 管理端口不能替员工申请 / 撤回
    assert client.post(URL, json=body, headers={**A, **ADMIN}).status_code == 403
    assert client.post(f"{URL}/withdraw", json={"id": folder["id"]}, headers={**A, **ADMIN}).status_code == 403
    # 员工一边不能批准 / 开关
    assert client.post(f"{URL}/decision", json={"id": folder["id"], "decision": "approved"}, headers=A).status_code == 403
    assert client.put(f"{URL}/allowed", json={"allowed": False}, headers=A).status_code == 403
    assert client.put(f"{URL}/allowed", json={"allowed": False}).status_code == 403  # 没有任何头也一样
    assert listing(client)["allowed"] is True
    assert listing(client)["folders"][0]["status"] == "pending"


def _hdr(*pairs):
    return [("X-Nexus-Tenant", "ch_aaaa"), *pairs]


@pytest.mark.parametrize("pairs", [
    [("X-Nexus-Port", "Admin")], [("X-Nexus-Port", "ADMIN")], [("X-Nexus-Port", "admin, admin")],
    [("X-Nexus-Port", "admin,")], [("X-Nexus-Port", "user")], [("X-Nexus-Port", "")], [("X-Nexus-Port", "administrator")],
    [("X-Nexus-Port", "admin"), ("X-Nexus-Port", "admin")],
    [("X-Nexus-Port", "admin"), ("X-Nexus-Port", "user")], [("X-Nexus-Port", "user"), ("X-Nexus-Port", "admin")],
    [("X-Nexus-Port", b"admin\xa0")],
])
def test_header_variants_that_are_not_admin(client, pairs):
    allow(client)
    folder = ask(client)
    assert client.post(f"{URL}/decision", json={"id": folder["id"], "decision": "approved"}, headers=_hdr(*pairs)).status_code == 403
    assert client.put(f"{URL}/allowed", json={"allowed": False}, headers=_hdr(*pairs)).status_code == 403
    # 不是管理端口 = 员工一边：能申请与撤回
    assert client.post(URL, json={"path": "/q", "clientKey": "m1"}, headers=_hdr(*pairs)).status_code == 201
    assert client.post(f"{URL}/withdraw", json={"id": folder["id"]}, headers=_hdr(*pairs)).status_code == 200
    assert listing(client)["allowed"] is True


@pytest.mark.parametrize("value", ["admin", " admin ", "\tadmin"])
def test_header_variants_that_are_admin(client, value):
    allow(client)
    folder = ask(client)
    resp = client.post(f"{URL}/decision", json={"id": folder["id"], "decision": "approved"}, headers=_hdr(("X-Nexus-Port", value)))
    assert resp.status_code == 200, resp.text
    assert client.post(URL, json={"path": "/q", "clientKey": "m1"}, headers=_hdr(("X-Nexus-Port", value))).status_code == 403


def test_admin_rules_are_checked_before_the_folder_exists(client):
    assert client.post(f"{URL}/decision", json={"id": "nope", "decision": "approved"}, headers=A).status_code == 403
    assert client.post(f"{URL}/withdraw", json={"id": "nope"}, headers={**A, **ADMIN}).status_code == 403


# ---------------------------------------------------------------- 租户


def test_tenants_are_isolated(client):
    folder = approved(client, tenant=A)
    assert listing(client, B) == {"allowed": False, "folders": []}
    ask(client, tenant=B, expect=403)  # B 没开关
    allow(client, B)
    mine = ask(client, tenant=B)  # 同路径同 clientKey 在 B 是另一项
    assert mine["id"] != folder["id"]
    assert listing(client, B)["folders"] == [mine]
    decide(client, folder["id"], "rejected", tenant=B, expect=404)
    withdraw(client, folder["id"], tenant=B, expect=404)
    assert listing(client, A)["folders"] == [folder]
    allow(client, B, False)
    assert listing(client, A)["allowed"] is True
    assert client.get(URL).json() == {"allowed": False, "folders": []}  # 没头 = u_local，看不到别人的


# ---------------------------------------------------------------- 范围


def test_scope_matrix(client):
    allow(client)
    folder = ask(client)
    for headers in (WRITE, {"X-Nexus-Scope": "write"}):
        assert client.get(URL, headers=headers).status_code == 200
    for headers in (READ, {"X-Nexus-Scope": "read"}, {**READ, **ADMIN}):
        assert client.get(URL, headers=headers).status_code == 200
    writes = [
        ("post", URL, {"path": "/z", "clientKey": "m"}), ("post", f"{URL}/withdraw", {"id": folder["id"]}),
        ("post", f"{URL}/decision", {"id": folder["id"], "decision": "approved"}), ("put", f"{URL}/allowed", {"allowed": False}),
    ]
    for headers in (READ, REPORT, ANON, {**READ, **ADMIN}, {**REPORT, **ADMIN}, {**ANON, **ADMIN}):
        for method, url, body in writes:
            assert getattr(client, method)(url, json=body, headers=headers).status_code == 403, (headers, url)
    for headers in (REPORT, ANON, {**ANON, **ADMIN}):
        assert client.get(URL, headers=headers).status_code == 403
    assert listing(client)["allowed"] is True and listing(client)["folders"][0]["status"] == "pending"


def test_write_scope_with_admin_port_can_decide(client):
    allow(client)
    folder = ask(client)
    resp = client.post(f"{URL}/decision", json={"id": folder["id"], "decision": "approved"}, headers={**A, **WRITE, **ADMIN})
    assert resp.status_code == 200


# ---------------------------------------------------------------- 并发与存储


def test_two_simultaneous_identical_requests_end_as_one_entry(client):
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    allow(client)

    def one(_):
        return client.post(URL, json={"path": PATH, "clientKey": "m1"}, headers=A)

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(one, range(8)))
    assert sorted({r.status_code for r in results}) in ([200, 201], [201])
    assert sum(r.status_code == 201 for r in results) == 1
    assert len({r.json()["id"] for r in results}) == 1
    assert len(listing(client)["folders"]) == 1


def test_stored_documents_have_only_the_documented_fields(client):
    from app.repo import get_db  # noqa: PLC0415

    approved(client)
    folders = list(get_db()["agent_private_folders"].find({}, {"_id": 0}))
    switches = list(get_db()["agent_private_folder_switches"].find({}, {"_id": 0}))
    assert [set(d) for d in folders] == [{"user", "id", "path", "clientKey", "status", "requestedAt", "decidedAt"}]
    assert [set(d) for d in switches] == [{"user", "allowed", "changedAt"}]


# ---------------------------------------------------------------- 导出 / 恢复


def test_export_wipe_restore_keeps_switch_folders_and_usage(client):
    from app.repo import get_db  # noqa: PLC0415

    folder = approved(client)
    ask(client, "/second", "m2")
    from datetime import datetime, timezone  # noqa: PLC0415

    day = datetime.now(timezone.utc).date().isoformat()
    usage = client.post("/api/core/agents/private-usage",
                        json={"date": day, "clientKey": "m1", "tokens": {"input": 7, "cachedInput": 1, "output": 3, "reasoningOutput": 0}},
                        headers=A)
    assert usage.status_code == 200, usage.text
    snapshot = client.get("/api/core/export", headers=A).json()
    assert snapshot["privateFolderSwitch"]["allowed"] is True
    assert [f["id"] for f in snapshot["privateFolders"]][0] == folder["id"] and len(snapshot["privateFolders"]) == 2
    assert snapshot["privateUsage"] == [{"date": day, "clientKey": "m1", "input": 7, "cachedInput": 1, "output": 3, "reasoningOutput": 0}]
    for name in ("agent_private_usage", "agent_private_folders", "agent_private_folder_switches"):
        get_db()[name].delete_many({})
    assert listing(client)["folders"] == []
    dry = client.post("/api/core/restore", json=snapshot, params={"dryRun": "true"}, headers={**A, **ADMIN})
    assert dry.status_code == 200, dry.text
    done = client.post("/api/core/restore", json=snapshot, params={"dryRun": "false", "checksum": dry.json()["checksum"]}, headers={**A, **ADMIN})
    assert done.status_code == 200, done.text
    again = client.get("/api/core/export", headers=A).json()
    assert {k: again[k] for k in ("privateFolderSwitch", "privateFolders", "privateUsage")} == \
        {k: snapshot[k] for k in ("privateFolderSwitch", "privateFolders", "privateUsage")}
    assert listing(client)["allowed"] is True
    assert client.get("/api/core/export", headers=B).json().get("privateFolders") is None


@pytest.mark.parametrize("patch", [
    {"privateFolderSwitch": {"allowed": "yes", "changedAt": "2026-01-01T00:00:00+00:00"}},
    {"privateFolderSwitch": {"allowed": True}},
    {"privateFolders": [{"id": "x", "path": "rel", "clientKey": "m", "status": "pending", "requestedAt": "2026-01-01T00:00:00+00:00", "decidedAt": None}]},
    {"privateFolders": [{"id": "x", "path": "/a/", "clientKey": "m", "status": "pending", "requestedAt": "2026-01-01T00:00:00+00:00", "decidedAt": None}]},
    {"privateFolders": [{"id": "x", "path": "/a", "clientKey": "m", "status": "weird", "requestedAt": "2026-01-01T00:00:00+00:00", "decidedAt": None}]},
    {"privateUsage": [{"date": "2026-01-01", "clientKey": "m", "input": -1, "cachedInput": 0, "output": 0, "reasoningOutput": 0}]},
    {"privateUsage": [{"date": "2026-1-1", "clientKey": "m", "input": 1, "cachedInput": 0, "output": 0, "reasoningOutput": 0}]},
])
def test_restore_rejects_a_bad_private_section_and_writes_nothing(client, patch):
    from app.repo import get_db  # noqa: PLC0415

    snapshot = {**client.get("/api/core/export").json(), **patch}
    resp = client.post("/api/core/restore", json=snapshot, params={"dryRun": "true"})
    assert resp.status_code == 400, resp.text
    assert get_db()["agent_private_folders"].count_documents({}) == 0


def test_side_check_wins_over_body_validation(client):
    """从错的一边试探：体再歪也是 403，不泄漏体的格式。"""
    allow(client)
    admin = {**A, **ADMIN}
    for url, method, headers in [(URL, "post", admin), (f"{URL}/withdraw", "post", admin),
                                 (f"{URL}/decision", "post", A), (f"{URL}/allowed", "put", A),
                                 ("/api/core/agents/private-usage", "post", admin)]:
        for body in ({}, {"x": 1}, {"id": 5}, {"allowed": "x", "path": None}):
            assert getattr(client, method)(url, json=body, headers=headers).status_code == 403, (url, body)
    assert client.post(URL, json={}, headers=A).status_code == 422  # 对的一边仍然是 422
