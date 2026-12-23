"""员工删掉的分区、项目、任务留给管理员（契约 v2.68）：删的时候留一份，管理员看、恢复、清除。

留一份只在员工一边（``X-Nexus-Port`` 带了但不是 admin）；没有端口头（单端口的部署）什么也不留。
恢复整条链先查完、再动手写；并发的两次恢复撞唯一索引，后到的拿到 409，不会写出两份。
"""

from __future__ import annotations

from datetime import datetime, timezone

from pymongo.errors import DuplicateKeyError

from ...scope import caller
from . import audit, repo
from .before import DELETE_KEYS
from .errors import ForbiddenError, HasChildrenError, NotFoundError

TYPES = ("zones", "projects", "tasks")
LIST_LIMIT = 500
_ONE_LEVEL_UP = {"tasks": ("projects", "projectId"), "projects": ("zones", "zoneId")}
_LIVE_GETTER = {"zones": repo.get_zone, "projects": repo.get_project, "tasks": repo.get_task}


def require_admin_port() -> None:
    if not caller().admin_port:
        raise ForbiddenError("只有管理端口能做这件事")


def delete_keeping_a_copy(object_type: str, doc: dict) -> None:
    """删掉 ``doc`` 这个对象。员工一边的先原样存一份：存不进去就抛，对象还在。
    存和删之间它又被改过（并发的 PATCH）：以真正删掉的那份为准，再存一次。"""
    employee = caller().employee_port
    at = datetime.now(timezone.utc).isoformat()
    if employee:
        repo.keep_deleted(object_type, doc, at)
    gone = repo.take_by_id(object_type, doc["id"])
    if employee and gone is not None and gone != doc:
        repo.keep_deleted(object_type, gone, at)


def _name_of(object_type: str, object_id: str | None) -> str | None:
    """先在现有的对象里找，再在留下的里找。"""
    if not object_id:
        return None
    live = _LIVE_GETTER[object_type](object_id)
    if live is not None:
        return live["name"]
    kept = repo.get_deleted(object_type, object_id)
    return kept["document"]["name"] if kept else None


def listing() -> dict:
    items = []
    for row in repo.list_deleted(LIST_LIMIT):
        up = _ONE_LEVEL_UP.get(row["objectType"])
        parent_id = row["document"].get(up[1]) if up else None
        items.append({"objectType": row["objectType"], "objectId": row["objectId"], "name": row["document"]["name"],
                      "parentId": parent_id, "parentName": _name_of(up[0], parent_id) if up else None,
                      "deletedAt": row["deletedAt"], "document": row["document"]})
    return {"total": repo.count_deleted(), "items": items}


def _chain_to_restore(object_type: str, object_id: str) -> list[dict]:
    """要恢复的留存行，上一级在前。上一级两处都没有 → 409；同一个 id 现在又有了 → 409。"""
    row = repo.get_deleted(object_type, object_id)
    if row is None:
        raise NotFoundError(f"没有这个被删的对象：{object_type}/{object_id}")
    chain = [row]
    while True:
        if _LIVE_GETTER[row["objectType"]](row["objectId"]) is not None:
            raise HasChildrenError(f"{row['objectType']}/{row['objectId']} 现在又有了同一个 id，恢复不了")
        up = _ONE_LEVEL_UP.get(row["objectType"])
        parent_id = row["document"].get(up[1]) if up else None
        if not up or _LIVE_GETTER[up[0]](parent_id) is not None:
            return chain[::-1]
        row = repo.get_deleted(up[0], parent_id)
        if row is None:
            raise HasChildrenError(f"上一级 {up[0]}/{parent_id} 已经不在了（也没有留存），恢复不了")
        chain.append(row)


def restore(object_type: str, object_id: str, source: str) -> dict:
    chain = _chain_to_restore(object_type, object_id)
    for row in chain:
        doc = dict(row["document"])
        if row["objectType"] == "tasks":
            alive = {t["id"] for t in repo.by_ids("tasks", list(doc.get("dependsOn") or []))}
            doc["dependsOn"] = [d for d in doc.get("dependsOn") or [] if d in alive]
        try:
            repo.insert_one(row["objectType"], doc)
        except DuplicateKeyError:  # 并发里别人先放回去了
            raise HasChildrenError(f"{row['objectType']}/{row['objectId']} 现在又有了同一个 id，恢复不了") from None
        repo.remove_deleted(row["objectType"], row["objectId"])
        _audit(audit.OP_RESTORE, row, source)
    return {"restored": [{"objectType": r["objectType"], "objectId": r["objectId"], "name": r["document"]["name"]}
                         for r in chain]}


def purge(object_type: str, object_id: str, source: str) -> None:
    row = repo.get_deleted(object_type, object_id)
    if row is None or not repo.remove_deleted(object_type, object_id):
        raise NotFoundError(f"没有这个被删的对象：{object_type}/{object_id}")
    _audit(audit.OP_PURGE, row, source)


def _audit(op: str, row: dict, source: str) -> None:
    """v2.73：before 是那个对象的名字和上一级，同 delete。"""
    before = {key: row["document"].get(key) for key in DELETE_KEYS[row["objectType"]]}
    audit.record(actor="human", source=source, op=op, object_type=row["objectType"], object_id=row["objectId"],
                 high_risk=False, outcome=audit.OUTCOME_APPLIED, before=before)
