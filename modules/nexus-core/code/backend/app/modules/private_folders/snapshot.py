"""私人文件夹清单随 ``export`` / ``restore`` 走（契约 v2.66「导出、导入与清空」）：``privateFolderSwitch``、``privateFolders``。

恢复先整批校验、通过了才写；校验用的规则与线上同一套（路径规整、状态取值）。
"""

from __future__ import annotations

import re
from datetime import datetime

from ...tenant import current as current_tenant
from ..planner.errors import InvalidInputError
from . import paths, repo
from .service import MAX_FOLDERS, MAX_FOLDERS_EVER

STATUSES = ("pending", "approved", "rejected", "withdrawn")
_ID = re.compile("[0-9a-f]{1,64}")  # 线上发的是 uuid4().hex


def export() -> tuple[dict | None, list[dict]]:
    return repo.get_switch(current_tenant()), repo.list_folders(current_tenant())


def _iso(value: object) -> bool:
    try:
        return isinstance(value, str) and datetime.fromisoformat(value) is not None
    except ValueError:
        return False


def _check_folder(i: int, row: object) -> dict:
    ok = isinstance(row, dict) and all(isinstance(row.get(k), str) and row[k] for k in ("id", "path", "clientKey"))
    ok = ok and _ID.fullmatch(row["id"]) is not None and isinstance(row.get("status"), str) and row["status"] in STATUSES
    ok = ok and len(row["clientKey"]) <= 128 and not paths.has_forbidden_char(row["clientKey"])
    ok = ok and _iso(row.get("requestedAt")) and (row.get("decidedAt") is None or _iso(row["decidedAt"]))
    if ok:
        try:
            ok = paths.normalize(row["path"]) == row["path"]
        except ValueError:
            ok = False
    if not ok:
        raise InvalidInputError(f"privateFolders[{i}] 不合法（id / path / clientKey / status / requestedAt / decidedAt）")
    return {k: row[k] for k in ("id", "path", "clientKey", "status", "requestedAt", "decidedAt")}


def check(raw_switch: object, raw_folders: list) -> tuple[dict | None, list[dict]]:
    switch = None
    if raw_switch is not None:
        if not (isinstance(raw_switch, dict) and isinstance(raw_switch.get("allowed"), bool) and _iso(raw_switch.get("changedAt"))):
            raise InvalidInputError("privateFolderSwitch 不合法（allowed 要是布尔、changedAt 要是时间）")
        switch = {"allowed": raw_switch["allowed"], "changedAt": raw_switch["changedAt"]}
    folders = [_check_folder(i, row) for i, row in enumerate(raw_folders)]
    if len({f["id"] for f in folders}) != len(folders) or len({(f["clientKey"], f["path"]) for f in folders}) != len(folders):
        raise InvalidInputError("privateFolders 里 id 或 (clientKey, path) 重复")
    if len(folders) > MAX_FOLDERS_EVER:
        raise InvalidInputError(f"privateFolders 超过 {MAX_FOLDERS_EVER} 项")
    if sum(f["status"] != "withdrawn" for f in folders) > MAX_FOLDERS:
        raise InvalidInputError(f"privateFolders 里不是 withdrawn 的超过 {MAX_FOLDERS} 项")
    return switch, folders


def demote(folders: list[dict]) -> list[dict]:
    """员工一边恢复：批准不是员工能带进来的东西，一律回到待批（withdrawn 不动）。"""
    return [f if f["status"] == "withdrawn" else {**f, "status": "pending", "decidedAt": None} for f in folders]


def has_any() -> bool:
    return repo.has_any(current_tenant())


def restore(switch: dict | None, folders: list[dict]) -> None:
    repo.restore_all(current_tenant(), switch, folders)
