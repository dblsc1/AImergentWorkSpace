"""``session.completed`` / ``agent.run.completed`` → ``proj_lanes``（契约 v2.4「投影 proj_lanes」）。

一条事实 → 一条区间，给 ``views/lanes`` 画时间线。**本投影不求和、不进任何人的汇总**——
两种 kind 住一张表只为按时间区间一次查出来；谁也不许拿它算时长。

铁则同其余 handler：幂等（唯一约束 (user, key)）、只写自己的集合、不发事件；
坏载荷（时刻解析不了 / 不带偏移、时长非有限数或超 31 天、结束早于开始）静默跳过。
"""

from __future__ import annotations

from datetime import datetime, timedelta

from .. import repo
from .agent_daily_stats import applied_key

_MAX_SECONDS = 31 * 86400  # 同 agent_daily_stats：只拦坏载荷，不是业务规则


def _moment(raw) -> datetime | None:
    if not isinstance(raw, str):
        return None
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def _seconds(raw) -> int | None:
    # 纯比较、不转 float：NaN 两边都不成立、±Inf 与超大 int 都超上限（同 agent_daily_stats）
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not 0 < raw <= _MAX_SECONDS:
        return None
    return int(raw)


def _clean_phases(raw) -> list[dict]:
    """外部 source 也能写 agent.run.completed：形状不对的观测丢掉，别让一条坏事件炸了读端。"""
    out = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and _moment(item.get("at")) and isinstance(item.get("phase"), str):
            detail = item.get("detail")
            out.append({"at": item["at"], "phase": item["phase"],
                        **({"detail": detail} if isinstance(detail, str) else {})})
    return out


def _clean_interactions(raw) -> list[dict]:
    out = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or not _moment(item.get("at")):
            continue
        if item.get("kind") == "reply":
            out.append({"kind": "reply", "at": item["at"]})
        elif item.get("kind") == "attend" and _moment(item.get("until")):
            out.append({"kind": "attend", "at": item["at"], "until": item["until"]})
    return out


def _clean_segments(raw) -> list[dict]:
    """v2.48 ``segments``（只算以后）：每段一个去向与起止；有一段不合格就整份丢（按整条运行当一个去向）。"""
    out = []
    for item in raw if isinstance(raw, list) else []:
        if not (isinstance(item, dict) and isinstance(item.get("projectId"), str) and item["projectId"]
                and _moment(item.get("startAt")) and _moment(item.get("endAt"))):
            return []
        out.append({"projectId": item["projectId"], "taskId": item["taskId"] if isinstance(item.get("taskId"), str) else None,
                    "startAt": item["startAt"], "endAt": item["endAt"]})
    return out


_TOKEN_FIELDS = ("input", "cachedInput", "output", "reasoningOutput")


def _clean_tokens(raw) -> dict | None:
    """v2.63 ``tokens``：四个非负整数；形状不对的当没有（外部 source 也能写这类事件）。"""
    if not (isinstance(raw, dict) and all(type(raw.get(f)) is int and raw[f] >= 0 for f in _TOKEN_FIELDS)):
        return None
    return {f: raw[f] for f in _TOKEN_FIELDS}


def handle(envelope: dict) -> None:
    subject = envelope.get("subject") or {}
    data = envelope.get("data") or {}
    start = _moment(data.get("startAt"))
    seconds = _seconds(data.get("durationSeconds"))
    if start is None or seconds is None:
        return
    doc = {
        "user": envelope["user"],
        "key": applied_key(envelope),
        "startAt": start,
        "taskId": subject.get("task"),
        "projectId": subject.get("project"),
        "durationSeconds": seconds,
    }
    if envelope.get("type") == "session.completed":
        end = _moment(envelope.get("time"))  # endAt = 事件 time
        if end is None or end < start:
            return
        # v2.39 views/history 要：这一段的事件 id、窗口块名（activity-block 的 ai.block；旧行没有这两列，读成 null，重建后补齐）
        block = (envelope.get("ai") or {}).get("block") if isinstance(envelope.get("ai"), dict) else None
        doc.update(kind="session", endAt=end, mode=data.get("mode") or "do", source=envelope.get("source"),
                   eventId=envelope.get("id"),
                   **({"block": block["blockKey"]} if isinstance(block, dict) and isinstance(block.get("blockKey"), str) else {}))
    else:
        dedupe = envelope.get("dedupeKey") or ""
        doc.update(
            kind="run", endAt=start + timedelta(seconds=seconds),
            runId=dedupe.removeprefix("agent:"),
            agent=data.get("agent"), tool=data.get("tool"), model=data.get("model"),
            label=data.get("label"), outcome=data.get("outcome"),
            # v2.18：外部 source 也能写这类事件，形状不对的当没有
            beatSource=data["beatSource"] if isinstance(data.get("beatSource"), str) else None,
            beatCount=data["beatCount"] if type(data.get("beatCount")) is int else None,
            phases=_clean_phases(data.get("phases")),
            interactions=_clean_interactions(data.get("interactions")),
            **({"segments": segments} if (segments := _clean_segments(data.get("segments"))) else {}),
            **({"unverified": True} if data.get("unverified") is True else {}),  # v2.19：匿名开的运行
            **({"tokens": tokens} if (tokens := _clean_tokens(data.get("tokens"))) else {}),  # v2.63：用量总数
        )
    repo.apply_lane(doc)


def handle_reassign(envelope: dict) -> None:
    """吃一条已落库的 ``session.reassigned``（契约 v2.11）：换那一段的 taskId / projectId，其余不动。"""
    data = envelope.get("data") or {}
    subject = envelope.get("subject") or {}
    session = data.get("session")
    seq = data.get("seq")
    if (
        type(seq) is not int or not isinstance(session, dict)
        or not isinstance(session.get("source"), str) or not isinstance(session.get("dedupeKey"), str)
    ):
        return
    repo.reassign_lane(envelope["user"], applied_key(session), subject.get("task"), subject.get("project"), seq)


def handle_place(envelope: dict) -> None:
    """吃一条已落库的 ``agent.run.placed``（v2.44）：换那条运行的 taskId / projectId。在跑的运行没有抄录，不动。"""
    run, subject = (envelope.get("data") or {}).get("run"), envelope.get("subject") or {}
    if isinstance(run, dict) and isinstance(run.get("source"), str) and isinstance(run.get("dedupeKey"), str):
        repo.place_lane(envelope["user"], applied_key(run), subject.get("task"), subject.get("project"))


def handle_void(envelope: dict) -> None:
    """吃一条已落库的 ``session.voided``（契约 v2.38）：那一段不再进时间线。"""
    session = (envelope.get("data") or {}).get("session")
    if isinstance(session, dict) and isinstance(session.get("source"), str) and isinstance(session.get("dedupeKey"), str):
        repo.delete_lane(envelope["user"], applied_key(session))


def read_lanes(user: str, kind: str, start: datetime, end: datetime, limit: int, **kw) -> list[dict]:
    """views 的指定读路径（v2.4 ``views/lanes``）；``fields`` / ``run_ids`` 见 ``repo.read_lanes``。"""
    return repo.read_lanes(user, kind, start, end, limit, **kw)
