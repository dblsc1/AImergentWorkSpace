"""审计的 ``before``（契约 v2.69、v2.73）：这次写入之前，被改的那几个字段 / 被删的那个对象长什么样。"""

from __future__ import annotations

from . import audit, repo

_GETTER = {"zones": repo.get_zone, "projects": repo.get_project, "tasks": repo.get_task}
#: 删之前留下的名字和上一级（restore / purge 的 before 同，v2.73）
DELETE_KEYS = {"zones": ("name",), "projects": ("name", "zoneId"), "tasks": ("name", "projectId")}


def before_of(op: str, object_type: str, entity_id: str | None, changes: dict) -> dict:
    """update：``name`` 加上 ``changes`` 里每个键的旧值；delete：名字和上一级；其余、没给 id、对象不在：``{}``。"""
    if entity_id is None or op not in (audit.OP_UPDATE, audit.OP_DELETE) or object_type not in _GETTER:
        return {}
    current = _GETTER[object_type](entity_id)
    if current is None:
        return {}
    keys = DELETE_KEYS[object_type] if op == audit.OP_DELETE else ("name", *changes)
    return {key: current.get(key) for key in keys}
