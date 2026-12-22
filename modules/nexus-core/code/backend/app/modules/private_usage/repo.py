"""``agent_private_usage`` 集合的存取（v2.66）。**本子边界只有本文件碰 mongo。**

每 ``(user, date, clientKey)`` 一份，四个 token 数各存历来最大值（原子 ``$max``，并发不丢）。
写一律用 ``user`` 的精确值；读用 ``scope()``（``u_local`` 同时认没有 user 字段的老文档）。
"""

from __future__ import annotations

from pymongo.errors import DuplicateKeyError

from ...repo import get_db
from ...tenant import scope

TOKEN_FIELDS = ("input", "cachedInput", "output", "reasoningOutput")
_ready = False


def _col():
    global _ready
    col = get_db()["agent_private_usage"]
    if not _ready:
        col.create_index([("user", 1), ("date", 1), ("clientKey", 1)], unique=True, name="uniq_day_key")
        _ready = True
    return col


def raise_to(user: str, date: str, client_key: str, tokens: dict[str, int]) -> None:
    key = {"user": user, "date": date, "clientKey": client_key}
    try:
        _col().update_one(key, {"$max": tokens}, upsert=True)
    except DuplicateKeyError:  # 两个请求同时新建这一行：输的那个再来一次，这回行已经在了
        _col().update_one(key, {"$max": tokens}, upsert=True)


def has_client_key(user: str, client_key: str) -> bool:
    return _col().count_documents({"user": user, "clientKey": client_key}, limit=1) > 0


def count_client_keys(user: str) -> int:
    return len(_col().distinct("clientKey", {"user": user}))


def per_day(date_from: str, date_to: str) -> list[dict]:
    """区间内每天各 clientKey 的合计，按日期升序（字符串日期可直接比较）。"""
    pipeline = [
        {"$match": {**scope(), "date": {"$gte": date_from, "$lte": date_to}}},
        {"$group": {"_id": "$date", **{f: {"$sum": f"${f}"} for f in TOKEN_FIELDS}}},
        {"$sort": {"_id": 1}},
    ]
    return [{"date": row["_id"], "tokens": {f: int(row[f]) for f in TOKEN_FIELDS}} for row in _col().aggregate(pipeline)]


def list_all(user: str) -> list[dict]:
    return list(_col().find({"user": user}, {"_id": 0, "user": 0}).sort([("date", 1), ("clientKey", 1)]))


def has_any(user: str) -> bool:
    return _col().count_documents({"user": user}, limit=1) > 0


def restore_all(user: str, rows: list[dict]) -> None:
    if rows:
        _col().insert_many([{**r, "user": user} for r in rows])
