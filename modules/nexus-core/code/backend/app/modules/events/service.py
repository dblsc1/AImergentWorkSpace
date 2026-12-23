"""事实唯一写入口：校验 → 盖 ``recordedAt`` → 防重 → 落库 → 触发 projector。

全系统只有这一条写事件的路——timer.stop 也从这里走，
不许绕过校验与防重直写 ``events`` 集合。**唯一例外**是快照恢复的
``restore_bulk``（契约 v1.9）：它搬的是另一个实例的同一份台账，信封校验挪到
``check_restore_envelopes`` 整批先过，防重照旧走唯一索引。

四条规范性语义（contract.md IngestOut，逐条对应实现）：

1. 防重按 ``dedupeKey`` 不是 ``id`` —— 见 ``repo.py`` 的唯一索引。
2. 重复不是错误 —— 命中防重计入 ``duplicate``，HTTP 层照样 200。
3. ``recordedAt`` 服务端盖章 —— 客户端填了也**覆盖**（B6）；``time`` 用客户端的。
4. 部分失败不整批回滚 —— 校验不过的进 ``rejected``，合法的照常落库。

未知 ``type`` 静默忽略（B8/Postel）：**照常落库**（它是别人订阅的开放标准），
只是 DISPATCH 表没有它的 handler，投影不动。

档案读端（``list_events``，contract.md v0.6）与全量读出（``iter_all_events``，
契约「投影重建」v0.9）是本文件仅有的两个读函数：只读、不碰 ``ingest``、
不碰 DISPATCH 表——人类要求「events 不准动」指的是写入侧。
"""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import ValidationError

from ...config import LOCAL_USER
from ...scope import caller
from ...tenant import current as current_tenant
from ..projector import registry
from . import repo
from .schemas import Envelope, IngestOut, RejectedItem

SESSION_TYPE = "session.completed"
#: v2.11 改挂事实（契约「改挂未分类时间」）。**只由 ``timer/reassign.py`` 经 ``ingest(internal=True)`` 写**：
#: 公开入口对设备令牌 / 外部 source 开放，放行就绕过了「只有人能改挂」与链的连续性。
REASSIGNED_TYPE = "session.reassigned"
#: 改挂端点写台账用的 source。公开入口同样不收自称它的信封（不论 type）：防重身份是 (user, source, dedupeKey)，
#: 放行的话一条别的类型的外部事件能先占住 ``reassign:<段>:<n>``，那一段就再也改挂不了。
REASSIGN_SOURCE = "session-reassign"

#: v2.38 作废事实（契约「三级分类」四）。同样**只由服务端自己的对账经 ``ingest(internal=True)`` 写**：
#: 公开入口拒收 ``session.voided`` 与自称 ``activity-block`` 的信封（该 source 的防重身份只属于对账），外部信封里的 ``ai.block`` 不落库。
VOIDED_TYPE = "session.voided"
BLOCK_SOURCE = "activity-block"

#: v2.44 代理去向事实（契约 hive.stage.v1「三」）。同样**只由 ``timer/agent_place.py`` 经 ``ingest(internal=True)`` 写**。
PLACED_TYPE = "agent.run.placed"
PLACE_SOURCE = "agent-place"
AGENT_RUN_TYPE, AGENT_RUN_SOURCE = "agent.run.completed", "agent-hook"

#: 读端现算的键（v2.11）：只从改挂链来。信封 ``extra="allow"``，客户端自带的同名键入口摘掉、读端不认。
CURRENT_SUBJECT = "currentSubject"
#: 服务端「自动记录」（v2.14）写事实用的 source。公开入口上自称它的信封，``ai.auto`` 摘掉——那是改挂的判据之一，
#: 只有服务端自己写的才作数（别的 source 自报 ``ai.auto`` 是开放标准允许的，原样留）。
_AUTO_SOURCE = "activity-confirmed"

_ARCHIVE_DEFAULT_LIMIT = 100
_ARCHIVE_MAX_LIMIT = 1000


class InvalidQueryError(ValueError):
    """档案读端的 ``from``/``to`` 不是合法 ISO8601 → 400。消息必须指名道姓。"""


def _now_iso() -> str:
    """服务端时钟，ISO8601 带时区。``recordedAt`` 的唯一来源。"""
    return datetime.now(timezone.utc).isoformat()


def _reason(exc: ValidationError) -> str:
    """把 pydantic 错误压成一行人话：缺什么、哪个字段错在哪。"""
    parts = []
    for err in exc.errors()[:3]:
        loc = ".".join(str(p) for p in err["loc"]) or "<root>"
        if err["type"] == "missing":
            parts.append(f"缺少必填字段 {loc}")
        else:
            parts.append(f"{loc}: {err['msg']}")
    return "；".join(parts)


def ingest(payload: dict | list, *, internal: bool = False) -> IngestOut:
    """单条或数组。返回 IngestOut；HTTP 状态码永远由 router 给 200——
    拒绝逐条写进 ``rejected``，重复逐条计入 ``duplicate``，都不是 4xx。
    ``internal`` = 信封是服务端自己组的（改挂端点、补登 / 确认 / 自动记录），不是从公开入口进来的：
    ``session.reassigned`` 从别处来一律拒（v2.11）；服务端才能写的标记从别处来一律摘掉（见 ``_AUTO_SOURCE``）。
    """
    items = payload if isinstance(payload, list) else [payload]
    accepted = 0
    duplicate = 0
    rejected: list[RejectedItem] = []

    for index, raw in enumerate(items):
        try:
            envelope = Envelope.model_validate(raw)
        except ValidationError as exc:
            rejected.append(RejectedItem(index=index, reason=_reason(exc)))
            continue
        if not internal and (envelope.type == REASSIGNED_TYPE or envelope.source == REASSIGN_SOURCE):
            rejected.append(RejectedItem(index=index, reason=(
                f"{REASSIGNED_TYPE} / source {REASSIGN_SOURCE!r} 只能经 "
                f"POST /api/core/sessions/{{eventId}}/reassign 写（契约 v2.11）")))
            continue

        if not internal and (envelope.type == VOIDED_TYPE or envelope.source == BLOCK_SOURCE):
            rejected.append(RejectedItem(index=index, reason=(
                f"{VOIDED_TYPE} / source {BLOCK_SOURCE!r} 只由服务端的窗口块对账写（契约 v2.38），公开入口不收")))
            continue

        if not internal and (envelope.type == PLACED_TYPE or envelope.source == PLACE_SOURCE):
            rejected.append(RejectedItem(index=index, reason=(
                f"{PLACED_TYPE} / source {PLACE_SOURCE!r} 只能经 POST /api/core/agents/{{runId}}/place 写（契约 v2.44）")))
            continue

        if not internal and caller().employee_port and (
                envelope.type == AGENT_RUN_TYPE or envelope.source == AGENT_RUN_SOURCE):
            rejected.append(RejectedItem(index=index, reason=(
                f"{AGENT_RUN_TYPE} / source {AGENT_RUN_SOURCE!r} 在分了管理端口和员工端口的部署里"
                f"只由上报接口 POST /api/core/agents/... 产生（契约 v2.71）")))
            continue

        doc = envelope.model_dump()  # extra="allow"：未知字段原样保留（B9）
        doc.pop(CURRENT_SUBJECT, None)  # 例外：读端现算的键不落库，谁带来的都一样
        if not internal and doc["source"] == _AUTO_SOURCE and isinstance(doc.get("ai"), dict):
            doc["ai"] = {k: v for k, v in doc["ai"].items() if k not in ("auto", "report")}  # 出处只能由本服务盖
        if not internal and isinstance(doc.get("ai"), dict):
            doc["ai"] = {k: v for k, v in doc["ai"].items() if k != "block"}  # v2.38：窗口块的出处只能由对账盖
        doc["recordedAt"] = _now_iso()  # 服务端盖章；客户端给的值在这里被覆盖（B6）
        # 租户同样服务端盖章（v2.0）：信封里的 user 客户端必须照填（信封校验不放宽），
        # 但落库的是网关认定的租户——否则一个租户能往另一个租户的台账里写事实。
        doc["user"] = current_tenant()

        if repo.append_if_absent(doc):
            accepted += 1
            # 落库成功后**同请求内**按 DISPATCH 表更新投影（contract.md）。
            # handler 幂等、只写自己的投影集合、禁止发新事件。
            registry.dispatch(doc)
        else:
            duplicate += 1

    return IngestOut(accepted=accepted, duplicate=duplicate, rejected=rejected)


def find_by_dedupe(user: str, source: str, dedupe_key: str) -> dict | None:
    """按 ``(user, source, dedupeKey)`` 取回已落库的那一条——供调用方在
    ``ingest`` 命中防重后回显「原来那条」（如 timer.backfill 的
    ``duplicate:true`` 响应）。**只读**，不碰 ``ingest``、不碰 DISPATCH 表。

    跨子边界只准调本文件的公开函数：本函数是 ``repo.
    find_by_dedupe`` 的窄封装，理由与 ``list_events``/``iter_all_events``
    这两个既有只读函数一致——``events/repo.py`` 是唯一碰 mongo 的地方。
    """
    return repo.find_by_dedupe(user, source, dedupe_key)


# ------------------------------------------------------------- 改挂后的当前归属（v2.11）


def _identity(user, event_id, source, dedupe_key) -> tuple | None:
    """一段计时的身份：租户 + 事件 id + 入口的防重身份 (source, dedupeKey)。事件 id 不唯一（外部 source 可以
    再投一条同 id 的段），所以改挂只认它抄录的那一段。不信载荷的类型——快照恢复搬进来的事实没过改挂端点，
    不是字符串的一律当没有（不进 dict 键、不进查询）。"""
    if not all(isinstance(part, str) and part for part in (event_id, source, dedupe_key)):
        return None
    return (user or LOCAL_USER, event_id, source, dedupe_key)


def latest_reassignments(docs: list[dict]) -> dict[tuple, dict]:
    """段的身份 → 那一段 ``seq`` 最大的 ``session.reassigned``。纯函数。

    「一段时间当前算在谁头上」只有这一个算法：档案读端、改挂端点、投影重建都从这里来。
    """
    latest: dict[tuple, dict] = {}
    for doc in docs:
        data = doc.get("data")
        copied = data.get("session") if isinstance(data, dict) else None
        if doc.get("type") != REASSIGNED_TYPE or not isinstance(copied, dict) or type(data.get("seq")) is not int:
            continue
        key = _identity(doc.get("user"), data.get("sessionEventId"), copied.get("source"), copied.get("dedupeKey"))
        if key is not None and (key not in latest or data["seq"] > latest[key]["data"]["seq"]):
            latest[key] = doc
    return latest


def voided_identities(docs: list[dict]) -> set[tuple]:
    """被 ``session.voided`` 作废了的段的身份（同改挂：认抄录在作废事实里的那一段）。纯函数。"""
    out = set()
    for doc in docs:
        data = doc.get("data")
        copied = data.get("session") if isinstance(data, dict) else None
        if doc.get("type") == VOIDED_TYPE and isinstance(copied, dict):
            key = _identity(doc.get("user"), data.get("voidedEventId"), copied.get("source"), copied.get("dedupeKey"))
            if key is not None:
                out.add(key)
    return out


def _is_voided(doc: dict, voided: set[tuple]) -> bool:
    return doc.get("type") == SESSION_TYPE and _identity(doc.get("user"), doc.get("id"), doc.get("source"), doc.get("dedupeKey")) in voided


def _current_subject(doc: dict, latest: dict[tuple, dict]) -> dict | None:
    """改挂过的 ``session.completed`` → 最后一次改挂的去向；没改挂过 / 不是计时段 → None。"""
    if doc.get("type") != SESSION_TYPE:
        return None
    hit = latest.get(_identity(doc.get("user"), doc.get("id"), doc.get("source"), doc.get("dedupeKey")))
    return hit["subject"] if hit else None


def current_sessions(source: str, dedupe_keys: list[str]) -> dict[str, dict]:
    """当前租户里某个 ``source`` 的这些 ``session.completed``：防重键 → ``{id, task, project, moved}``
    （事件 id、当前归属的任务 / 项目、改挂过没有）。只读；``dedupe_keys`` 是调用方由自己的 id 拼的，不是请求里的值。"""
    if not dedupe_keys:
        return {}
    sessions = repo.query_events(SESSION_TYPE, where={"source": source, "dedupeKey": {"$in": dedupe_keys}})
    ids = list({d["id"] for d in sessions if isinstance(d.get("id"), str)})  # 只读这些段的改挂，不扫整个租户
    latest = latest_reassignments(repo.query_events(REASSIGNED_TYPE, where={"data.sessionEventId": {"$in": ids}})
                                  if ids else [])
    out = {}
    for doc in sessions:
        moved = _current_subject(doc, latest)
        subject = moved or doc.get("subject") or {}
        if isinstance(subject.get("task"), str):
            out[doc["dedupeKey"]] = {"id": doc["id"], "task": subject["task"], "project": subject.get("project"),
                                     "moved": moved is not None}
    return out


def current_tasks(source: str, dedupe_keys: list[str]) -> dict[str, tuple[str, bool]]:
    """v2.12 匹配历史用：防重键 → (当前归属的任务 id, 改挂过没有)。"""
    return {k: (v["task"], v["moved"]) for k, v in current_sessions(source, dedupe_keys).items()}


def latest_placements(docs: list[dict]) -> dict[tuple, dict]:
    """(租户, runId) → 那条运行 ``seq`` 最大的 ``agent.run.placed``（v2.44）。纯函数。"""
    latest: dict[tuple, dict] = {}
    for doc in docs:
        data = doc.get("data")
        if doc.get("type") != PLACED_TYPE or not isinstance(data, dict) or type(data.get("seq")) is not int \
                or not isinstance(data.get("runId"), str):
            continue
        key = (doc.get("user") or LOCAL_USER, data["runId"])
        if key not in latest or data["seq"] > latest[key]["data"]["seq"]:
            latest[key] = doc
    return latest


def _placed_subject(doc: dict, latest: dict[tuple, dict]) -> dict | None:
    dedupe = doc.get("dedupeKey")
    if doc.get("type") != AGENT_RUN_TYPE or doc.get("source") != AGENT_RUN_SOURCE or not isinstance(dedupe, str):
        return None
    hit = latest.get((doc.get("user") or LOCAL_USER, dedupe.removeprefix("agent:")))
    return hit["subject"] if hit else None


def placements_of(run_id: str) -> list[dict]:
    """当前租户里这条运行的全部去向事实，按 ``seq`` 升序（最后一条 = 当前去向）。"""
    docs = repo.query_events(PLACED_TYPE, where={"data.runId": run_id, "source": PLACE_SOURCE})
    return sorted((d for d in docs if type(d.get("data", {}).get("seq")) is int), key=lambda d: d["data"]["seq"])


def with_current_subjects(docs: list[dict]) -> list[dict]:
    """给投影重建用：改挂过的 ``session.completed`` 的 ``subject`` 换成当前归属，其余原样；
    代理运行同理按最后一条 ``agent.run.placed``（v2.44）；
    被 ``session.voided`` 作废了的 ``session.completed`` 不重放（v2.38：原事实不删，算时长的一律跳过）。
    指向台账里已经没有的段的 ``session.reassigned`` 自然不起作用。"""
    latest, voided = latest_reassignments(docs), voided_identities(docs)
    placed = latest_placements(docs)
    return [{**d, "subject": cur, **_whole_move(d, placed)} if (cur := _current_subject(d, latest) or _placed_subject(d, placed)) else d
            for d in docs if not _is_voided(d, voided)]


def _whole_move(doc: dict, placed: dict[tuple, dict]) -> dict:
    """v2.48：运行最后一次去向是结束后的整条改挂（带 ``run`` 抄录）→ 事实里的 ``segments`` 作废，整条算到新去向。"""
    dedupe = doc.get("dedupeKey")
    if doc.get("type") != AGENT_RUN_TYPE or not isinstance(dedupe, str) or not isinstance(doc.get("data"), dict) \
            or "segments" not in doc["data"]:
        return {}
    hit = placed.get((doc.get("user") or LOCAL_USER, dedupe.removeprefix("agent:")))
    if hit is None or "run" not in (hit.get("data") or {}):
        return {}
    return {"data": {k: v for k, v in doc["data"].items() if k != "segments"}}


def is_voided(session: dict) -> bool:
    """这一段被 ``session.voided`` 作废了吗（v2.38）。"""
    return _is_voided(session, voided_identities(repo.query_events(VOIDED_TYPE, where={"data.voidedEventId": session.get("id")})))


def find_sessions(event_id: str) -> list[dict]:
    """当前租户里 ``id`` 是它的 ``session.completed``（事件 ``id`` 不唯一，可能不止一条）。"""
    return repo.query_events(SESSION_TYPE, where={"id": event_id})


def reassignments_of(session: dict) -> list[dict]:
    """当前租户里这一段的全部改挂，按 ``seq`` 升序（最后一条 = 当前归属）。同 id 的别的段的改挂不算。"""
    mine = _identity(session.get("user"), session.get("id"), session.get("source"), session.get("dedupeKey"))
    docs = [d for d in repo.query_events(REASSIGNED_TYPE, where={"data.sessionEventId": session["id"]})
            if latest_reassignments([d]).get(mine) is d]  # 同一套身份与类型判据，不另写一份
    return sorted(docs, key=lambda d: d["data"]["seq"])


# ------------------------------------------------------------- 档案读端（v0.6）


def _parse_bound(value: str, field: str) -> datetime:
    """把 ``from``/``to`` 解析成带时区的 datetime；裸日期/裸时间戳按 UTC 处理
    （信封本身的 ``time`` 强制带时区，见 schemas.py，但查询边界是用户手填，
    不能同等要求，所以在这里兜底而不是直接拒绝）。
    """
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise InvalidQueryError(f"{field} 不是合法 ISO8601：{value!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _event_time(doc: dict) -> datetime:
    """事件的 ``time`` 在写入时已由信封校验保证带时区（yq-event/v1 §2），
    这里只解析，不再校验——档案里不会有不合规的 time。
    """
    return datetime.fromisoformat(doc["time"])


def _normalize_limit(limit: int) -> int:
    """默认 100、上限 1000（contract.md「档案读端」表）。非正数落回默认值——
    这是「limit 没给 / 给了 0 或负数」时唯一合理的读法，不是校验失败，不必 400。
    """
    if limit <= 0:
        return _ARCHIVE_DEFAULT_LIMIT
    return min(limit, _ARCHIVE_MAX_LIMIT)


def list_events(
    type_: str | None = None,
    from_: str | None = None,
    to: str | None = None,
    limit: int = _ARCHIVE_DEFAULT_LIMIT,
    offset: int = 0,
    task_id: str | None = None,
) -> tuple[int, list[dict]]:
    """``GET /api/core/events`` 档案读端（contract.md v0.6；v2.9 加 ``taskId`` 过滤）。
    v2.11：改挂过的 ``session.completed`` 追加 ``currentSubject``（读时现算，不落库），``taskId`` 比当前归属。

    只读，不改变事实的产生方式：不碰 ``ingest``、不碰 DISPATCH 表。
    按 ``time`` 倒序（最近的在前，R7）；``total`` 是过滤后、分页前的总数（R9 空结果 total=0）。
    **不在这里 join 任务/项目/分区名字**——事件里只有 opaque id 是有意设计（R8），
    消费方拿 id 去 planner 查当前名字。
    """
    docs = repo.query_events(type_)
    for doc in docs:
        # 只从改挂链现算：台账里已经带着这个键的（快照恢复 / 入口摘它之前落的）一律不认，
        # 否则一条外部事件能自报一个与投影对不上的归属，还带偏下面的 taskId 过滤
        doc.pop(CURRENT_SUBJECT, None)
    if type_ in (None, SESSION_TYPE):
        latest = latest_reassignments(docs if type_ is None else repo.query_events(REASSIGNED_TYPE))
        docs = [{**d, CURRENT_SUBJECT: cur} if (cur := _current_subject(d, latest)) else d for d in docs]
        voided = voided_identities(docs if type_ is None else repo.query_events(VOIDED_TYPE))
        docs = [{**d, "voided": True} if _is_voided(d, voided) else d for d in docs]  # v2.38：作废的段标出来，读方跳过
    if task_id:
        docs = [d for d in docs if (d.get(CURRENT_SUBJECT) or d.get("subject") or {}).get("task") == task_id]

    lo = _parse_bound(from_, "from") if from_ else None
    hi = _parse_bound(to, "to") if to else None
    if lo is not None or hi is not None:
        docs = [
            d
            for d in docs
            if (lo is None or _event_time(d) >= lo) and (hi is None or _event_time(d) <= hi)
        ]

    docs.sort(key=_event_time, reverse=True)  # R7：按 time 倒序

    total = len(docs)
    offset = max(offset, 0)
    limit = _normalize_limit(limit)
    return total, docs[offset : offset + limit]


# ------------------------------------------------------------- 投影重建（v0.9）


def iter_all_events(*, all_tenants: bool = False) -> list[dict]:
    """全量、不分页地读出 ``events`` 集合——供 ``projector.rebuild`` 使用。

    与 ``list_events`` 不同：那个是给 HTTP 档案端点用的，默认 100 条、上限 1000 条
    （契约「档案读端」）；重建必须看到**全部**历史事实，用 1000 的上限截断会
    重演 v0.8 的坑（新投影错过部分历史）。**只读**，不改变 events 集合，
    不触发 DISPATCH（谁来重放、重放几遍是调用方 ``rebuild`` 的事，不是本函数的事）。

    跨子边界只准调 ``service.py`` 的公开函数（rules.md §7.3 红线 2）——
    ``projector/rebuild.py`` 拿事实走这里，不许直接 import ``events/repo.py``。

    缺省只读当前租户（导出、恢复前的判空）；``all_tenants=True`` 只给重建用——
    重建清的是全体租户的投影，就得重放全体租户的事实（v2.0）。
    """
    return repo.query_events(all_tenants=all_tenants)


# ------------------------------------------------------------- 快照恢复（v1.9）


def check_restore_envelopes(docs: list[dict]) -> list[RejectedItem]:
    """快照恢复的预检：逐条过 ``Envelope`` + 快照内防重键不重复。**只读**。

    与 ``ingest`` 用同一个信封模型——恢复不因为「搬的是自己的台账」就放宽信封。
    不同的是结果怎么用：``ingest`` 逐条收、坏的进 ``rejected``；恢复是整份搬家，
    有一条不合格调用方就整批 400、一条都不写。
    """
    rejected: list[RejectedItem] = []
    seen: set[tuple[str, str, str]] = set()
    for index, raw in enumerate(docs):
        try:
            Envelope.model_validate(raw)
        except ValidationError as exc:
            rejected.append(RejectedItem(index=index, reason=_reason(exc)))
            continue
        key = (current_tenant(), raw["source"], raw["dedupeKey"])
        if key in seen:
            rejected.append(RejectedItem(index=index, reason=f"防重键 {key} 在快照里重复出现"))
        seen.add(key)
    return rejected


def restore_bulk(docs: list[dict]) -> int:
    """快照恢复：信封**原样**落台账，返回新写入的条数。调用方须先过
    ``check_restore_envelopes``。

    与 ``ingest`` 有意不同的两处：
    - **不重盖 ``recordedAt``**——盖章时刻是原实例收到它的时刻，重盖等于改写历史。
    - **``user`` 换成当前租户**（v2.0）——快照可能来自另一个实例的另一个租户，
      恢复进哪个租户，事实就属于哪个租户。
    - **不逐条 dispatch**——投影由调用方落完之后整体 ``rebuild``，与「投影重建」
      同一个口径。
    """
    tenant = current_tenant()
    return sum(repo.append_if_absent({**doc, "user": tenant}) for doc in docs)
