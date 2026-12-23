"""v2.69：审计带上改之前的值（``before``）；批准和不要也留一条。"""

from __future__ import annotations

from _member_deletes_common import A, B, PLANNER, audit_rows, db, mk, tree
from test_activity_reports import REPORTS, _extra_task, _ids, _submit, _world_ids

AUDIT = f"{PLANNER}/audit"
PROPOSALS = "/api/core/activity/proposals"


def _entries(client, **params):
    return client.get(AUDIT, params=params).json()["items"]


# ───────────────────────────── before

def test_update_before_holds_the_old_value_of_every_changed_key(client):
    zone, project, (task,) = tree(client)
    other = mk(client, "projects", None, zoneId=zone["id"], name="另一个项目")
    assert client.patch(f"{PLANNER}/tasks/{task['id']}", json={"name": "新名字", "projectId": other["id"]}).status_code == 200
    (entry,) = _entries(client, objectId=task["id"], outcome="applied")[:1]
    assert entry["op"] == "update"
    assert entry["changes"] == {"name": "新名字", "projectId": other["id"]}
    assert entry["before"] == {"name": task["name"], "projectId": project["id"]}


def test_update_before_is_truncated_like_changes(client):
    zone, _, _ = tree(client)
    long_name = "长" * 300
    client.patch(f"{PLANNER}/zones/{zone['id']}", json={"name": long_name})
    client.patch(f"{PLANNER}/zones/{zone['id']}", json={"name": "短"})
    assert _entries(client, objectId=zone["id"])[0]["before"] == {"name": "长" * 200 + "…"}


def test_delete_before_is_the_name_and_the_parent(client):
    zone, project, (task,) = tree(client)
    client.delete(f"{PLANNER}/tasks/{task['id']}")
    client.delete(f"{PLANNER}/projects/{project['id']}")
    client.delete(f"{PLANNER}/zones/{zone['id']}")
    assert _entries(client, objectId=task["id"])[0]["before"] == {"name": task["name"], "projectId": project["id"]}
    assert _entries(client, objectId=project["id"])[0]["before"] == {"name": project["name"], "zoneId": zone["id"]}
    assert _entries(client, objectId=zone["id"])[0]["before"] == {"name": zone["name"]}


def test_create_denied_and_missing_object_have_empty_before(client):
    _, _, (task,) = tree(client)
    assert _entries(client, objectId=task["id"])[0]["op"] == "create" and _entries(client, objectId=task["id"])[0]["before"] == {}
    assert client.delete(f"{PLANNER}/tasks/{task['id']}", params={"actor": "ai"}).status_code == 403  # 被设防拒掉
    denied = _entries(client, outcome="denied")[0]
    assert denied["before"] == {} and db()["tasks"].count_documents({}) == 1
    assert client.patch(f"{PLANNER}/tasks/t_nope", json={"name": "x"}).status_code == 404
    assert _entries(client, objectId="t_nope")[0]["before"] == {}


def test_rows_written_before_v2_69_read_back_with_empty_before(client):
    db()["planner_audit"].insert_one({
        "user": "u_local", "auditId": "aud_old", "seq": 1, "at": "2026-01-01T00:00:00+00:00", "actor": "human",
        "source": "unverified", "op": "update", "objectType": "tasks", "objectId": "t_old", "highRisk": False,
        "outcome": "applied", "changes": {"name": "x"}, "reason": None})
    (entry,) = _entries(client)
    assert entry["auditId"] == "aud_old" and entry["before"] == {}


# ───────────────────────────── 提议的批准和不要

def _project_proposal(client, zone_id, name="提议的项目"):
    return client.post(f"{PROPOSALS}/projects", json={"zoneId": zone_id, "name": name}).json()


def _decisions(op):
    return audit_rows(op=op)


def test_approving_a_proposal_leaves_exactly_one_row_of_the_contract_shape(client):
    zone, _, _ = tree(client)
    prop = _project_proposal(client, zone["id"])
    assert client.post(f"{PROPOSALS}/{prop['id']}/approve").status_code == 200
    (row,) = _decisions("approve")
    assert {k: row[k] for k in ("op", "objectType", "objectId", "actor", "highRisk", "outcome", "changes", "before", "reason")} == {
        "op": "approve", "objectType": "proposals", "objectId": prop["id"], "actor": "human", "highRisk": False,
        "outcome": "applied", "changes": {"kind": "project", "name": "提议的项目"}, "before": {"status": "pending"}, "reason": None}
    assert client.post(f"{PROPOSALS}/{prop['id']}/approve").status_code == 200  # 再点一次：什么都没办，不再记
    assert len(_decisions("approve")) == 1
    assert len(audit_rows(objectType="projects", op="create", **{"changes.name": "提议的项目"})) == 1  # 批准带出来的建对象照旧有自己的一条


def test_approving_a_delete_proposal_leaves_an_approve_row_and_the_delete_row(client):
    _, _, (task,) = tree(client)
    prop = client.post(f"{PROPOSALS}/changes", json={"target": "task", "targetId": task["id"], "op": "delete", "reason": "r"}).json()
    assert client.post(f"{PROPOSALS}/{prop['id']}/approve").status_code == 200
    (row,) = _decisions("approve")
    assert row["changes"] == {"kind": "change", "name": task["name"]}
    assert len(audit_rows(op="delete", objectId=task["id"])) == 1


def test_rejecting_a_proposal_leaves_one_row_and_a_cascade_leaves_none_for_the_children(client):
    zone, project, _ = tree(client)
    parent = _project_proposal(client, zone["id"])
    child = client.post(f"{PROPOSALS}/tasks", json={"projectProposalId": parent["id"], "name": "挂在提议项目下"}).json()
    assert client.post(f"{PROPOSALS}/{parent['id']}/reject").status_code == 200
    (row,) = _decisions("reject")
    assert row["objectId"] == parent["id"] and row["before"] == {"status": "pending"}
    assert client.get(PROPOSALS, params={"status": "all"}).json()["projects"][0]["tasks"][0]["status"] == "rejected"  # 子项确实被连带
    assert client.post(f"{PROPOSALS}/{parent['id']}/reject").status_code == 200  # 再点一次：不再记
    assert [r["objectId"] for r in _decisions("reject")] == [parent["id"]] and child["id"] not in str(_decisions("reject"))


def test_a_refused_decision_leaves_no_row(client):
    zone, _, _ = tree(client)
    prop = _project_proposal(client, zone["id"])
    db()["zones"].delete_one({"id": zone["id"]})
    assert client.post(f"{PROPOSALS}/{prop['id']}/approve").status_code == 409
    assert client.post(f"{PROPOSALS}/nope/approve").status_code == 404
    assert client.post(f"{PROPOSALS}/{prop['id']}/approve", headers={"Authorization": "Bearer x" * 4}).status_code == 403
    assert _decisions("approve") == []


def test_an_unknown_client_token_does_not_refuse_a_reject_and_is_recorded_as_unverified(client):
    """「不要」本来不看来源凭据头：留痕不许多出一道 403。"""
    zone, _, _ = tree(client)
    prop = _project_proposal(client, zone["id"])
    assert client.post(f"{PROPOSALS}/{prop['id']}/reject", headers={"X-Nexus-Client-Token": "bogus"}).status_code == 200
    (row,) = _decisions("reject")
    assert row["source"] == "unverified"


def test_a_decision_that_went_through_is_not_turned_into_a_500_when_its_row_cannot_be_written(client, monkeypatch):
    zone, _, _ = tree(client)
    prop = _project_proposal(client, zone["id"])
    monkeypatch.setattr("app.modules.activity.decision_audit._proposal_name", lambda d: 1 / 0)
    assert client.post(f"{PROPOSALS}/{prop['id']}/approve").status_code == 200
    assert _decisions("approve") == []
    assert client.get(PROPOSALS, params={"status": "all"}).json()["projects"][0]["status"] == "accepted"


# ───────────────────────────── 报告的批准和不要

def _two_items(client, seeded, extra=0):
    ids = _ids(client, 3 + extra)
    task, project = _world_ids(seeded)
    rid = _submit(client, [{"kind": "assign", "suggestionIds": ids[:1], "taskId": task},
                           {"kind": "newTask", "suggestionIds": ids[1:2], "newTask": {"projectId": project, "name": "新任务丙"}},
                           {"kind": "dismiss", "suggestionIds": ids[2:3]}], summary="这是汇总的话")["reportId"]
    return rid


def test_approve_whole_report_is_one_row(client, seeded):
    rid = _two_items(client, seeded)
    assert client.post(f"{REPORTS}/{rid}/approve").status_code == 200
    (row,) = _decisions("approve")
    assert (row["objectType"], row["objectId"], row["actor"], row["outcome"]) == ("reports", rid, "human", "applied")
    assert row["changes"] == {"kind": "report", "name": "这是汇总的话"} and row["before"] == {"status": "pending"}
    assert client.post(f"{REPORTS}/{rid}/approve").status_code == 200  # 没有新办成的：不再记
    assert len(_decisions("approve")) == 1


def test_approve_and_reject_one_item_each_leave_one_row(client, seeded):
    rid = _two_items(client, seeded)
    assert client.post(f"{REPORTS}/{rid}/items/i1/approve").status_code == 200
    assert client.post(f"{REPORTS}/{rid}/items/i2/reject").status_code == 200
    (ok,) = _decisions("approve")
    (no,) = _decisions("reject")
    assert ok["objectId"] == f"{rid}/i1" and ok["changes"]["kind"] == "newTask" and ok["before"] == {"status": "pending"}
    assert ok["changes"]["name"]  # 页面上那句话：窗口名，没有就是新任务名
    assert no["objectId"] == f"{rid}/i2" and no["changes"]["kind"] == "dismiss"
    assert client.post(f"{REPORTS}/{rid}/items/i2/reject").status_code == 200  # 幂等再来：不再记
    assert len(_decisions("reject")) == 1


def test_reject_whole_report_is_one_row(client, seeded):
    rid = _two_items(client, seeded)
    assert client.post(f"{REPORTS}/{rid}/reject").status_code == 200
    (row,) = _decisions("reject")
    assert (row["objectType"], row["objectId"], row["changes"]) == ("reports", rid, {"kind": "report", "name": "这是汇总的话"})
    assert client.post(f"{REPORTS}/{rid}/reject").status_code == 200
    assert len(_decisions("reject")) == 1


def test_failed_report_decisions_leave_no_row(client, seeded):
    rid = _two_items(client, seeded)
    assert client.post(f"{REPORTS}/r_nope/approve").status_code == 404
    assert client.post(f"{REPORTS}/{rid}/items/i9/approve").status_code == 404
    assert client.post(f"{REPORTS}/{rid}/items/i9/reject").status_code == 404
    client.post(f"{REPORTS}/{rid}/reject")
    assert client.post(f"{REPORTS}/{rid}/approve").status_code == 409
    assert client.post(f"{REPORTS}/{rid}/items/i0/approve").status_code == 409
    assert _decisions("approve") == [] and len(_decisions("reject")) == 1


def test_an_item_whose_target_vanished_fails_and_leaves_no_row(client, seeded):
    ids = _ids(client, 1)
    _, project = _world_ids(seeded)
    doomed = _extra_task(project, "会被删的任务")
    rid = _submit(client, [{"kind": "assign", "suggestionIds": ids, "taskId": doomed}])["reportId"]
    db()["tasks"].delete_one({"id": doomed})
    assert client.post(f"{REPORTS}/{rid}/items/i0/approve").json()["status"] == "failed"
    assert client.post(f"{REPORTS}/{rid}/approve").status_code == 200
    assert _decisions("approve") == []


def test_decision_rows_are_per_tenant(client):
    zone, _, _ = tree(client, A)
    prop = client.post(f"{PROPOSALS}/projects", json={"zoneId": zone["id"], "name": "甲的"}, headers=A).json()
    assert client.post(f"{PROPOSALS}/{prop['id']}/approve", headers=B).status_code == 404
    assert client.post(f"{PROPOSALS}/{prop['id']}/approve", headers=A).status_code == 200
    assert [r["user"] for r in db()["planner_audit"].find({"op": "approve"})] == ["ch_aaaa"]


# ───────────────────────────── v2.73：名字总在 before 里

def test_update_before_always_carries_the_name_even_when_only_other_keys_change(client):
    _, project, (task,) = tree(client)
    client.patch(f"{PLANNER}/tasks/{task['id']}", json={"done": True})
    assert _entries(client, objectId=task["id"])[0]["before"] == {"name": task["name"], "done": False}
    client.patch(f"{PLANNER}/projects/{project['id']}", json={"name": "新项目名"})
    assert _entries(client, objectId=project["id"])[0]["before"] == {"name": project["name"]}


def test_restore_and_purge_before_is_the_name_and_the_parent(client):
    from _member_deletes_common import ADM, DELETED, EMP  # noqa: PLC0415

    zone, project, (t1, t2) = tree(client, tasks=2)
    for task in (t1, t2):
        client.delete(f"{PLANNER}/tasks/{task['id']}", headers=EMP)
    client.post(f"{DELETED}/restore", json={"objectType": "tasks", "objectId": t1["id"]}, headers=ADM)
    client.post(f"{DELETED}/purge", json={"objectType": "tasks", "objectId": t2["id"]}, headers=ADM)
    assert audit_rows(op="restore")[0]["before"] == {"name": t1["name"], "projectId": project["id"]}
    assert audit_rows(op="purge")[0]["before"] == {"name": t2["name"], "projectId": project["id"]}
