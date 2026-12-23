"""私人文件夹清单的规则（契约 v2.66）：谁能做什么、状态怎么走、什么算数。

管理端口只信 ``scope.caller().admin_port``（网关的 ``X-Nexus-Port``）。每个入口先判端口、再判别的，全部拒绝都是 403。
只增不删：新建第 201 项（撤回的也算）→ 422，已有的再申请不受限。
并发：同一个 (clientKey, path) 靠唯一索引收成一项；「最多 50 项」是先数后写，并发下可能多出一两项，不加锁。
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from ...scope import caller
from ...tenant import as_tenant, current as current_tenant
from ..planner.errors import ForbiddenError, HasChildrenError, NotFoundError, UnprocessableError
from . import paths, repo

MAX_FOLDERS = 50
#: 撤回的也算在内的硬上限：撤回的永不删除，没有它清单可以无限涨
MAX_FOLDERS_EVER = 200
#: 并发里见了 reopen 落空后最多回头看几次（每次都是别的请求刚改了它）
_RETRIES = 3


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def require_admin_port() -> None:
    if not caller().admin_port:
        raise ForbiddenError("只有管理端口能做这件事")


def require_employee_side() -> None:
    if caller().admin_port:
        raise ForbiddenError("管理端口不能替员工做这件事")


def is_allowed() -> bool:
    switch = repo.get_switch(current_tenant())
    return bool(switch) and switch.get("allowed") is True


def counts_for(client_key: str) -> bool:
    """这个租户此刻有没有「算数」的文件夹（开关开着且有一项 approved）带着这个 clientKey。"""
    return is_allowed() and repo.has_approved(current_tenant(), client_key)


def read() -> dict:
    user = current_tenant()
    return {"allowed": is_allowed(), "folders": repo.list_folders(user)}


def set_allowed(allowed: bool) -> dict:
    require_admin_port()
    repo.set_switch(current_tenant(), allowed, _now())
    return {"allowed": allowed}


def _check_room(user: str) -> None:
    if repo.count_not_withdrawn(user) >= MAX_FOLDERS:
        raise UnprocessableError(f"最多 {MAX_FOLDERS} 个文件夹（撤回的不算）")


def request_folder(path: str, client_key: str) -> tuple[dict, bool]:
    """→ (那一项, 是否新建)。"""
    require_employee_side()
    user = current_tenant()
    if not is_allowed():
        raise ForbiddenError("管理员还没有允许这个账号使用私人文件夹")
    path = paths.normalize(path)
    if paths.has_forbidden_char(client_key):
        raise UnprocessableError("clientKey 含控制字符或孤立代理码点")
    for _ in range(_RETRIES):
        found = repo.find_by_key_path(user, client_key, path)
        if found is None:
            _check_room(user)
            if repo.count_all(user) >= MAX_FOLDERS_EVER:
                raise UnprocessableError(f"一个账号最多 {MAX_FOLDERS_EVER} 个文件夹记录（撤回的也算）")
            doc = {"id": uuid4().hex, "path": path, "clientKey": client_key, "status": "pending",
                   "requestedAt": _now(), "decidedAt": None}
            if repo.insert_pending(user, doc):
                return doc, True
            continue  # 被并发的同一请求抢先了：回头当「已有」处理
        if found["status"] in ("pending", "approved"):
            return found, False
        if found["status"] == "withdrawn":
            _check_room(user)
        reopened = repo.reopen(user, found["id"], _now())
        if reopened is not None:
            return reopened, False
    raise HasChildrenError("这个文件夹正被同时修改，请稍后再试")


def withdraw(folder_id: str) -> dict:
    require_employee_side()
    folder = repo.withdraw(current_tenant(), folder_id)
    if folder is None:
        raise NotFoundError("没有这个文件夹")
    return folder


def decide(folder_id: str, decision: str) -> dict:
    require_admin_port()
    user = current_tenant()
    folder = repo.find_by_id(user, folder_id)
    if folder is None:
        raise NotFoundError("没有这个文件夹")
    if folder["status"] == decision:
        return folder
    decided = repo.decide(user, folder_id, decision, _now())
    if decided is None:
        raise HasChildrenError("这个文件夹已被员工撤回，不能再决定")
    return decided


LIST_LIMIT = 500


def list_pending_across_tenants() -> dict:
    """v2.72：管理员一处看全所有员工待批准的申请（不看 X-Nexus-Tenant）。"""
    require_admin_port()
    total, rows = repo.list_pending_of_all_tenants_with_switch_on(LIST_LIMIT)
    keep = ("user", "id", "path", "clientKey", "requestedAt")
    return {"total": total, "items": [{k: row[k] for k in keep} for row in rows]}


def decide_in_tenant(user: str, folder_id: str, decision: str) -> dict:
    """v2.72：在 ``user`` 这个租户里做 v2.66 的那个决定（同一份 ``decide``）。"""
    require_admin_port()
    with as_tenant(user):
        return {**decide(folder_id, decision), "user": user}
