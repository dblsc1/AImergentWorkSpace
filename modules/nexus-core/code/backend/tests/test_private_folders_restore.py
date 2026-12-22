"""快照恢复里的私人文件夹：批准只有管理端口给得了；员工一边恢复不能给自己批准（契约 v2.66）。"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from _private_folders_common import A, ADMIN, URL, allow, ask, listing

RESTORE = "/api/core/restore"
USAGE = "/api/core/agents/private-usage"
NOW = "2026-01-01T00:00:00+00:00"
DAY = datetime.now(timezone.utc).date().isoformat()


def _row(i, status, decided=NOW):
    return {"id": f"f{i}", "path": f"/home/a/p{i}", "clientKey": "m1", "status": status,
            "requestedAt": NOW, "decidedAt": decided if status != "pending" else None}


def _snapshot(client, **extra):
    base = client.get("/api/core/export").json()
    return {**base, "privateFolderSwitch": {"allowed": True, "changedAt": NOW},
            "privateFolders": [_row(1, "approved"), _row(2, "rejected"), _row(3, "pending"), _row(4, "withdrawn")],
            "privateUsage": [{"date": DAY, "clientKey": "m1", "input": 9, "cachedInput": 0, "output": 0, "reasoningOutput": 0}],
            **extra}


def _apply(client, snap, headers, dry=False):
    dry_run = client.post(RESTORE, json=snap, params={"dryRun": "true"}, headers=headers)
    if dry:
        return dry_run
    assert dry_run.status_code == 200, dry_run.text
    return client.post(RESTORE, json=snap, params={"dryRun": "false", "checksum": dry_run.json()["checksum"]}, headers=headers)


def _usage_tokens(client):
    return client.get(USAGE, headers=A).json()["tokens"]["input"]


def test_employee_restore_cannot_approve_anything(client):
    done = _apply(client, _snapshot(client), A)
    assert done.status_code == 200, done.text
    got = listing(client)
    assert got["allowed"] is False  # 开关不恢复
    assert {f["id"]: (f["status"], f["decidedAt"]) for f in got["folders"]} == {
        "f1": ("pending", None), "f2": ("pending", None), "f3": ("pending", None), "f4": ("withdrawn", NOW)}
    body = {"date": DAY, "clientKey": "m1", "tokens": {"input": 1, "cachedInput": 0, "output": 0, "reasoningOutput": 0}}
    assert client.post(USAGE, json=body, headers=A).status_code == 403
    assert _usage_tokens(client) == 0  # 用量不收


def test_employee_restore_then_still_needs_the_admin(client):
    _apply(client, _snapshot(client), A)
    assert client.post(f"{URL}/decision", json={"id": "f1", "decision": "approved"}, headers=A).status_code == 403
    client.put(f"{URL}/allowed", json={"allowed": True}, headers={**A, **ADMIN})
    assert client.post(f"{URL}/decision", json={"id": "f1", "decision": "approved"}, headers={**A, **ADMIN}).status_code == 200
    body = {"date": DAY, "clientKey": "m1"}
    assert client.post(USAGE, json=body, headers=A).status_code == 200


def test_admin_port_restore_is_as_in_the_snapshot(client):
    done = _apply(client, _snapshot(client), {**A, **ADMIN})
    assert done.status_code == 200, done.text
    got = listing(client)
    assert got["allowed"] is True
    assert {f["id"]: f["status"] for f in got["folders"]} == {"f1": "approved", "f2": "rejected", "f3": "pending", "f4": "withdrawn"}
    assert _usage_tokens(client) == 9


def test_dry_run_is_the_same_for_both_sides_and_writes_nothing(client):
    for headers in (A, {**A, **ADMIN}):
        assert _apply(client, _snapshot(client), headers, dry=True).status_code == 200
    assert listing(client) == {"allowed": False, "folders": []}


def test_restore_over_existing_private_data_is_refused_and_untouched(client):
    allow(client)
    mine = ask(client)
    for headers in (A, {**A, **ADMIN}):
        resp = _apply(client, _snapshot(client), headers, dry=True)
        assert resp.status_code == 409, resp.text
    assert listing(client) == {"allowed": True, "folders": [mine]}


def test_restore_over_only_a_switch_or_only_usage_is_refused(client):
    client.put(f"{URL}/allowed", json={"allowed": False}, headers={**A, **ADMIN})
    assert _apply(client, _snapshot(client), A, dry=True).status_code == 409


@pytest.mark.parametrize("change", [
    {"privateFolders": [{k: v for k, v in _row(1, "approved").items() if k != "status"}]},   # 没有 status
    {"privateFolders": [{**_row(1, "approved"), "status": ["approved"]}]},
    {"privateFolders": [{**_row(1, "approved"), "id": "f" * 65}]},
    {"privateFolders": [{**_row(1, "approved"), "id": "not-hex"}]},
    {"privateFolders": [{**_row(1, "approved"), "path": "/home/a/p1\u200b"}]},
    {"privateFolders": [{**_row(1, "approved"), "path": "/home/a/p1 "}]},
    {"privateUsage": [{"date": DAY, "clientKey": "m1", "input": 2**70, "cachedInput": 0, "output": 0, "reasoningOutput": 0}]},
    {"privateUsage": [{"date": DAY, "clientKey": "m1", "input": 10**15 + 1, "cachedInput": 0, "output": 0, "reasoningOutput": 0}]},
])
def test_bad_private_rows_are_400_on_both_sides_and_nothing_is_written(client, change):
    """审核 2026-12-23：这些以前要到最后写库那一步才炸成 500（前面的已经写了一半）。"""
    snap = _snapshot(client, **change)
    for headers in (A, {**A, **ADMIN}):
        assert _apply(client, snap, headers, dry=True).status_code == 400
        real = client.post(RESTORE, json=snap, params={"dryRun": "false", "checksum": "x"}, headers=headers)
        assert real.status_code == 400, real.text
    assert listing(client) == {"allowed": False, "folders": []} and _usage_tokens(client) == 0
