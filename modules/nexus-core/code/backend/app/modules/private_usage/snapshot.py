"""私人用量随 ``export`` / ``restore`` 走（契约 v2.66「导出、导入与清空」）：``privateUsage``，每行一个 (date, clientKey)。"""

from __future__ import annotations

from datetime import date

from ...tenant import current as current_tenant
from ..planner.errors import InvalidInputError
from ..private_folders import paths
from . import repo


def export() -> list[dict]:
    return repo.list_all(current_tenant())


def _valid_day(raw: object) -> bool:
    try:
        return isinstance(raw, str) and date.fromisoformat(raw).isoformat() == raw
    except ValueError:
        return False


def check(raw_rows: list) -> list[dict]:
    rows = []
    for i, row in enumerate(raw_rows):
        ok = isinstance(row, dict) and _valid_day(row.get("date")) and isinstance(row.get("clientKey"), str) \
            and 1 <= len(row["clientKey"]) <= 128 and not paths.has_forbidden_char(row["clientKey"]) \
            and all(type(row.get(f)) is int and 0 <= row[f] <= 10**15 for f in repo.TOKEN_FIELDS)
        if not ok:
            raise InvalidInputError(f"privateUsage[{i}] 不合法（date / clientKey / 四个 0 到 10**15 的整数）")
        rows.append({k: row[k] for k in ("date", "clientKey", *repo.TOKEN_FIELDS)})
    if len({(r["date"], r["clientKey"]) for r in rows}) != len(rows):
        raise InvalidInputError("privateUsage 里 (date, clientKey) 重复")
    return rows


def has_any() -> bool:
    return repo.has_any(current_tenant())


def restore(rows: list[dict]) -> None:
    repo.restore_all(current_tenant(), rows)
