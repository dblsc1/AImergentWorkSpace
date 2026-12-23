"""v2.68 员工删掉的分区、项目、任务留给管理员：删的时候留一份；管理员看、恢复、清除。"""

from __future__ import annotations

import pytest

from _member_deletes_common import A, ADM, B, DELETED, EMP, PLANNER, audit_rows, db, kept, mk, tree


# ───────────────────────────── 删的时候留一份

def test_employee_port_delete_keeps_the_exact_document(client):
    _, _, (task,) = tree(client)
    stored = db()["tasks"].find_one({"id": task["id"]}, {"_id": 0, "user": 0})
    assert client.delete(f"{PLANNER}/tasks/{task['id']}", headers=EMP).status_code == 204
    assert db()["tasks"].find_one({"id": task["id"]}) is None
    (row,) = kept()
    assert (row["objectType"], row["objectId"]) == ("tasks", task["id"])
    assert row["document"] == stored and isinstance(row["deletedAt"], str)


def test_no_header_and_admin_port_deletes_keep_nothing(client):
    _, _, (task, ) = tree(client)
    assert client.delete(f"{PLANNER}/tasks/{task['id']}").status_code == 204
    _, _, (task2,) = tree(client)
    assert client.delete(f"{PLANNER}/tasks/{task2['id']}", headers=ADM).status_code == 204
    assert kept() == []


def test_zone_and_project_keep_theirs_but_not_the_unclassified_bucket(client):
    zone, project, (task,) = tree(client)
    assert client.post(f"{PLANNER}/projects/{project['id']}/unclassified", headers=EMP).status_code == 200
    client.delete(f"{PLANNER}/tasks/{task['id']}", headers=EMP)
    assert client.delete(f"{PLANNER}/projects/{project['id']}", headers=EMP).status_code == 204
    assert client.delete(f"{PLANNER}/zones/{zone['id']}", headers=EMP).status_code == 204
    assert {r["objectType"] for r in kept()} == {"tasks", "projects", "zones"}
    assert len(kept()) == 3  # 桶没留
    assert db()["tasks"].count_documents({"projectId": project["id"]}) == 0


def test_refused_delete_keeps_nothing_and_does_not_delete(client):
    zone, _, _ = tree(client)
    assert client.delete(f"{PLANNER}/zones/{zone['id']}", headers=EMP).status_code == 409
    assert client.delete(f"{PLANNER}/tasks/t_nope", headers=EMP).status_code == 404
    assert kept() == [] and db()["zones"].count_documents({}) == 1


def test_delete_that_cannot_keep_does_not_delete(client, monkeypatch):
    _, _, (task,) = tree(client)

    def boom(*_a, **_k):
        raise RuntimeError("存不进去")

    monkeypatch.setattr("app.modules.planner.repo.keep_deleted", boom)
    with pytest.raises(RuntimeError):
        client.delete(f"{PLANNER}/tasks/{task['id']}", headers=EMP)
    assert db()["tasks"].find_one({"id": task["id"]}) is not None


def test_the_kept_copy_is_what_was_really_deleted_when_a_change_lands_in_between(client, monkeypatch):
    """留和删之间对象又被改了（并发的 PATCH）：留下的是真正删掉的那份，不是改之前读到的。"""
    from app.modules.planner import repo  # noqa: PLC0415

    _, _, (task,) = tree(client)
    real, calls = repo.keep_deleted, []

    def keep_then_a_patch_lands(object_type, doc, at):
        real(object_type, doc, at)
        if not calls:
            db()["tasks"].update_one({"id": task["id"]}, {"$set": {"name": "删之前刚改的名字"}})
        calls.append(doc["name"])

    monkeypatch.setattr(repo, "keep_deleted", keep_then_a_patch_lands)
    assert client.delete(f"{PLANNER}/tasks/{task['id']}", headers=EMP).status_code == 204
    (row,) = kept()
    assert row["document"]["name"] == "删之前刚改的名字" and calls == [task["name"], "删之前刚改的名字"]


def test_two_deletes_of_the_same_object_at_once_do_not_fail_on_the_kept_copy(client, monkeypatch):
    """同一个对象两个删除同时到：后到的 upsert 撞唯一索引，再来一次就是替换，不变成 500。"""
    from pymongo.errors import DuplicateKeyError  # noqa: PLC0415

    from app.modules.planner import repo  # noqa: PLC0415

    _, _, (task,) = tree(client)
    col, state = db()[repo.DELETED_COLLECTION], {"n": 0}
    real = type(col).replace_one

    def lose_the_race_once(self, *a, **k):
        state["n"] += 1
        if state["n"] == 1 and self.name == repo.DELETED_COLLECTION:
            raise DuplicateKeyError("E11000")
        return real(self, *a, **k)

    monkeypatch.setattr(type(col), "replace_one", lose_the_race_once)
    assert client.delete(f"{PLANNER}/tasks/{task['id']}", headers=EMP).status_code == 204
    assert len(kept()) == 1 and state["n"] == 2


def test_import_delete_op_keeps_a_copy_on_the_employee_port(client):
    zone, project, (task,) = tree(client)
    body = {"zones": [zone], "projects": [project], "tasks": [], "dryRun": True, "allowDelete": True}
    checksum = client.post(f"{API_IMPORT}", json=body, headers=EMP).json()["checksum"]
    resp = client.post(API_IMPORT, json={**body, "dryRun": False, "checksum": checksum}, headers=EMP)
    assert resp.status_code == 200, resp.text
    assert [r["objectId"] for r in kept()] == [task["id"]]


def test_approving_a_delete_proposal_keeps_a_copy_on_the_employee_port(client):
    _, _, (task,) = tree(client)
    prop = client.post("/api/core/activity/proposals/changes",
                       json={"target": "task", "targetId": task["id"], "op": "delete", "reason": "r"}).json()
    assert client.post(f"/api/core/activity/proposals/{prop['id']}/approve", headers=EMP).status_code == 200
    assert [r["objectId"] for r in kept()] == [task["id"]]


API_IMPORT = "/api/core/import"


# ───────────────────────────── 三个接口只在管理端口

_BODY = {"objectType": "tasks", "objectId": "t_x"}
_ODD = [{}, EMP, {"X-Nexus-Port": "Admin"}, {"X-Nexus-Port": "anything"}]


def _calls(client, headers):
    return [client.get(DELETED, headers=headers),
            client.post(f"{DELETED}/restore", json=_BODY, headers=headers),
            client.post(f"{DELETED}/purge", json=_BODY, headers=headers)]


@pytest.mark.parametrize("headers", _ODD)
def test_three_endpoints_403_off_the_admin_port(client, headers):
    assert [r.status_code for r in _calls(client, headers)] == [403, 403, 403]


def test_duplicated_port_headers_are_403(client):
    for pair in ([("X-Nexus-Port", "admin"), ("X-Nexus-Port", "admin")],
                 [("X-Nexus-Port", "admin"), ("X-Nexus-Port", "employee")]):
        for call in (lambda: client.get(DELETED, headers=pair),
                     lambda: client.post(f"{DELETED}/restore", json=_BODY, headers=pair),
                     lambda: client.post(f"{DELETED}/purge", json=_BODY, headers=pair)):
            assert call().status_code == 403


def test_403_comes_before_body_validation(client):
    for path in ("restore", "purge"):
        assert client.post(f"{DELETED}/{path}", json={"nonsense": 1}, headers=EMP).status_code == 403
        # 体根本不是 JSON 时仍是 422：同 v2.66，FastAPI 在跑依赖之前就解析不了体
        assert client.post(f"{DELETED}/{path}", content=b"not json", headers=EMP).status_code == 422


# ───────────────────────────── 看

def _employee_deletes_all(client):
    zone, project, (task,) = tree(client)
    for kind, obj in (("tasks", task), ("projects", project), ("zones", zone)):
        assert client.delete(f"{PLANNER}/{kind}/{obj['id']}", headers=EMP).status_code == 204
    return zone, project, task


def test_listing_shape_order_and_parent_names(client):
    zone, project, task = _employee_deletes_all(client)
    live_zone = mk(client, "zones", None, name="活着的分区")
    live_project = mk(client, "projects", None, zoneId=live_zone["id"], name="活着的项目")
    t2 = mk(client, "tasks", None, projectId=live_project["id"], name="活项目里的任务")
    client.delete(f"{PLANNER}/tasks/{t2['id']}", headers=EMP)
    out = client.get(DELETED, headers=ADM).json()
    assert out["total"] == 4
    assert [i["objectId"] for i in out["items"]] == [t2["id"], zone["id"], project["id"], task["id"]]  # deletedAt 新到旧
    by = {i["objectId"]: i for i in out["items"]}
    assert by[task["id"]] == {"objectType": "tasks", "objectId": task["id"], "name": task["name"], "parentId": project["id"],
                              "parentName": project["name"], "deletedAt": by[task["id"]]["deletedAt"],
                              "document": db()["planner_deleted"].find_one({"objectId": task["id"]})["document"]}  # 上一级在留下的里
    assert by[task["id"]]["document"]["projectId"] == project["id"] and "user" not in by[task["id"]]["document"]
    assert by[t2["id"]]["parentName"] == "活着的项目"  # 上一级在现有的里
    assert by[project["id"]]["parentId"] == zone["id"] and by[project["id"]]["parentName"] == zone["name"]
    assert by[zone["id"]]["parentId"] is None and by[zone["id"]]["parentName"] is None
    db()["planner_deleted"].delete_one({"objectId": project["id"]})
    again = {i["objectId"]: i for i in client.get(DELETED, headers=ADM).json()["items"]}
    assert again[task["id"]]["parentName"] is None  # 两处都没有


def test_listing_is_capped_at_500_but_total_counts_all(client):
    rows = [{"user": "u_local", "objectType": "tasks", "objectId": f"t_{i}", "deletedAt": f"2026-01-01T00:00:{i % 60:02d}",
             "document": {"id": f"t_{i}", "name": "n", "projectId": "p"}} for i in range(501)]
    db()["planner_deleted"].insert_many(rows)
    out = client.get(DELETED, headers=ADM).json()
    assert out["total"] == 501 and len(out["items"]) == 500


# ───────────────────────────── 恢复

def _restore(client, kind, obj_id, headers=ADM):
    return client.post(f"{DELETED}/restore", json={"objectType": kind, "objectId": obj_id}, headers=headers)


def test_restore_plain_puts_the_document_back_unchanged(client):
    _, _, (task,) = tree(client)
    stored = db()["tasks"].find_one({"id": task["id"]}, {"_id": 0})
    client.delete(f"{PLANNER}/tasks/{task['id']}", headers=EMP)
    resp = _restore(client, "tasks", task["id"])
    assert resp.status_code == 200 and resp.json() == {"restored": [{"objectType": "tasks", "objectId": task["id"], "name": task["name"]}]}
    assert db()["tasks"].find_one({"id": task["id"]}, {"_id": 0}) == stored
    assert kept() == []
    assert [t["id"] for t in client.get(f"{PLANNER}/tasks", headers=EMP).json()] == [task["id"]]  # 员工又看得见
    (row,) = audit_rows(op="restore")
    assert (row["objectType"], row["objectId"], row["actor"], row["outcome"]) == ("tasks", task["id"], "human", "applied")


def test_restore_walks_up_the_parent_chain_parent_first(client):
    zone, project, task = _employee_deletes_all(client)
    resp = _restore(client, "tasks", task["id"])
    assert resp.status_code == 200
    assert [r["objectId"] for r in resp.json()["restored"]] == [zone["id"], project["id"], task["id"]]
    assert kept() == []
    assert [r["objectId"] for r in audit_rows(op="restore")] == [zone["id"], project["id"], task["id"]]
    assert db()["tasks"].count_documents({}) == 1 and db()["zones"].count_documents({}) == 1


def test_restore_with_a_missing_parent_is_409_and_writes_nothing(client):
    zone, project, task = _employee_deletes_all(client)
    db()["planner_deleted"].delete_one({"objectId": zone["id"]})
    before_audit = db()["planner_audit"].count_documents({})
    resp = _restore(client, "tasks", task["id"])
    assert resp.status_code == 409 and zone["id"] in resp.json()["detail"]
    assert db()["projects"].count_documents({}) == 0 and db()["tasks"].count_documents({}) == 0
    assert len(kept()) == 2 and db()["planner_audit"].count_documents({}) == before_audit


def test_restore_prunes_depends_on_to_tasks_that_still_exist(client):
    _, project, (a, b, c) = tree(client, tasks=3)
    assert client.patch(f"{PLANNER}/tasks/{c['id']}", json={"dependsOn": [a["id"], b["id"]]}).status_code == 200
    client.delete(f"{PLANNER}/tasks/{c['id']}", headers=EMP)
    client.patch(f"{PLANNER}/tasks/{a['id']}", json={"done": True})
    client.delete(f"{PLANNER}/tasks/{b['id']}")  # 没人依赖它了，员工端口之外删掉：不留
    assert _restore(client, "tasks", c["id"]).status_code == 200
    assert db()["tasks"].find_one({"id": c["id"]})["dependsOn"] == [a["id"]]


def test_restore_when_the_id_is_live_again_or_unknown(client):
    _, _, (task,) = tree(client)
    client.delete(f"{PLANNER}/tasks/{task['id']}", headers=EMP)
    db()["tasks"].insert_one({"user": "u_local", "id": task["id"], "name": "占位", "projectId": "p"})
    assert _restore(client, "tasks", task["id"]).status_code == 409
    assert len(kept()) == 1 and db()["tasks"].find_one({"id": task["id"]})["name"] == "占位"
    assert _restore(client, "tasks", "t_unknown").status_code == 404
    assert _restore(client, "bogus", "t_unknown").status_code == 404


def test_restore_and_purge_reject_extra_and_missing_fields(client):
    for path in ("restore", "purge"):
        assert client.post(f"{DELETED}/{path}", json={**_BODY, "extra": 1}, headers=ADM).status_code == 422
        assert client.post(f"{DELETED}/{path}", json={"objectType": "tasks"}, headers=ADM).status_code == 422


# ───────────────────────────── 清除

def test_purge_is_204_then_restore_is_404_and_leaves_an_audit_row(client):
    _, _, (task,) = tree(client)
    client.delete(f"{PLANNER}/tasks/{task['id']}", headers=EMP)
    resp = client.post(f"{DELETED}/purge", json={"objectType": "tasks", "objectId": task["id"]}, headers=ADM)
    assert resp.status_code == 204 and resp.content == b""
    assert kept() == [] and _restore(client, "tasks", task["id"]).status_code == 404
    (row,) = audit_rows(op="purge")
    assert (row["objectType"], row["objectId"], row["actor"]) == ("tasks", task["id"], "human")
    assert client.post(f"{DELETED}/purge", json={"objectType": "tasks", "objectId": task["id"]}, headers=ADM).status_code == 404


# ───────────────────────────── 租户隔离

def test_another_tenant_cannot_see_restore_or_purge(client):
    _, _, (task,) = tree(client, A)
    assert client.delete(f"{PLANNER}/tasks/{task['id']}", headers={**A, **EMP}).status_code == 204
    assert kept(A) != [] and kept(B) == []
    other = {**B, **ADM}
    assert client.get(DELETED, headers=other).json() == {"total": 0, "items": []}
    assert _restore(client, "tasks", task["id"], other).status_code == 404
    assert client.post(f"{DELETED}/purge", json={"objectType": "tasks", "objectId": task["id"]}, headers=other).status_code == 404
    assert client.get(DELETED, headers={**A, **ADM}).json()["total"] == 1
    assert _restore(client, "tasks", task["id"], {**A, **ADM}).status_code == 200
