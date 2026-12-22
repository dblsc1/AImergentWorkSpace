"""私人文件夹只报用量（契约 v2.66）。cockpit 不存任何文件夹内容，也不和运行、项目对账。

``POST`` 只在员工一边、且这个租户此刻有算数的文件夹带着这个 clientKey 才收。
并发：「最多 20 个 clientKey」是先数后写，并发下可能多出一两个，不加锁。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from ...tenant import current as current_tenant
from ..planner.errors import ForbiddenError, UnprocessableError
from ..private_folders import service as folders
from . import repo

#: 日期往前最多这么多天；往后最多 1 天（上报方的本地日可能比 UTC 日早一天）
MAX_DAYS_BACK = 31
MAX_SPAN_DAYS = 92
MAX_CLIENT_KEYS = 20


def _utc_today() -> date:
    return datetime.now(timezone.utc).date()


def parse_day(raw: str, name: str) -> date:
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise UnprocessableError(f"{name} 不是日期：{raw!r}") from exc


def _sum(days: list[dict]) -> dict[str, int]:
    return {f: sum(d["tokens"][f] for d in days) for f in repo.TOKEN_FIELDS}


def read(date_from: str | None, date_to: str | None) -> dict:
    today = _utc_today()
    start = parse_day(date_from, "from") if date_from else today
    end = parse_day(date_to, "to") if date_to else today
    if start > end:
        raise UnprocessableError("from 不能晚于 to")
    if (end - start).days + 1 > MAX_SPAN_DAYS:
        raise UnprocessableError(f"区间最多 {MAX_SPAN_DAYS} 天")
    days = repo.per_day(start.isoformat(), end.isoformat())
    return {"tokens": _sum(days), "days": days}


def report(day: str, client_key: str, tokens: dict[str, int]) -> dict:
    folders.require_employee_side()
    if not folders.counts_for(client_key):
        raise ForbiddenError("这台机器没有管理员批准的私人文件夹，不收私人用量")
    when = parse_day(day, "date")
    today = _utc_today()
    if when > today + timedelta(days=1) or when < today - timedelta(days=MAX_DAYS_BACK):
        raise UnprocessableError(f"date 要在最近 {MAX_DAYS_BACK} 天内、且不晚于明天：{day!r}")
    user = current_tenant()
    if not repo.has_client_key(user, client_key) and repo.count_client_keys(user) >= MAX_CLIENT_KEYS:
        raise UnprocessableError(f"一个账号最多 {MAX_CLIENT_KEYS} 台机器（clientKey）报私人用量")
    repo.raise_to(user, day, client_key, tokens)
    one_day = repo.per_day(day, day)
    return {"date": day, "tokens": one_day[0]["tokens"] if one_day else _sum([])}
