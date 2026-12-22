"""``agent_private_usage`` 与 ``agent_private_declared`` 两个集合的存取（v2.65）。**本子边界只有本文件碰 mongo。**

``agent_private_usage``：每 ``(user, date, clientKey)`` 一份，四个 token 数各存历来最大值（原子 ``$max``，并发不丢）。
``agent_private_declared``：每 ``(user, clientKey)`` 一份，最近一次的 ``declared`` 与服务端收到的时刻。
写一律用 ``user`` 的精确值；读用 ``scope()``（``u_local`` 同时认没有 user 字段的老文档）。
"""

from __future__ import annotations

from datetime import datetime

from ...repo import get_db
from ...tenant import scope

TOKEN_FIELDS = ("input", "cachedInput", "output", "reasoningOutput")
_ready = False


def _cols():
    global _ready
    db = get_db()
    usage, declared = db["agent_private_usage"], db["agent_private_declared"]
    if not _ready:
        usage.create_index([("user", 1), ("date", 1), ("clientKey", 1)], unique=True, name="uniq_day_key")
        declared.create_index([("user", 1), ("clientKey", 1)], unique=True, name="uniq_key")
        _ready = True
    return usage, declared


def raise_to(user: str, date: str, client_key: str, tokens: dict[str, int]) -> None:
    usage, _ = _cols()
    usage.update_one({"user": user, "date": date, "clientKey": client_key}, {"$max": tokens}, upsert=True)


def set_declared(user: str, client_key: str, declared: bool, received_at: datetime) -> None:
    _, col = _cols()
    col.update_one({"user": user, "clientKey": client_key},
                   {"$set": {"declared": declared, "receivedAt": received_at}}, upsert=True)


def any_declared() -> bool:
    _, col = _cols()
    return col.count_documents({**scope(), "declared": True}, limit=1) > 0


def per_day(date_from: str, date_to: str) -> list[dict]:
    """区间内每天各 clientKey 的合计，按日期升序（字符串日期可直接比较）。"""
    usage, _ = _cols()
    pipeline = [
        {"$match": {**scope(), "date": {"$gte": date_from, "$lte": date_to}}},
        {"$group": {"_id": "$date", **{f: {"$sum": f"${f}"} for f in TOKEN_FIELDS}}},
        {"$sort": {"_id": 1}},
    ]
    return [{"date": row["_id"], "tokens": {f: int(row[f]) for f in TOKEN_FIELDS}} for row in usage.aggregate(pipeline)]
