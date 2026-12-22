"""HTTP 层：路径、入参、响应模型。**不许有业务判断。**

``UnknownTaskError → 404`` 的映射在 ``main.py`` 的 exception handler 里——
那是组装层的接线，不是这里的 if。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from ..activity import reconcile
from ..activity.ignore_router import human as ignore_human
from ..activity.ignore_router import no_bearer
from ..planner import guard as planner_guard
from ..planner.errors import ForbiddenError
from . import reassign as reassign_impl
from . import service

router = APIRouter(prefix="/timer", tags=["timer"])
#: v2.1「AI 代理运行」：与人的计时同住 timer 子边界（同一类活状态），路径另起前缀。
#: v2.19：匿名调用方只能动匿名开的运行——对这个路由上每个带 {runId} 的端点生效（判断在 service 里）。
agents_router = APIRouter(prefix="/agents", tags=["agents"], dependencies=[Depends(service.anonymous_run_guard)])
#: v2.11「改挂未分类时间」：对象是一段已落账的 session.completed，路径按它起前缀。
sessions_router = APIRouter(prefix="/sessions", tags=["sessions"])

#: v2.1 人类计时模式。取值不在枚举内 → 422（pydantic 先拦，同 actor 字段口径）。
Mode = Literal["do", "prompt", "review"]


class StartIn(BaseModel):
    taskId: str
    mode: Mode = "do"


class TimerOut(BaseModel):
    running: bool
    taskId: str | None  # v2.44：无项目计时为 null
    projectId: str | None = None
    startAt: str
    mode: Mode = "do"  # v2.1 回显
    deadlineAt: str | None = None  # v2.51：倒计时的到点时刻；正计时 null


class StopEvent(BaseModel):
    id: str
    dedupeKey: str
    type: str


class TimerStopOut(BaseModel):
    """stop 响应。未在计时时 ``running:false`` 且 ``event:null``（S8，不报错）。"""

    running: bool
    event: StopEvent | None = None
    unplacedId: str | None = None  # v2.44：停下的是无目标计时 → 白条 id


@router.post("/start", response_model=TimerOut)
def start(body: StartIn) -> dict:
    out = service.start(body.taskId, mode=body.mode)
    reconcile.kick()  # v2.38：手动计时开始 / 结束 / 补登 → 窗口块尽快对账（没打开三级分类什么都不做）
    return out


class CancelledSession(BaseModel):
    """被丢弃那段的摘要。``discardedSeconds`` 是**回显用的派生值，任何地方都没存**。"""

    taskId: str | None
    startAt: str
    discardedSeconds: int


class TimerCancelOut(BaseModel):
    """cancel 响应。没有 ``event`` 字段——**因为 cancel 从不产生事件**。

    与 ``TimerStopOut`` 的差别是有意的：stop 的出参里有 ``event``（可能为 null），
    cancel 的出参里连这个字段都不该存在。让「取消不记账」在**类型上**就成立，
    而不是靠调用方记得别去读它。
    """

    running: bool
    cancelled: CancelledSession


@router.post("/stop", response_model=TimerStopOut, response_model_exclude_unset=True)  # 没在计时：不带 unplacedId
def stop() -> dict:
    out = service.stop()
    reconcile.kick()
    return out


@router.post("/cancel", response_model=TimerCancelOut)
def cancel() -> dict:
    """取消当前计时，不记账。没在计时 → ``NoRunningTimerError`` → 409（映射在 main.py）。"""
    out = service.cancel()
    reconcile.kick()
    return out


class PlaceIn(BaseModel):
    """v2.44：``taskId`` 与 ``projectId`` 恰好一个（都给 / 都不给 → 422，判断在 service）。"""

    model_config = ConfigDict(extra="forbid")

    taskId: str | None = Field(default=None, min_length=1, max_length=128)
    projectId: str | None = Field(default=None, min_length=1, max_length=128)
    # v2.62：这段时间里的窗口聚焦记录怎么对待（ignore 忽略记录 / both 我全都要 / fill 填充空隙），缺省「我全都要」
    windowRecords: Literal["ignore", "both", "fill"] = "both"


class UnplacedBarOut(BaseModel):
    id: str
    startAt: str
    endAt: str
    durationSeconds: int


class UnplacedListOut(BaseModel):
    items: list[UnplacedBarOut]


class PlacedBarOut(BaseModel):
    recorded: bool
    taskId: str
    projectId: str
    windowRecords: str = "both"  # v2.62


class StartUnplacedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    countdownSeconds: int | None = Field(default=None, ge=60, le=86400)  # v2.51：倒计时秒数；不给 = 正计时


@router.post("/start-unplaced", response_model=TimerOut)
def start_unplaced(request: Request, body: StartUnplacedIn | None = None) -> dict:
    out = service.start_unplaced(request, body.countdownSeconds if body else None)
    reconcile.kick()
    return out


@router.post("/place", response_model=TimerOut)
def place(body: PlaceIn, request: Request) -> dict:
    return service.place_running(body.taskId, body.projectId, request, body.windowRecords)


@router.get("/unplaced", response_model=UnplacedListOut)
def list_unplaced(request: Request) -> dict:
    return service.list_unplaced(request)


@router.post("/unplaced/{barId}/place", response_model=PlacedBarOut)
def place_unplaced(barId: str, body: PlaceIn, request: Request) -> dict:  # noqa: N803 —— 路径参数名即契约
    out = service.place_unplaced(barId, body.taskId, body.projectId, request, body.windowRecords)
    reconcile.kick()
    return out


@router.delete("/unplaced/{barId}", status_code=204)
def discard_unplaced(barId: str, request: Request) -> Response:  # noqa: N803 —— 路径参数名即契约
    """v2.62：白条扔进垃圾桶 = 删掉，不进台账。"""
    service.discard_unplaced(barId, request)
    return Response(status_code=204)


class BackfillIn(BaseModel):
    """契约 v1.8「补登」：任务 + 日期 + 开始时刻 + 时长，必须挂具体任务。"""

    taskId: str
    startAt: str  # 必须带时区偏移，不带即 400（service 层校验，不在这里猜）
    durationSeconds: int
    mode: Mode = "do"  # v2.1


class BackfillEvent(BaseModel):
    id: str
    dedupeKey: str
    type: str


class TimerBackfillOut(BaseModel):
    """补登响应（contract-schemas.md ``TimerBackfillOut``）。

    ``duplicate:true`` 时前端要显示「这段已经补过了」，**不是「已记录」**——
    已经落库的是上一次那条，这一次什么都没发生；``recorded`` 两种情形都是
    ``true``（同 IngestOut 的 accepted/duplicate 是"有没有一条事件对应这次
    请求"这一件事的两种取值）。
    """

    recorded: bool
    duplicate: bool
    date: str
    event: BackfillEvent


@router.post("/backfill", response_model=TimerBackfillOut)
def backfill(body: BackfillIn) -> dict:
    """补登。**不碰 ``timer_state``**——不 stop 当前计时、不被其阻塞（契约「与
    活状态计时的关系」）。拒绝规则见 ``service.backfill``：404/400 的映射在
    ``main.py``（``UnknownTaskError``/``InvalidInputError``，router 不许有
    业务判断）。"""
    out = service.backfill(body.taskId, body.startAt, body.durationSeconds, mode=body.mode)
    reconcile.kick()
    return out


# ------------------------------------------------ AI 代理运行（v2.1，契约「AI 代理运行」节）

#: v2.4 代理相位（契约「人一条线、代理多条线的时间线」）。不在枚举内 → 422。
Phase = Literal["working", "waiting_input", "waiting_permission", "idle", "error"]


#: v2.18：谁在发心跳（``companion`` / ``monitor`` / 适配器自己起的短名字）。只是标签，服务端不解释。
BeatSource = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,31}$")]


class AgentStartIn(BaseModel):
    taskId: str | None = None  # 缺省 = 挂收件箱
    projectId: str | None = Field(default=None, min_length=1, max_length=128)  # v2.13：不带 taskId 时只挂项目
    agent: str = Field(min_length=1, max_length=64)
    tool: str = Field(min_length=1, max_length=64)
    model: str | None = Field(default=None, min_length=1, max_length=64)
    # v2.4 选填（长度按码点）：缺省都不记
    phase: Phase | None = None
    label: str | None = Field(default=None, min_length=1, max_length=64)
    match: str | None = Field(default=None, min_length=3, max_length=128)
    clientKey: str | None = Field(default=None, min_length=1, max_length=128)
    heartbeat: bool = False  # v2.18：true = 这个适配器会发心跳，运行受活性规则管（契约「心跳与失联」）
    beatSource: BeatSource | None = None  # v2.18：选填
    startedAt: str | None = Field(default=None, max_length=64)  # v2.64：这条运行真正开始的时刻（带偏移）；不给 = 此刻

    @field_validator("startedAt")
    @classmethod
    def _started_with_offset(cls, v: str | None) -> str | None:
        return v if v is None else _moment_with_offset(v, "startedAt")


class AgentStartOut(BaseModel):
    runId: str
    startedAt: str
    heartbeatSeconds: int  # v2.18：建议的心跳间隔（适配器不必写死）


class AgentStopIn(BaseModel):
    outcome: Literal["done", "failed", "cancelled", "timeout"]
    output: str | None = Field(default=None, max_length=512)


class AgentStopOut(BaseModel):
    """``duplicate:true`` = 这个运行早已结束（重复 stop / 已被超时关闭），本次什么都没写；
    ``outcome``/``durationSeconds``/``event`` 回显的是**原来那条**事件。"""

    runId: str
    duplicate: bool
    outcome: str
    durationSeconds: int
    event: StopEvent


@agents_router.post("/start", response_model=AgentStartOut, status_code=201)
def agent_start(body: AgentStartIn, response: Response) -> dict:
    """不碰人的计时器；可与任意多个运行并发。taskId / projectId 不存在 → 404，两者矛盾 → 400（映射在 main.py）。
    v2.4：同 clientKey 的运行还在跑 → 200 回原运行（不是新建，所以不是 201）。"""
    out, created = service.agent_start(
        body.taskId, body.agent, body.tool, body.model,
        phase=body.phase, label=body.label, match=body.match, client_key=body.clientKey,
        project_id=body.projectId, heartbeat=body.heartbeat, beat_source=body.beatSource,
        started_at=body.startedAt,
    )
    if not created:
        response.status_code = 200
    return out


def _human_only(request: Request) -> None:
    """v2.44：设备令牌 / 带范围的令牌 / 匿名 / AI 来源凭据（MCP）都 403。"""
    ignore_human(request.headers.get("authorization"))
    if planner_guard.resolve_source(request.headers) == planner_guard.SOURCE_AI:
        raise ForbiddenError("代理去向只许人改：AI 来源凭据（MCP）不行")


class AgentPlaceIn(BaseModel):
    """v2.44。taskId 与 projectId 恰好一个；remember 缺省 true。"""

    model_config = ConfigDict(extra="forbid")

    taskId: str | None = Field(default=None, min_length=1, max_length=128)
    projectId: str | None = Field(default=None, min_length=1, max_length=128)
    remember: StrictBool = True
    timeFrom: Literal["start", "now"] = "start"  # v2.48

    @model_validator(mode="after")
    def _exactly_one(self) -> AgentPlaceIn:
        if (self.taskId is None) == (self.projectId is None):
            raise ValueError("taskId 与 projectId 必须给一个、且只能给一个")
        return self


@agents_router.post("/{runId}/place", dependencies=[Depends(_human_only)])
def agent_place(runId: str, body: AgentPlaceIn) -> dict:  # noqa: N803 —— 路径参数名即契约
    return service.agent_place(runId, body.taskId, body.projectId, body.remember, body.timeFrom)


class AgentNameIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(min_length=1, max_length=64)  # 必给；null = 清掉


@agents_router.put("/{runId}/name", dependencies=[Depends(_human_only)])
def agent_name(runId: str, body: AgentNameIn) -> dict:  # noqa: N803 —— 路径参数名即契约
    return service.agent_name_set(runId, body.name)


@agents_router.get("/place-rules", dependencies=[Depends(no_bearer)])
def agent_place_rules() -> dict:
    return {"items": service.agent_place_rules()}


@agents_router.delete("/place-rules/{agent:path}", status_code=204, dependencies=[Depends(_human_only)])
def agent_place_rule_delete(agent: str) -> Response:
    service.agent_place_rule_delete(agent)
    return Response(status_code=204)


def _moment_with_offset(v: str, name: str = "at") -> str:
    """时刻字段：合法 ISO8601 且带时区偏移（相位 v2.4、用量 v2.63 的 ``at``，v2.64 的 ``startedAt`` 共用）。"""
    try:
        parsed = datetime.fromisoformat(v)
    except ValueError as exc:
        raise ValueError(f"{name} 不是合法 ISO8601：{v!r}") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{name} 缺少时区偏移：{v!r}")
    return v


class AgentPhaseIn(BaseModel):
    """v2.4。多了未知字段 → 422（extra=forbid）。"""

    model_config = ConfigDict(extra="forbid")

    phase: Phase
    at: str = Field(max_length=64)
    detail: str | None = Field(default=None, max_length=64)
    reply: bool = False

    @field_validator("at")
    @classmethod
    def _at_with_offset(cls, v: str) -> str:
        return _moment_with_offset(v)


class AgentPhaseOut(BaseModel):
    """``phase`` = 按 at 排最后的那条相位（从没报过为 null）；``reason`` 只在 applied:false 时有值。"""

    runId: str
    phase: Phase | None
    applied: bool
    reason: Literal["duplicate", "closed", "capped"] | None


@agents_router.post("/{runId}/phase", response_model=AgentPhaseOut)
def agent_phase(runId: str, body: AgentPhaseIn) -> dict:  # noqa: N803 —— 路径参数名即契约
    """at 超前 300s → 422（UnprocessableError）；runId 不存在 → 404（映射都在 main.py）。"""
    return service.agent_phase(runId, body.phase, body.at, body.detail, body.reply)


class AgentHeartbeatIn(BaseModel):
    """v2.18。空体或 ``{}`` 都收；只有一个选填字段，多了未知字段 → 422。"""

    model_config = ConfigDict(extra="forbid")
    beatSource: BeatSource | None = None


class AgentHeartbeatOut(BaseModel):
    """``applied:false, reason:"closed"`` = 运行已结束（同相位的 closed）：适配器带原 clientKey 再 start。"""

    runId: str
    applied: bool
    reason: Literal["closed"] | None
    heartbeatSeconds: int


@agents_router.post("/{runId}/heartbeat", response_model=AgentHeartbeatOut)
def agent_heartbeat(runId: str, body: AgentHeartbeatIn | None = None) -> dict:  # noqa: N803 —— 路径参数名即契约
    """「我还活着」。runId 不存在 → 404（映射在 main.py）。"""
    return service.agent_heartbeat(runId, body.beatSource if body else None)


class TokenCounts(BaseModel):
    """v2.63。四个数都要给；都是这条运行开始以来的累计值。"""

    model_config = ConfigDict(extra="forbid", strict=True)

    input: int = Field(ge=0, le=10**15)
    cachedInput: int = Field(ge=0, le=10**15)
    output: int = Field(ge=0, le=10**15)
    reasoningOutput: int = Field(ge=0, le=10**15)

    @model_validator(mode="after")
    def _parts_within_wholes(self) -> "TokenCounts":
        if self.cachedInput > self.input:
            raise ValueError("cachedInput 不能大于 input（input 含命中缓存的部分）")
        if self.reasoningOutput > self.output:
            raise ValueError("reasoningOutput 不能大于 output（output 含推理）")
        return self


class AgentUsageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    at: str = Field(max_length=64)
    model: str | None = Field(default=None, min_length=1, max_length=64)
    tokens: TokenCounts

    @field_validator("at")
    @classmethod
    def _at_with_offset(cls, v: str) -> str:
        return _moment_with_offset(v)


class AgentUsageOut(BaseModel):
    """``tokens`` = 服务端此刻记着的总数（各次上报里每个数的最大值）；运行已结束且从没报过为 null。"""

    runId: str
    applied: bool
    reason: Literal["duplicate", "closed"] | None
    tokens: TokenCounts | None


@agents_router.post("/{runId}/usage", response_model=AgentUsageOut)
def agent_usage(runId: str, body: AgentUsageIn) -> dict:  # noqa: N803 —— 路径参数名即契约
    """at 超前 300s → 422；runId 不存在 → 404（映射都在 main.py）。"""
    return service.agent_usage(runId, body.at, body.model, body.tokens.model_dump())


@agents_router.post("/{runId}/stop", response_model=AgentStopOut)
def agent_stop(runId: str, body: AgentStopIn) -> dict:  # noqa: N803 —— 路径参数名即契约
    """runId 不存在 → 404（NotFoundError，映射在 main.py）。"""
    return service.agent_stop(runId, body.outcome, body.output)


# ------------------------------------------------ 改挂未分类时间（v2.11，契约「改挂未分类时间」节）


class ReassignIn(BaseModel):
    """``taskId``（归到这个任务）与 ``projectId``（放回这个项目的未分类）二选一；多了未知字段 → 422。"""

    model_config = ConfigDict(extra="forbid")

    taskId: str | None = Field(default=None, min_length=1, max_length=128)
    projectId: str | None = Field(default=None, min_length=1, max_length=128)


class SessionReassignOut(BaseModel):
    """``duplicate:true`` = 这一段此刻已经在目标上，什么都没追加；``event`` 是决定当前归属的那条
    ``session.reassigned``（从没改挂过时为 null）。"""

    sessionEventId: str
    duplicate: bool
    fromTaskId: str
    taskId: str
    projectId: str
    seq: int
    event: StopEvent | None


@sessions_router.post("/{eventId}/reassign", response_model=SessionReassignOut)
def reassign_session(eventId: str, body: ReassignIn, request: Request) -> dict:  # noqa: N803 —— 路径参数名即契约
    """带 Bearer / actor=ai → 403；段或目标不存在 → 404；不是未分类的段 → 409（映射都在 main.py）。"""
    return reassign_impl.reassign(eventId, body.taskId, body.projectId, request)
