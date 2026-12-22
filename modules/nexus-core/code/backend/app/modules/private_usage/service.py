"""私人文件夹只报用量（契约 v2.65）。cockpit 不存任何文件夹信息，也不和运行、项目对账。"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from ...tenant import current as current_tenant
from ..planner.errors import UnprocessableError
from . import repo

#: 日期往前最多这么多天；往后最多 1 天（上报方的本地日可能比 UTC 日早一天）
MAX_DAYS_BACK = 31
MAX_SPAN_DAYS = 92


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
    return {"declared": repo.any_declared(), "tokens": _sum(days), "days": days}


def report(day: str, client_key: str, declared: bool, tokens: dict[str, int]) -> dict:
    when = parse_day(day, "date")
    today = _utc_today()
    if when > today + timedelta(days=1) or when < today - timedelta(days=MAX_DAYS_BACK):
        raise UnprocessableError(f"date 要在最近 {MAX_DAYS_BACK} 天内、且不晚于明天：{day!r}")
    user = current_tenant()
    repo.raise_to(user, day, client_key, tokens)
    repo.set_declared(user, client_key, declared, datetime.now(timezone.utc))
    one_day = repo.per_day(day, day)
    return {"date": day, "declared": repo.any_declared(),
            "tokens": one_day[0]["tokens"] if one_day else _sum([])}
