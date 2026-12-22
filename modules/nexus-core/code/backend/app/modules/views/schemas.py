"""契约响应模型，与 ``module_docs/contract.md`` 的 JSON 示例一一对应。

两条硬约束，写在这里免得后来者踩：

1. ``shareOfPlan`` / ``shareOfProject`` 是 **0–100 的百分数**，不是 0–1 小数。
   ``0.475`` 与 ``47.5`` 都是合法 float，**类型检查抓不到**——只会在联调时
   表现为消费方 ``ring`` 抛「数据格式错误」。
2. 空闲态四个字段是 ``null``，**不是 0**，且必须**真的出现在 JSON 里**。
   字段消失 ≠ 字段为 null，所以任何 ``exclude_none`` / ``exclude_unset``
   都不许加在这几条响应上。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

#: 占比取值区间。契约「占比语义」节为规范性条款。
SHARE_MIN = 0.0
SHARE_MAX = 100.0


class _Strict(BaseModel):
    """契约模型基类：拒绝契约外字段。

    M5 是「无缺**无多**」——项目级 ``color``、项目 ``icon`` 是**有意排除**的，
    不是遗漏。``extra="forbid"`` 让「顺手多带一个字段」在构造期就炸，
    而不是等审核脚本去 diff 响应。
    """

    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- CurrentOut


class CurrentZone(_Strict):
    id: str
    key: str
    name: str


class CurrentProject(_Strict):
    id: str
    key: str
    name: str
    totalSeconds: int
    shareOfPlan: float = Field(ge=SHARE_MIN, le=SHARE_MAX)


class CurrentTask(_Strict):
    id: str
    key: str
    name: str
    totalSeconds: int
    shareOfProject: float = Field(ge=SHARE_MIN, le=SHARE_MAX)
    #: v2.9：``normal`` | ``ephemeral`` | ``unclassified``（项目的「未分类」时间桶，显示成「项目名 · 未分类」）。
    kind: str = "normal"


class CurrentAgent(_Strict):
    """在跑的 AI 代理运行（v2.1）。``taskId``/``model`` 可为 null，但键不消失（同空闲态纪律）。"""

    runId: str
    taskId: str | None
    agent: str
    tool: str
    model: str | None
    startedAt: str
    #: v2.4：当前相位（从没报过为 null，读方按 working 画）与泳道名（没给为 null）。键不消失。
    phase: Literal["working", "waiting_input", "waiting_permission", "idle", "error"] | None = None
    label: str | None = None
    #: v2.21：服务端算好的已跑秒数（此刻 − startedAt，≥ 0；先收了超时 / 失联，所以不会超过上限）。同 ``views/lanes`` 的 ``elapsedSeconds``。
    elapsedSeconds: int = 0


class LaneAuto(_Strict):
    """v2.14：没有手动计时时，「我」当前窗口对上的项目 / 任务。只是显示，不是事实。"""

    taskId: str | None
    projectId: str
    taskName: str | None
    projectName: str
    since: str
    app: str
    title: str
    #: v2.15 追加 "ai"：这个目标是 AI 认的（人可以说「不对」）
    source: Literal["rules", "choice", "ai"]
    key: str  # v2.15：这个窗口的键（「不对」要带它）


class LaneNeedsChoice(_Strict):
    """v2.14：规则认不出、停留够久的窗口——请人选项目 / 任务。v2.15 的 ``aiThinking``（AI 正在认的窗口）同形。"""

    key: str
    app: str
    title: str
    since: str


class LaneFocus(_Strict):
    """v2.16：人此刻的焦点（最新心跳新鲜时非 null，与 autoTrack、有没有手动计时都无关）。只是显示，不是事实。
    认不出项目 / 任务时五个目标键全为 null（键不消失）。"""

    state: Literal["present", "afk"]
    app: str
    title: str
    since: str  #: 当前窗口（或这一轮离开）从什么时候起
    #: v2.17：时间线（最近 2 小时）里人在这同一个窗口上一共待了多少秒（含当前这一轮）；离开时为 null
    dwellSeconds: int | None = None
    displayName: str | None = None  #: onboarding.v1 二：与 ``GET activity/blocks`` 同一个函数算；离开 / 看不懂为 null
    blockKey: str | None = None  #: v2.52：当前窗口所在的窗口块名（``GET activity/blocks`` 的 ``blockKey``）；离开为 null
    projectId: str | None = None
    projectName: str | None = None
    taskId: str | None = None
    taskName: str | None = None
    #: 目标是怎么认出来的：自动跟踪的三种出处 / 窗口 ↔ 代理会话 / 按以往确认过的
    source: Literal["rules", "choice", "ai", "block", "agent-session", "history"] | None = None  #: v2.52 起多一个 "block"：窗口块今天的归类


class CurrentOut(_Strict):
    """``GET /api/core/views/current``。

    ``running: false`` 时下面四个字段全为 ``None``，序列化后是 JSON ``null``。
    """

    running: bool
    zone: CurrentZone | None = None
    project: CurrentProject | None = None
    task: CurrentTask | None = None
    #: ISO8601 **带时区**字符串；``null`` = 未在计时。
    sessionStartAt: str | None = None
    #: v2.1：当前租户在跑的 AI 代理运行，没有为 []。与上面人的字段互不影响——
    #: 只有代理在跑时 running 仍是 false（人一条泳道，代理很多条）。
    agents: list[CurrentAgent] = Field(default_factory=list)
    hiddenCount: int = 0  #: v2.22：agents[] 没列出的（藏起来的）在跑代理个数；只有个数，没有名字
    #: v2.14 自动跟踪（与 ``views/lanes`` 的 ``human.auto`` / ``needsChoice`` 同一份）：只在没在计时时可能非 null
    auto: LaneAuto | None = None
    needsChoice: LaneNeedsChoice | None = None
    aiThinking: LaneNeedsChoice | None = None  #: v2.15：AI 正在认的窗口（这期间它不出现在 needsChoice）
    focus: LaneFocus | None = None  #: v2.16：人此刻的焦点（在计时也给；契约「此刻的焦点」）


# ------------------------------------------------------------------- TreeOut


class Zone(_Strict):
    id: str
    key: str
    name: str
    #: 分区配色是用户设定、是持久化字段，所以留在 API 内（contract.md）。
    color: str
    order: int
    address: str  #: v2.39 位置编号（读时现算，改名 / 搬家后会变；引用用 id）


class Task(_Strict):
    """``TreeOut`` 的任务节点。``plan``/``dependsOn``（v1.2）是**只读附带**——
    本端不校验、不改写，与 ``planner.crud.v1`` 的 ``TaskOut`` 同形状，唯一写
    路径仍是 ``PATCH /api/core/planner/tasks/{id}``。用的是 ``GanttPlan``
    这个类名（本文件下方定义，靠 ``from __future__ import annotations`` 的
    延迟求值解析前向引用）——形状与 gantt 那份完全一致，不重新定义一份同形状模型。
    """

    id: str
    key: str
    name: str
    done: bool
    #: v2.55：取消的任务 ``done`` 也是 true，这里分辨
    canceled: bool = False
    #: ``normal`` | ``ephemeral``。契约未穷举取值，故不用 Literal 收死。
    kind: str
    #: 前端只读不解释——贴纸决定数据性质，代码决定系统行为。
    flags: list[str]
    #: ``null`` = 未排期（契约「排期与依赖」v1.1；本端 v1.2 补齐）。
    plan: GanttPlan | None = None
    #: 前置任务 id 列表，纯表达不排程；默认 []。
    dependsOn: list[str] = Field(default_factory=list)
    address: str  #: v2.39


class Project(_Strict):
    id: str
    key: str
    zoneId: str
    name: str
    status: Literal["active", "done", "archived"]
    #: 0–100 整数。``computed`` 由后端按「已完成任务数 / 任务总数」算；
    #: ``manual`` 是人工覆盖值，**原样返回不重算**。
    progress: int = Field(ge=0, le=100)
    progressSource: Literal["computed", "manual"]
    #: ``projects.plan.end`` 的投影，``YYYY-MM-DD``；无计划则 ``null``。
    deadline: str | None = None
    #: v2.9：本项目「未分类」时间桶的任务 id，还没建过为 ``null``。桶不在 ``tasks`` 里。
    unclassifiedTaskId: str | None = None
    address: str  #: v2.39
    #: v2.39：「未分类」桶的编号（桶不在 ``tasks`` 里；还没建过为 ``null``）。契约待定：契约只说 tree 里「各项目的『未分类』任务」带 address，桶不在 tasks 里，故放这里。
    unclassifiedAddress: str | None = None
    tasks: list[Task]


class TreeOut(_Strict):
    """``GET /api/core/views/tree``。"""

    zones: list[Zone]
    projects: list[Project]


# ------------------------------------------------------------------ GanttOut


class GanttPlan(_Strict):
    """计划图层：**可拖拽改期**，走 ``PATCH /api/core/planner/projects/{id}``
    （契约「甘特读端」——不为甘特开专用写端点）。"""

    start: str
    end: str


class GanttActualDay(_Strict):
    """事实图层的一天：**锁死，绝不可编辑**——来自 append-only 的事件流水账。"""

    date: str
    seconds: int


class GanttTask(_Strict):
    """v1.1 新增：甘特的任务层（契约「甘特读端」O1）。

    ``actual`` 与项目层的 ``actual`` 来自同一张 ``proj_daily_stats``——项目层按
    ``date`` 求和，这里按 ``(date, taskId)`` 分组，两者不需要对账（任务层求和
    ≤ 项目层同日数字，差额是「有项目无具体任务」的那部分事件，contract B5）。
    """

    id: str
    key: str
    name: str
    done: bool
    #: v2.9：``unclassified`` = 项目的「未分类」时间桶（这一行是没归到具体任务的时间）。
    kind: str = "normal"
    #: ``null`` = 未排期。与 ``GanttProject.plan`` 同一个形状，同一份校验。
    plan: GanttPlan | None = None
    #: 前置任务 id 列表，纯表达不排程；默认 []。
    dependsOn: list[str] = Field(default_factory=list)
    actual: list[GanttActualDay]


class GanttProject(_Strict):
    id: str
    key: str
    name: str
    #: ``null`` = 未排期（契约「甘特读端」）。
    plan: GanttPlan | None = None
    #: 按天聚合，可为空数组；跨任务在同一天的时长已在 queries.py 里求和。
    actual: list[GanttActualDay]
    #: v1.1 新增：本项目下的任务层，见 ``GanttTask``。
    tasks: list[GanttTask]


class GanttOut(_Strict):
    """``GET /api/core/views/gantt``（contract.md v0.8「甘特读端」）。

    ``today`` 由服务端给，前端画红线用——不许用客户端本地时钟（契约明文理由：
    客户端时区/时钟不准会让红线飘，而「今天」是判断基准，不能各人一个答案）。
    """

    projects: list[GanttProject]
    today: str


# ------------------------------------------------------------ NextActionsOut


class NextActionBlocker(_Strict):
    """「等待」列表 ``blockedBy`` 里的一项：点名**直接**未完成前置。"""

    id: str
    key: str
    name: str


class NextActionTask(_Strict):
    """``actionable``/``waiting`` 共用同一个形状（契约 v1.5「下一步行动读端」）。
    唯一的语义区别是 ``blockedBy``——``actionable`` 恒为空数组。"""

    id: str
    key: str
    name: str
    projectId: str
    projectName: str
    plannedWeight: float
    #: ``null`` = 未排期。无 plan 的任务仍可能是"可做"（GTD：无 due 也是 next action）。
    plan: GanttPlan | None = None
    dependsOn: list[str] = Field(default_factory=list)
    #: ``plan.end < today``。无 plan 恒 ``false``。
    overdue: bool
    #: ``plan.end == today``。与 ``overdue`` 互斥，两者任一为真都参与"置顶"排序。
    dueToday: bool
    #: 该任务位于依赖图的某个环上（A8d 环防御）。为真时强制归入 ``actionable``。
    cycleWarning: bool
    blockedBy: list[NextActionBlocker] = Field(default_factory=list)


class NextActionZone(_Strict):
    id: str
    key: str
    name: str
    actionable: list[NextActionTask]
    waiting: list[NextActionTask]


class NextActionsOut(_Strict):
    """``GET /api/core/views/next-actions``（contract.md v1.5「下一步行动读端」，
    PRD F-TODO-1）。``zones`` 只含至少有一条 actionable/waiting 的分区。"""

    today: str
    zones: list[NextActionZone]


# ------------------------------------------------------------------ ReviewOut


class ReviewPlanVsActual(_Strict):
    projectId: str
    key: str
    name: str
    plan: GanttPlan | None = None
    #: ``plan`` 区间与本周是否有交集，供前端筛选/高亮，后端不据此过滤列表。
    scheduledThisWeek: bool
    actualSecondsThisWeek: int


class ReviewOverdueProject(_Strict):
    id: str
    key: str
    name: str
    plan: GanttPlan
    status: str


class ReviewStaleTask(_Strict):
    id: str
    key: str
    name: str
    projectId: str
    #: 最近一次有计时的日期；从未计时过为 ``null``（不是"很久以前"，是"压根没有过"）。
    lastActiveDate: str | None = None


class ReviewOut(_Strict):
    """``GET /api/core/views/review``（contract.md v1.5「每周回顾读端」，
    PRD F-REVIEW-1）。四块聚合，全部复用既有只读函数，零新集合零新投影。"""

    today: str
    weekStart: str
    weekEnd: str
    planVsActual: list[ReviewPlanVsActual]
    overdueProjects: list[ReviewOverdueProject]
    staleTasks: list[ReviewStaleTask]
    inboxPendingCount: int


# ------------------------------------------------------ AgentTimeOut（v2.3）


class AgentTimeDay(_Strict):
    date: str
    seconds: int
    runs: int


class AgentTimeAgent(_Strict):
    agent: str
    seconds: int
    runs: int


class AgentTimeTask(_Strict):
    projectId: str
    #: null = 只挂项目（收件箱运行）；键不消失。
    taskId: str | None
    seconds: int
    runs: int


class AgentTimeOpen(_Strict):
    runId: str
    agent: str
    projectId: str
    taskId: str | None
    startedAt: str
    elapsedSeconds: int
    attentionSeconds: int = 0  #: v2.17：人把注意力放在这条运行上的秒数（运行上 attend 之和）
    workingSeconds: int = 0  #: v2.31：到此刻为止真正干活（相位 working）的秒数；没报过相位的运行 = elapsedSeconds


class AgentTimeOut(_Strict):
    """``GET /api/core/views/agent-time``（契约 v2.3）。**泳道秒数**，不是墙钟；
    没有任何人的时长字段——两个维度永不相加。``open[]`` 不计入汇总。"""

    today: str
    totalSeconds: int
    runs: int
    days: list[AgentTimeDay]
    agents: list[AgentTimeAgent]
    tasks: list[AgentTimeTask]
    open: list[AgentTimeOpen]
    hiddenCount: int = 0  #: v2.22：open[] 没列出的（藏起来的）在跑运行个数


# -------------------------------------------------------- LanesOut（v2.4）


class LaneSession(_Strict):
    startAt: str
    endAt: str
    durationSeconds: int
    taskId: str | None
    projectId: str | None
    mode: str
    source: str | None


class LaneRunning(_Strict):
    startAt: str
    taskId: str | None
    projectId: str | None
    deadlineAt: str | None = None  # v2.51：倒计时到点时刻


class LanePresence(_Strict):
    deviceId: str
    #: 契约字段名就是 from（Python 关键字），用别名
    from_: str = Field(alias="from")
    to: str
    app: str
    title: str
    afk: bool
    runId: str | None = None  #: v2.17：这一段人在看的那条代理运行（窗口就是它的会话）；不是 → null

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)


class LaneHuman(_Strict):
    sessions: list[LaneSession]
    running: LaneRunning | None
    presence: list[LanePresence]
    #: v2.14 自动跟踪（契约「自动跟踪进行中的任务」）：键总在，条件不成立为 null
    auto: LaneAuto | None = None
    needsChoice: LaneNeedsChoice | None = None
    aiThinking: LaneNeedsChoice | None = None  #: v2.15：AI 正在认的窗口（这期间它不出现在 needsChoice）
    focus: LaneFocus | None = None  #: v2.16：人此刻的焦点（在计时也给；契约「此刻的焦点」）


class LanePhase(_Strict):
    at: str
    phase: str
    detail: str | None


class LaneAttention(_Strict):
    #: 契约字段名就是 from（Python 关键字），用别名
    from_: str = Field(alias="from")
    to: str

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)


class LaneAgent(_Strict):
    runId: str
    agent: str | None
    tool: str | None
    model: str | None
    label: str | None
    taskId: str | None
    projectId: str | None
    startAt: str
    endAt: str | None
    outcome: str | None
    elapsedSeconds: int
    overdue: bool
    lost: bool = False  # v2.18：在跑、会发心跳、超过 30 分钟没信号
    lastSeenAt: str | None = None  # v2.18：在跑的运行最后一次信号的时刻
    beatSource: str | None = None  # v2.18：谁在发心跳（companion / monitor / …）；没报过为 null
    beatCount: int | None = None  # v2.18：收到过几次心跳；没有为 null
    phases: list[LanePhase]
    attention: list[LaneAttention] = []  #: v2.17：人把注意力放在它上面的时间（裁到窗口、已合并）
    unverified: bool = False  #: v2.19：匿名开的运行（契约「调用方范围与匿名上报」）
    pinned: bool = False  #: v2.22：这个代理身份被置顶了
    manualOrder: int | None = None  #: v2.22：手动排位的 slot（只对还在跑的运行；没有为 null）
    humanName: str | None = None  #: 人给这个代理起的名字（规则，优先于自动标题）
    conversation: str | None = None  #: 对话名：label / 终端标题，去掉系统工具名；没有为 null
    rank: int = 0  #: v2.22：服务端排好的先后（0 = 最前）；agents 数组本身仍按开始时间


class LaneReply(_Strict):
    runId: str
    kind: Literal["reply"]
    at: str


class LaneAttend(_Strict):
    runId: str
    kind: Literal["attend"]
    at: str
    until: str


class LaneHidden(_Strict):
    """v2.22：被藏起来的代理（给页面列「已隐藏」并恢复）。``live``：它现在有在跑的运行；``phase``：那些运行里最需要你的相位。"""

    agent: str
    label: str
    unverified: bool = False  #: 匿名（未验证）的那一类；和同名的已验证会话互不串
    live: bool
    phase: str | None


class LaneStalePinned(_Strict):
    agent: str
    label: str


class LaneDropped(_Strict):
    """v2.23：封顶时被折叠掉的较早运行，按代理身份汇总（条数 + 裁到窗口的秒数）。"""

    agent: str | None
    label: str | None
    unverified: bool = False
    runs: int
    elapsedSeconds: int


class LaneInactive(_Strict):
    """v2.24：没显示的泳道（出错 / 空闲满 1 小时）。时间照旧记在账上，只是视图过滤。"""

    agent: str | None
    label: str | None
    unverified: bool = False
    reason: str  #: error | idle | ended（v2.25 追加 ended：没有在跑的运行）
    tier: str = "normal"  #: v2.25：high | normal | low
    lastWorkAt: str
    runs: int
    elapsedSeconds: int


class LaneExpired(_Strict):
    """v2.25：折叠满期、不再列出的 low 泳道的汇总（只是不再列出，什么都没删）。"""

    agents: int = 0
    runs: int = 0
    elapsedSeconds: int = 0


class LanesOut(_Strict):
    """``GET /api/core/views/lanes``（契约 v2.4）。时间线，不是汇总：**没有任何合计字段**。"""

    today: str
    now: str
    windowStart: str
    windowEnd: str
    human: LaneHuman
    agents: list[LaneAgent]
    interactions: list[LaneReply | LaneAttend]
    truncated: bool
    inactiveAgents: list[LaneInactive] = []  #: v2.24
    expiredAgents: int = 0  #: v2.25：折叠满期、不再列出的泳道个数（只给个数，不给标签）
    expired: LaneExpired = LaneExpired()  #: v2.25：这些泳道的运行条数与秒数（让账对得上）
    hiddenAgents: list[LaneHidden] = []  #: v2.22
    hiddenWaiting: int = 0  #: v2.22：藏起来的在跑运行里正等你的个数（页面只给一个很小的提示）
    dropped: list[LaneDropped] = []  #: v2.23：封顶折叠掉的较早运行的汇总（藏起来的身份不列）
    stalePinned: list[LaneStalePinned] = []  #: v2.22：置顶着但没有在跑的运行对得上的身份（改名后留下的），可移除


# -------------------------------------------------------- ProjectTimeOut（v2.48）


class TimeSpan(_Strict):
    start: str
    end: str


class AgentTimeSpan(TimeSpan):
    agent: str | None
    runId: str


class ProjectTimeTask(_Strict):
    taskId: str | None  #: null = 挂在项目上、没挂任务
    human: list[TimeSpan]
    agent: list[AgentTimeSpan]


class ProjectTimeOut(_Strict):
    """``GET /api/core/views/project-time``（契约 v2.48）：区间，不是合计。"""

    today: str
    now: str
    windowStart: str
    windowEnd: str
    projectId: str
    tasks: list[ProjectTimeTask]


class TimeLanesSegment(TimeSpan):
    projectId: str | None
    taskId: str | None


class TimeLanesAgent(_Strict):
    agent: str | None
    name: str | None
    runId: str
    segments: list[TimeLanesSegment]
    # v2.54（追加）
    tool: str | None = None
    laneKey: str = ""
    projectId: str | None = None
    running: bool = False
    lost: bool = False
    phase: str = "working"
    attend: list[TimeSpan] = []
    # v2.58（追加，只读）：Agent 详情的活跃历史 / 信息来源 / 归属
    taskId: str | None = None
    startedAt: str | None = None
    endedAt: str | None = None
    outcome: str | None = None
    beatSource: str | None = None
    unverified: bool = False
    retained: bool = True  #: v2.58：按 lane_active 的口径此刻仍留存
    # v2.63（追加，只读）：这条运行的模型与到现在的 token 用量；没报过用量为 null
    model: str | None = None
    tokens: dict[str, int] | None = None


class TimeLanesOut(_Strict):
    """``GET /api/core/views/time-lanes``（契约 v2.50）：全部项目的人 / 代理区间。"""

    today: str
    now: str
    windowStart: str
    windowEnd: str
    human: list[TimeLanesSegment]
    agents: list[TimeLanesAgent]
