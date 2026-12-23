"""``agent_private_folder_switches`` 与 ``agent_private_folders`` 两个集合的存取（v2.66）。**本子边界只有本文件碰 mongo。**

两个集合都是新的，写读一律用 ``user`` 的精确值（没有「没有 user 字段」的老文档要照顾）。
"""

from __future__ import annotations

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from ...repo import get_db

_HIDE = {"_id": 0, "user": 0}
_ready = False


def _cols():
    global _ready
    db = get_db()
    switches, folders = db["agent_private_folder_switches"], db["agent_private_folders"]
    if not _ready:
        switches.create_index([("user", 1)], unique=True, name="uniq_user")
        folders.create_index([("user", 1), ("id", 1)], unique=True, name="uniq_user_id")
        folders.create_index([("user", 1), ("clientKey", 1), ("path", 1)], unique=True, name="uniq_user_key_path")
        _ready = True
    return switches, folders


def get_switch(user: str) -> dict | None:
    return _cols()[0].find_one({"user": user}, _HIDE)


def set_switch(user: str, allowed: bool, changed_at: str) -> None:
    _cols()[0].update_one({"user": user}, {"$set": {"allowed": allowed, "changedAt": changed_at}}, upsert=True)


def list_folders(user: str) -> list[dict]:
    return list(_cols()[1].find({"user": user}, _HIDE).sort([("requestedAt", 1), ("_id", 1)]))


def find_by_id(user: str, folder_id: str) -> dict | None:
    return _cols()[1].find_one({"user": user, "id": folder_id}, _HIDE)


def find_by_key_path(user: str, client_key: str, path: str) -> dict | None:
    return _cols()[1].find_one({"user": user, "clientKey": client_key, "path": path}, _HIDE)


def count_all(user: str) -> int:
    return _cols()[1].count_documents({"user": user})


def has_any(user: str) -> bool:
    switches, folders = _cols()
    return switches.count_documents({"user": user}, limit=1) > 0 or folders.count_documents({"user": user}, limit=1) > 0


def count_not_withdrawn(user: str) -> int:
    return _cols()[1].count_documents({"user": user, "status": {"$ne": "withdrawn"}})


def has_approved(user: str, client_key: str) -> bool:
    return _cols()[1].count_documents({"user": user, "clientKey": client_key, "status": "approved"}, limit=1) > 0


def insert_pending(user: str, doc: dict) -> bool:
    """False = 同一个 (clientKey, path) 已被别的并发请求抢先建了（唯一索引拦下）。"""
    try:
        _cols()[1].insert_one({**doc, "user": user})
    except DuplicateKeyError:
        return False
    return True


def reopen(user: str, folder_id: str, requested_at: str) -> dict | None:
    """rejected / withdrawn → pending；别的状态（含并发里已被改掉的）返回 None。"""
    return _cols()[1].find_one_and_update(
        {"user": user, "id": folder_id, "status": {"$in": ["rejected", "withdrawn"]}},
        {"$set": {"status": "pending", "requestedAt": requested_at, "decidedAt": None}},
        projection=_HIDE, return_document=ReturnDocument.AFTER)


def decide(user: str, folder_id: str, status: str, decided_at: str) -> dict | None:
    """withdrawn 的不动，返回 None（撤回与决定并发时撤回赢）。"""
    return _cols()[1].find_one_and_update(
        {"user": user, "id": folder_id, "status": {"$ne": "withdrawn"}},
        {"$set": {"status": status, "decidedAt": decided_at}},
        projection=_HIDE, return_document=ReturnDocument.AFTER)


def withdraw(user: str, folder_id: str) -> dict | None:
    return _cols()[1].find_one_and_update(
        {"user": user, "id": folder_id}, {"$set": {"status": "withdrawn"}},
        projection=_HIDE, return_document=ReturnDocument.AFTER)


def restore_all(user: str, switch: dict | None, folders: list[dict]) -> None:
    switches, col = _cols()
    if switch:
        switches.replace_one({"user": user}, {**switch, "user": user}, upsert=True)
    if folders:
        col.insert_many([{**f, "user": user} for f in folders])


# ── 唯一跨租户的读写（v2.72，只供管理端口的 team/private-folders）。别的函数一律只认一个 user。──


def list_pending_of_all_tenants_with_switch_on(limit: int) -> tuple[int, list[dict]]:
    """→ (总数, 最早的 limit 项)：开关开着的租户里所有 pending 的申请，``requestedAt`` 从早到晚。"""
    switches, folders = _cols()
    users = [d["user"] for d in switches.find({"allowed": True}, {"_id": 0, "user": 1})]
    query = {"user": {"$in": users}, "status": "pending"}
    rows = folders.find(query, {"_id": 0}).sort([("requestedAt", 1), ("_id", 1)]).limit(limit)
    return folders.count_documents(query), list(rows)
