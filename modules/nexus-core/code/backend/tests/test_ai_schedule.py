"""v2.74：AI 自己管日程——直接新建、排期、标完成；删除不能直接施加；开关改动进改动记录；改动记录带 port。"""

from __future__ import annotations

import pytest
from _member_deletes_common import ADM, EMP, PLANNER, audit_rows, db, mk, tree
from _tier_common import SET
from test_actor_source_guard import AI_HEAD, tokens  # noqa: F401 —— tokens 是夹具

P = "/api/core/activity/proposals"
LOG = "/api/core/activity/direct-log"
WRITE = {"X-Nexus-Scope": "write"}
PLAN = {"start": "2026-09-01", "end": "2026-09-30"}


def switches(client, enabled=True, records=True, create=True, headers=None, **extra):
    v = client.get(SET).json()
    r = client.put(SET, json={"tiers": True, "agentDirect": {"enabled": enabled, "windowsClassify": True, "honeycombRecords": records,
                                                             "honeycombCreate": create, **extra}},
                   headers={"If-Match": f'"{v["version"]}"', **(headers or {})})
    assert r.status_code == 200, r.text
    return r.json()


def post(client, kind, body, headers=WRITE):
    return client.post(f"{P}/{kind}", json=body, headers=headers)


def change(client, target, tid, op, direct=False, **kw):
    return post(client, "changes", {"target": target, "targetId": tid, "op": op, "directApply": direct, **kw})


def proposals(user="u_local"):
    return db().activity_new_items.count_documents({"user": user})


# ── 一、honeycombCreate ──


def test_honeycomb_create_defaults_and_old_client_put(client):
    assert client.get(SET).json()["agentDirect"]["honeycombCreate"] is False
    v = client.get(SET).json()["version"]
    # 老客户端：agentDirect 里没有 honeycombCreate
    old = {"tiers": False, "agentDirect": {"enabled": True, "windowsClassify": False, "honeycombRecords": False}}
    r = client.put(SET, json=old, headers={"If-Match": f'"{v}"'})
    assert r.status_code == 200 and r.json()["agentDirect"]["honeycombCreate"] is False
    switches(client, create=True)
    v = client.get(SET).json()["version"]
    r = client.put(SET, json=old, headers={"If-Match": f'"{v}"'})  # 不给 = 保留原值
    assert r.json()["agentDirect"]["honeycombCreate"] is True and r.json()["agentDirect"]["enabled"] is True
    bad = {**old, "agentDirect": {**old["agentDirect"], "honeycombWhatever": True}}
    assert client.put(SET, json=bad, headers={"If-Match": f'"{r.json()["version"]}"'}).status_code == 422
    assert client.put(SET, json={**old, "agentDirect": {**old["agentDirect"], "honeycombCreate": "yes"}},
                      headers={"If-Match": f'"{r.json()["version"]}"'}).status_code == 422


def test_honeycomb_create_is_false_on_a_fresh_install(client):
    assert client.get(SET).json()["agentDirect"] == {"enabled": True, "windowsClassify": True, "honeycombRecords": False, "honeycombCreate": False}


# ── 二、直接新建 ──


def test_direct_create_403_reasons_write_nothing(client, seeded):
    zid = seeded["zones"]["示例分区二"]["id"]
    body = {"zoneId": zid, "name": "新项目", "directApply": True}
    switches(client, enabled=False, create=True)
    assert post(client, "projects", body).json()["reason"] == "agentDirectOff"
    switches(client, enabled=True, create=False)
    assert post(client, "projects", body).json()["reason"] == "honeycombCreateOff"
    switches(client, create=True, records=False)  # honeycombRecords 不管新建
    assert post(client, "projects", body, headers={}).json()["reason"] == "needWriteScope"
    assert post(client, "projects", body, headers={"X-Nexus-Scope": "read"}).status_code == 403
    pid = seeded["projects"]["示例项目三"]["id"]
    switches(client, create=False)
    r = post(client, "tasks", {"projectId": pid, "name": "新任务", "directApply": True})
    assert r.status_code == 403 and r.json()["reason"] == "honeycombCreateOff"
    assert proposals() == 0 and db().activity_direct_log.count_documents({}) == 0
    assert not [p for p in db().projects.find({"name": "新项目"})] and not [t for t in db().tasks.find({"name": "新任务"})]


def test_direct_create_project_and_task(client, seeded):
    zid, pid = seeded["zones"]["示例分区二"]["id"], seeded["projects"]["示例项目三"]["id"]
    switches(client)
    r = post(client, "projects", {"zoneId": zid, "name": "AI 直建项目", "reason": "排期要用", "confidencePercent": 90, "directApply": True})
    assert r.status_code == 200, r.text
    out = r.json()
    new_pid = db().projects.find_one({"name": "AI 直建项目"})["id"]
    assert out["applied"] is True and out["directLogId"].startswith("dl_")
    assert out["result"]["status"] == "accepted" and out["result"]["createdId"] == new_pid and out["result"]["kind"] == "project"
    r = post(client, "tasks", {"projectId": new_pid, "name": "AI 直建任务", "reason": "r", "directApply": True})
    assert r.status_code == 200, r.text
    tout = r.json()
    assert tout["result"]["status"] == "accepted" and tout["result"]["createdId"] == db().tasks.find_one({"name": "AI 直建任务"})["id"]
    logs = {d["kind"]: d for d in db().activity_direct_log.find({})}
    assert logs["project"]["payload"] == {"name": "AI 直建项目", "zoneId": zid, "reason": "排期要用", "confidencePercent": 90}
    assert logs["task"]["payload"] == {"name": "AI 直建任务", "projectId": new_pid, "reason": "r", "confidencePercent": None}
    assert logs["project"]["actor"] == "ai" and logs["project"]["state"] == "done"
    assert [i["kind"] for i in client.get(LOG).json()["items"]] == ["task", "project"]
    # 不能撤回
    for o in (out, tout):
        assert client.post(f"{LOG}/{o['directLogId']}/undo").status_code == 409
    assert db().projects.find_one({"id": new_pid}) is not None
    # 创建的审计照旧
    rows = audit_rows(op="create", objectId=new_pid)
    assert len(rows) == 1 and rows[0]["outcome"] == "applied" and rows[0]["changes"] == {"zoneId": zid, "name": "AI 直建项目"}
    assert proposals() == 2  # 两条提议都记为 accepted
    assert {d["status"] for d in db().activity_new_items.find({})} == {"accepted"}


def test_direct_task_under_a_project_proposal_is_400(client, seeded):
    zid = seeded["zones"]["示例分区二"]["id"]
    switches(client)
    pp = client.post(f"{P}/projects", json={"zoneId": zid, "name": "待批项目"}).json()
    r = post(client, "tasks", {"projectProposalId": pp["id"], "name": "x", "directApply": True})
    assert r.status_code == 400
    assert proposals() == 1 and db().activity_direct_log.count_documents({}) == 0 and db().tasks.find_one({"name": "x"}) is None
    # 没开开关时先 403（闸门在前）
    switches(client, create=False)
    assert post(client, "tasks", {"projectProposalId": pp["id"], "name": "x", "directApply": True}).status_code == 403


def test_direct_create_validations_same_as_proposal(client, seeded):
    zid, pid = seeded["zones"]["示例分区二"]["id"], seeded["projects"]["示例项目三"]["id"]
    switches(client)
    assert post(client, "projects", {"zoneId": "z_nope", "name": "x", "directApply": True}).status_code == 400
    assert post(client, "projects", {"zoneId": zid, "name": "示例项目三", "directApply": True}).status_code == 409
    assert post(client, "tasks", {"projectId": "p_nope", "name": "x", "directApply": True}).status_code == 400
    assert post(client, "tasks", {"projectId": pid, "name": "示例任务三", "directApply": True}).status_code == 409
    assert post(client, "tasks", {"name": "x", "directApply": True}).status_code == 400  # projectId 与 projectProposalId 都没给
    # 人否掉过的同一条 → 409
    pp = client.post(f"{P}/projects", json={"zoneId": zid, "name": "被否的"}).json()
    assert client.post(f"{P}/{pp['id']}/reject").status_code == 200
    assert post(client, "projects", {"zoneId": zid, "name": "被否的", "directApply": True}).status_code == 409
    assert db().projects.find_one({"name": "被否的"}) is None and db().activity_direct_log.count_documents({}) == 0
    assert proposals() == 1  # 只剩那条被否的，没有留下临时提议


def test_second_identical_direct_create_is_409_and_does_not_duplicate(client, seeded):
    zid = seeded["zones"]["示例分区二"]["id"]
    switches(client)
    body = {"zoneId": zid, "name": "只建一次", "directApply": True}
    first = post(client, "projects", body)
    assert first.status_code == 200
    new_pid = first.json()["result"]["createdId"]
    again = post(client, "projects", body)
    assert again.status_code == 409 and new_pid in again.json()["detail"]
    tbody = {"projectId": new_pid, "name": "只建一次的任务", "directApply": True}
    t = post(client, "tasks", tbody).json()["result"]["createdId"]
    again = post(client, "tasks", tbody)
    assert again.status_code == 409 and t in again.json()["detail"]
    assert db().projects.count_documents({"name": "只建一次"}) == 1 and db().tasks.count_documents({"name": "只建一次的任务"}) == 1
    assert db().activity_direct_log.count_documents({}) == 2


def test_direct_create_ignores_the_pending_cap_and_removes_temp_proposal_on_failure(client, seeded, monkeypatch):
    from app.modules.activity import new_items
    zid = seeded["zones"]["示例分区二"]["id"]
    switches(client)
    monkeypatch.setitem(new_items.MAX_PENDING, "project", 1)
    assert client.post(f"{P}/projects", json={"zoneId": zid, "name": "占名额"}).status_code == 200
    assert client.post(f"{P}/projects", json={"zoneId": zid, "name": "超额"}).status_code >= 400  # 人这边的提议仍受上限
    r = post(client, "projects", {"zoneId": zid, "name": "直建不受上限", "directApply": True})
    assert r.status_code == 200, r.text
    # 建的时候出错：临时提议和日志都不留
    monkeypatch.setattr(new_items, "_create", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    before = proposals()
    with pytest.raises(RuntimeError):
        post(client, "projects", {"zoneId": zid, "name": "会失败", "directApply": True})
    assert proposals() == before and db().activity_direct_log.count_documents({"payload.name": "会失败"}) == 0
    assert db().projects.find_one({"name": "会失败"}) is None


def test_direct_create_with_ai_credential_is_denied_by_nothing_extra(client, seeded, tokens):  # noqa: F811
    """创建不是高风险写：AI 来源凭据照样建出来，审计 actor 是 ai。"""
    zid = seeded["zones"]["示例分区二"]["id"]
    switches(client)
    r = post(client, "projects", {"zoneId": zid, "name": "AI 来源建的", "directApply": True}, headers={**WRITE, **AI_HEAD})
    assert r.status_code == 200, r.text
    (row,) = audit_rows(op="create", objectId=r.json()["result"]["createdId"])
    assert row["actor"] == "ai" and row["source"] == "ai"


# ── 三、schedule / complete / reopen ──


@pytest.fixture()
def world(client):
    zone, project, (task, done_task) = tree(client, tasks=2)
    assert client.patch(f"{PLANNER}/tasks/{done_task['id']}", json={"done": True}).status_code == 200
    return {"zone": zone, "project": project, "task": task, "done": done_task}


def test_schedule_400_cases(client, world):
    t, p, d = world["task"]["id"], world["project"]["id"], world["done"]["id"]
    assert change(client, "task", t, "schedule").status_code == 400  # 必给 plan
    assert change(client, "task", t, "schedule", plan={"start": "2026-09-30", "end": "2026-09-01"}).status_code == 400
    assert change(client, "task", t, "schedule", plan={"start": "2026-9-1", "end": "2026-09-30"}).status_code == 400
    assert change(client, "task", t, "schedule", plan={"start": "2026-02-30", "end": "2026-03-30"}).status_code == 400
    assert change(client, "task", t, "schedule", plan=None).status_code == 400  # 本来就没排期：与现在相同
    assert change(client, "task", t, "rename", name="新", plan=PLAN).status_code == 400  # 别的 op 给了 plan
    assert change(client, "task", t, "complete", plan=PLAN).status_code == 400
    assert change(client, "task", t, "delete", plan=None).status_code == 400
    assert change(client, "project", p, "complete").status_code == 400
    assert change(client, "project", p, "reopen").status_code == 400
    assert change(client, "task", d, "complete").status_code == 400  # 已经完成
    assert change(client, "task", t, "reopen").status_code == 400  # 本来就没完成
    assert change(client, "task", "t_nope", "complete").status_code == 400
    assert proposals() == 0
    # 与现在相同
    client.patch(f"{PLANNER}/tasks/{t}", json={"plan": PLAN})
    assert change(client, "task", t, "schedule", plan=PLAN).status_code == 400


def test_schedule_proposal_view_id_and_listing(client, world):
    t, p = world["task"]["id"], world["project"]["id"]
    r = change(client, "task", t, "schedule", plan=PLAN, reason="排上")
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["id"].startswith("nc_") and v["op"] == "schedule" and v["plan"] == PLAN and v["status"] == "pending"
    assert v["target"] == "task" and v["targetName"] == world["task"]["name"]
    assert change(client, "task", t, "schedule", plan=PLAN).json()["id"] == v["id"]  # 同一条
    other = change(client, "task", t, "schedule", plan={"start": "2026-09-01", "end": "2026-10-01"}).json()
    assert other["id"] != v["id"]  # start / end 算进 id
    pv = change(client, "project", p, "schedule", plan=PLAN).json()
    assert pv["id"] != v["id"] and pv["target"] == "project"
    c = change(client, "task", t, "complete").json()
    assert c["plan"] is None and c["op"] == "complete" and c["id"].startswith("nc_")
    assert change(client, "task", t, "complete").json()["id"] == c["id"]
    assert change(client, "task", world["done"]["id"], "reopen").json()["plan"] is None
    rn = change(client, "task", t, "rename", name="改名").json()
    assert rn["plan"] is None
    # GET 列表里的待批准 schedule 带 plan
    listed = client.get(P).json()["changes"]
    mine = next(x for x in listed if x["id"] == v["id"])
    assert mine["plan"] == PLAN and mine["op"] == "schedule" and mine["status"] == "pending"
    # 清空排期：id 里 start / end 是空串，与排上不同
    client.patch(f"{PLANNER}/tasks/{t}", json={"plan": PLAN})
    clr = change(client, "task", t, "schedule", plan=None).json()
    assert clr["plan"] is None and clr["op"] == "schedule" and clr["id"] not in (v["id"], other["id"])


def test_approve_schedule_complete_reopen(client, world):
    t, p, d = world["task"]["id"], world["project"]["id"], world["done"]["id"]
    for target, tid, plan in (("task", t, PLAN), ("project", p, PLAN)):
        pid = change(client, target, tid, "schedule", plan=plan).json()["id"]
        r = client.post(f"{P}/{pid}/approve")
        assert r.status_code == 200 and r.json()["status"] == "accepted", r.text
    assert db().tasks.find_one({"id": t})["plan"] == PLAN and db().projects.find_one({"id": p})["plan"] == PLAN
    rows = audit_rows(op="update", objectId=t)
    assert rows[-1]["changes"] == {"plan": PLAN} and rows[-1]["before"] == {"name": world["task"]["name"], "plan": None} and rows[-1]["highRisk"] is True
    cid = change(client, "task", t, "complete").json()["id"]
    assert client.post(f"{P}/{cid}/approve").status_code == 200
    got = db().tasks.find_one({"id": t})
    assert got["done"] is True and got["doneAt"]
    rid = change(client, "task", d, "reopen").json()["id"]
    assert client.post(f"{P}/{rid}/approve").status_code == 200
    assert db().tasks.find_one({"id": d})["done"] is False
    assert audit_rows(op="update", objectId=t)[-1]["before"] == {"name": world["task"]["name"], "done": False}
    # 清空排期
    sid = change(client, "task", t, "schedule", plan=None).json()["id"]
    assert client.post(f"{P}/{sid}/approve").status_code == 200 and db().tasks.find_one({"id": t})["plan"] is None


def test_reopen_brings_a_canceled_task_back(client, world):
    t = world["task"]["id"]
    assert client.patch(f"{PLANNER}/tasks/{t}", json={"canceled": True}).status_code == 200
    rid = change(client, "task", t, "reopen").json()["id"]
    assert client.post(f"{P}/{rid}/approve").status_code == 200
    got = db().tasks.find_one({"id": t})
    assert got["done"] is False and got["canceled"] is False


def test_approve_prechecks_409(client, world):
    t, p, d = world["task"]["id"], world["project"]["id"], world["done"]["id"]
    ids = {"sched": change(client, "task", t, "schedule", plan=PLAN).json()["id"],
           "psched": change(client, "project", p, "schedule", plan=PLAN).json()["id"],
           "complete": change(client, "task", t, "complete").json()["id"],
           "reopen": change(client, "task", d, "reopen").json()["id"]}
    client.patch(f"{PLANNER}/tasks/{t}", json={"plan": {"start": "2026-07-01", "end": "2026-07-02"}})  # 提议之后排期被改过
    assert client.post(f"{P}/{ids['sched']}/approve").status_code == 409
    client.patch(f"{PLANNER}/tasks/{t}", json={"done": True})  # 已经是那个状态
    assert client.post(f"{P}/{ids['complete']}/approve").status_code == 409
    client.patch(f"{PLANNER}/tasks/{d}", json={"done": False})
    assert client.post(f"{P}/{ids['reopen']}/approve").status_code == 409
    client.delete(f"{PLANNER}/tasks/{d}")  # 对象不在了
    assert client.post(f"{P}/{ids['reopen']}/approve").status_code == 409
    assert db().projects.find_one({"id": p}).get("plan") is None
    assert client.post(f"{P}/{ids['psched']}/approve").status_code == 200  # 没被动过的照常批准
    assert {x["status"] for x in db().activity_new_items.find({"id": {"$in": [ids["sched"], ids["complete"], ids["reopen"]]}})} == {"pending"}


def test_direct_schedule_complete_reopen_under_honeycomb_records(client, world):
    t, d = world["task"]["id"], world["done"]["id"]
    body = lambda op, tid, **kw: change(client, "task", tid, op, direct=True, **kw)  # noqa: E731
    switches(client, records=False)
    r = body("schedule", t, plan=PLAN)
    assert r.status_code == 403 and r.json()["reason"] == "honeycombRecordsOff"
    assert body("complete", t).json()["reason"] == "honeycombRecordsOff"
    assert db().tasks.find_one({"id": t})["plan"] is None and proposals() == 0
    switches(client, create=False)  # honeycombCreate 不管改动
    r = body("schedule", t, plan=PLAN)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["applied"] is True and out["result"]["status"] == "accepted" and out["result"]["plan"] == PLAN
    assert db().tasks.find_one({"id": t})["plan"] == PLAN
    log = db().activity_direct_log.find_one({"id": out["directLogId"]})
    assert log["kind"] == "change" and log["payload"]["plan"] == PLAN and log["payload"]["op"] == "schedule"
    assert client.post(f"{LOG}/{out['directLogId']}/undo").status_code == 409
    assert body("complete", t).status_code == 200 and db().tasks.find_one({"id": t})["done"] is True
    assert body("reopen", d).status_code == 200 and db().tasks.find_one({"id": d})["done"] is False
    assert body("complete", d, ).status_code == 200
    assert body("schedule", t, plan=None).status_code == 200 and db().tasks.find_one({"id": t})["plan"] is None
    assert body("complete", t).status_code == 400  # 已经完成
    assert post(client, "changes", {"target": "task", "targetId": t, "op": "reopen", "directApply": True}, headers={}).json()["reason"] == "needWriteScope"
    assert db().activity_direct_log.find_one({"kind": "change", "payload.op": "complete"})["payload"]["plan"] is None


def test_direct_schedule_with_ai_credential_stays_denied(client, world, tokens):  # noqa: F811
    t = world["task"]["id"]
    switches(client)
    r = post(client, "changes", {"target": "task", "targetId": t, "op": "schedule", "plan": PLAN, "directApply": True}, headers={**WRITE, **AI_HEAD})
    assert r.status_code == 403, r.text
    assert db().tasks.find_one({"id": t})["plan"] is None and proposals() == 0
    denied = audit_rows(outcome="denied")
    assert denied and denied[-1]["highRisk"] is True and denied[-1]["changes"] == {"plan": PLAN}
    # complete 不是高风险写：AI 凭据照样直接施加
    assert post(client, "changes", {"target": "task", "targetId": t, "op": "complete", "directApply": True}, headers={**WRITE, **AI_HEAD}).status_code == 200


# ── 四、删除不能直接施加 ──


@pytest.mark.parametrize("target", ["task", "project"])
def test_direct_delete_is_400_whatever_the_switches(client, world, target):
    tid = world["done"]["id"] if target == "task" else world["project"]["id"]
    for kw in ({"enabled": False, "create": False, "records": False}, {}):
        switches(client, **kw)
        for headers in (WRITE, {}):
            r = post(client, "changes", {"target": target, "targetId": tid, "op": "delete", "directApply": True}, headers=headers)
            assert r.status_code == 400 and "删除永远要人批准" in r.json()["detail"], r.text
    assert proposals() == 0 and db().activity_direct_log.count_documents({}) == 0
    assert audit_rows(op="delete") == [] and db().tasks.count_documents({"id": world["done"]["id"]}) == 1
    # 不带 directApply 的删除提议不变
    r = change(client, "task", world["done"]["id"], "delete")
    assert r.status_code == 200 and r.json()["status"] == "pending" and r.json()["op"] == "delete"


# ── 五、开关的改动进改动记录 ──


def test_settings_change_is_audited(client):
    switches(client, enabled=False, records=False, create=False)  # 新装的账号 enabled / windowsClassify 开着：只有 enabled 变了
    rows = audit_rows(objectType="settings")
    assert len(rows) == 1
    row = rows[0]
    assert (row["op"], row["objectId"], row["actor"], row["highRisk"], row["outcome"]) == ("update", "agentDirect", "human", False, "applied")
    assert row["changes"] == {"enabled": False} and row["before"] == {"enabled": True}
    switches(client, enabled=True, records=False, create=True)
    row = audit_rows(objectType="settings")[-1]
    assert row["changes"] == {"enabled": True, "honeycombCreate": True} and row["before"] == {"enabled": False, "honeycombCreate": False}
    n = len(audit_rows(objectType="settings"))
    switches(client, enabled=True, records=False, create=True)  # 一个键都没变 → 不记
    v = client.get(SET).json()["version"]  # 老客户端不给 honeycombCreate：保留原值，也不记
    client.put(SET, json={"tiers": True, "agentDirect": {"enabled": True, "windowsClassify": True, "honeycombRecords": False}}, headers={"If-Match": f'"{v}"'})
    r = client.put(SET, json={"tiers": False, "agentDirect": {"enabled": True, "windowsClassify": True, "honeycombRecords": False}},
                   headers={"If-Match": f'"{client.get(SET).json()["version"]}"'})
    assert r.status_code == 200 and len(audit_rows(objectType="settings")) == n  # 只改 tiers 也不记
    assert audit_rows(objectType="settings")[-1]["source"] == "unverified"


def test_settings_audit_failure_does_not_fail_the_put(client, monkeypatch):
    from app.modules.planner import audit

    def boom(**kw):
        raise RuntimeError("audit down")

    monkeypatch.setattr(audit, "record", boom)
    r = client.put(SET, json={"tiers": True, "agentDirect": {"enabled": True, "windowsClassify": True, "honeycombRecords": True, "honeycombCreate": True}},
                   headers={"If-Match": '"0"'})
    assert r.status_code == 200 and r.json()["agentDirect"]["honeycombCreate"] is True
    assert client.get(SET).json()["agentDirect"]["honeycombRecords"] is True


# ── 六、port ──


@pytest.mark.parametrize(("headers", "port"), [(ADM, "admin"), (EMP, "employee"), ({}, None)])
def test_audit_rows_carry_the_port(client, headers, port):
    switches(client, headers=headers)
    assert audit_rows(objectType="settings")[-1]["port"] == port
    zone = mk(client, "zones", headers, name="分区丙")
    assert audit_rows(objectId=zone["id"])[-1]["port"] == port
    out = client.get(f"{PLANNER}/audit", headers=headers).json()["items"]
    assert {e["objectId"]: e["port"] for e in out}[zone["id"]] == port


def test_audit_record_outside_a_request_has_null_port_and_old_rows_read_back_as_null(client):
    from app.modules.planner import audit

    entry = audit.record(actor="human", source="unverified", op="update", object_type="tasks", object_id="t_x", high_risk=False, outcome="applied")
    assert entry["port"] is None
    db()["planner_audit"].insert_one({
        "user": "u_local", "auditId": "aud_old", "seq": 0, "at": "2026-01-01T00:00:00+00:00", "actor": "human", "source": "unverified",
        "op": "update", "objectType": "tasks", "objectId": "t_old", "highRisk": False, "outcome": "applied", "changes": {}, "reason": None})
    items = {e["auditId"]: e for e in client.get(f"{PLANNER}/audit").json()["items"]}
    assert items["aud_old"]["port"] is None and items[entry["auditId"]]["port"] is None


# ── 七、via ──


def test_audit_rows_of_direct_applies_carry_via_and_later_rows_do_not(client):
    switches(client)
    zid = mk(client, "zones", name="via 区")["id"]
    r = post(client, "projects", {"zoneId": zid, "name": "AI 建的", "directApply": True})
    assert r.status_code == 200, r.text
    pid = r.json()["result"]["createdId"]
    assert change(client, "project", pid, "rename", direct=True, name="AI 改的").status_code == 200
    hand = mk(client, "projects", zoneId=zid, name="人建的")["id"]  # 直接施加之后人自己的写入：不带 via
    pending = change(client, "project", hand, "rename", name="人批的").json()["id"]
    assert client.post(f"{P}/{pending}/approve").status_code == 200  # AI 提议、人批准：也不带 via
    rows = {(x["objectId"], x["op"]): x for x in client.get(f"{PLANNER}/audit").json()["items"] if x["objectType"] == "projects"}
    assert rows[(pid, "create")]["via"] == "ai-direct" and rows[(pid, "update")]["via"] == "ai-direct"
    assert rows[(hand, "create")]["via"] is None and rows[(hand, "update")]["via"] is None


# ── 审核后补的 ──


def test_scoped_callers_cannot_delete_directly(client, world):
    """v2.74「四」：write 范围本来什么都能调；AI 拿着令牌直接调 DELETE 也得被拒，人的会话（没有范围头）照常。"""
    t, p, z = world["task"]["id"], world["project"]["id"], world["zone"]["id"]
    for kind, oid in (("tasks", t), ("projects", p), ("zones", z)):
        for scope in ("write", "read", "report"):
            r = client.delete(f"{PLANNER}/{kind}/{oid}", headers={"X-Nexus-Scope": scope})
            assert r.status_code == 403, (kind, scope, r.text)
    assert db().tasks.count_documents({"id": t}) == 1 and db().projects.count_documents({"id": p}) == 1
    denied = [x for x in audit_rows(outcome="denied") if x["op"] == "delete"]
    assert {x["objectId"] for x in denied} >= {t, p, z} and audit_rows(op="delete", outcome="applied") == []
    # import 里带删除（allowDelete）：带范围头的在任何写入之前就被拒；人照常
    empty = {"zones": [], "projects": [], "tasks": [], "dryRun": True, "allowDelete": True}
    for scope in ("write", "read"):
        assert client.post("/api/core/import", json=empty, headers={"X-Nexus-Scope": scope}).status_code == 403, scope
    assert client.post("/api/core/import", json={**empty, "allowDelete": False}, headers=WRITE).status_code == 200
    assert client.post("/api/core/import", json=empty).status_code == 200
    assert client.delete(f"{PLANNER}/tasks/{t}").status_code == 204  # 人自己删：照常


def test_a_pending_delete_proposal_cannot_be_turned_into_a_direct_delete(client, world):
    d = world["done"]["id"]
    switches(client)
    pending = change(client, "task", d, "delete")
    assert pending.status_code == 200 and pending.json()["status"] == "pending"
    r = change(client, "task", d, "delete", direct=True)
    assert r.status_code == 400, r.text
    assert db().tasks.count_documents({"id": d}) == 1
    assert db().activity_new_items.find_one({"id": pending.json()["id"]})["status"] == "pending"


def test_explicit_null_for_honeycomb_create_is_422(client):
    v = client.get(SET).json()["version"]
    body = {"tiers": False, "agentDirect": {"enabled": True, "windowsClassify": False, "honeycombRecords": False, "honeycombCreate": None}}
    assert client.put(SET, json=body, headers={"If-Match": f'"{v}"'}).status_code == 422


def test_direct_creates_are_capped_per_hour(client, world, monkeypatch):
    from app.modules.activity import new_items

    monkeypatch.setattr(new_items, "MAX_DIRECT_CREATES_PER_HOUR", 2)
    switches(client)
    p = world["project"]["id"]
    for name in ("一", "二"):
        assert post(client, "tasks", {"projectId": p, "name": name, "directApply": True}).status_code == 200
    r = post(client, "tasks", {"projectId": p, "name": "三", "directApply": True})
    assert r.status_code == 429, r.text
    assert db().tasks.count_documents({"projectId": p, "name": "三"}) == 0
    assert db().activity_new_items.count_documents({"name": "三"}) == 0  # 临时提议不留
    assert post(client, "tasks", {"projectId": p, "name": "三"}).json()["status"] == "pending"  # 提议不受这个上限管


def test_via_does_not_stick_after_a_direct_apply_that_failed(client, world, tokens):  # noqa: F811
    t = world["task"]["id"]
    switches(client)
    r = post(client, "changes", {"target": "task", "targetId": t, "op": "schedule", "plan": PLAN, "directApply": True}, headers={**WRITE, **AI_HEAD})
    assert r.status_code == 403, r.text  # 落地那一段里被 guard 拒了：出来以后标记必须复原
    assert client.patch(f"{PLANNER}/tasks/{t}", json={"name": "人改的"}).status_code == 200
    rows = audit_rows(objectId=t)
    assert rows[-1]["op"] == "update" and rows[-1]["outcome"] == "applied" and rows[-1]["via"] is None
    assert [x["via"] for x in rows if x["outcome"] == "denied"] == ["ai-direct"]
