"""v2.68–v2.70 测试的共用常量与小工具。"""

from __future__ import annotations

API = "/api/core"
PLANNER = f"{API}/planner"
DELETED = f"{PLANNER}/deleted"
EMP = {"X-Nexus-Port": "employee"}
ADM = {"X-Nexus-Port": "admin"}
A = {"X-Nexus-Tenant": "ch_aaaa"}
B = {"X-Nexus-Tenant": "ch_bbbb"}


def db():
    from app.repo import get_db  # noqa: PLC0415

    return get_db()


def mk(client, kind, headers=None, **body):
    resp = client.post(f"{PLANNER}/{kind}", json=body, headers=headers or {})
    assert resp.status_code == 200, resp.text
    return resp.json()


def tree(client, headers=None, tasks=1):
    """一个分区 / 一个项目 / n 个任务。"""
    zone = mk(client, "zones", headers, name="分区甲")
    project = mk(client, "projects", headers, zoneId=zone["id"], name="项目乙")
    return zone, project, [mk(client, "tasks", headers, projectId=project["id"], name=f"任务{i}") for i in range(tasks)]


def kept(headers=None) -> list[dict]:
    """planner_deleted 里当前租户（默认 u_local）的行。"""
    user = (headers or {}).get("X-Nexus-Tenant", "u_local")
    return list(db()["planner_deleted"].find({"user": user}, {"_id": 0}))


def audit_rows(**query) -> list[dict]:
    return list(db()["planner_audit"].find(query, {"_id": 0}).sort("seq", 1))
