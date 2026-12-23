"""``agent_report_latest`` 集合的存取（v2.70）：每个租户一条 ``{user, at}``，只增不减。**本子边界只有本文件碰 mongo。**"""

from __future__ import annotations

from datetime import datetime, timezone

from ...repo import get_db

_ready = False


def _col():
    global _ready
    col = get_db()["agent_report_latest"]
    if not _ready:
        col.create_index([("user", 1)], unique=True, name="uniq_user")
        _ready = True
    return col


def advance(user: str, at: datetime) -> None:
    """``$max``：并发的两次上报谁晚谁留下，时刻不会倒退。"""
    _col().update_one({"user": user}, {"$max": {"at": at}}, upsert=True)


def latest(user: str) -> str | None:
    doc = _col().find_one({"user": user}, {"_id": 0, "at": 1})
    return doc["at"].replace(tzinfo=timezone.utc).isoformat() if doc else None
