# agent.lane.v1 —— 任何工具都能把自己画成一条代理泳道

> **状态**：v1 规范性。本文件是「一个 AI 代理工具（Claude Code、opencode、Codex、你自己的脚本……）要在 Cockpit 上
> 显示成一条泳道，得讲什么 HTTP」的**唯一事实**。只增不改不删；不兼容的改动发 `agent.lane.v2`，新旧并行。
>
> - 提供方：`modules/nexus-core`（v2.18 起完整实现；各端点的语义细节以它的契约为准，本文件只定**线上协议**并指过去）。
> - 消费方（参考适配器，都在 `tools/agent-hooks`）：Claude Code 钩子 `claude_hook.py`（含它的心跳伴随进程 / 插件 monitor）、
>   通用包装器 `cockpit-run`。别的工具照本文件写一个薄适配器即可，不需要改服务端。
> - **活性规则住在服务端**（仓主 2026-10-09）：适配器只管「有事说一声、没事隔一会儿说一声我还在」；
>   多久没声音算失联、失联了怎么收，是服务端的事，换哪个工具都一样。

```yaml
provides:
  - id: agent.lane.v1
    summary: >
      代理泳道的线上协议：POST /api/core/agents/start（开一条运行，clientKey 幂等）、
      POST /api/core/agents/{runId}/phase（相位：在干活 / 等人 / 空闲 / 出错）、
      POST /api/core/agents/{runId}/heartbeat（我还活着）、POST /api/core/agents/{runId}/stop（结束）。
      声明会发心跳的运行超过 30 分钟没有任何信号即失联，由服务端以 outcome=lost 关在最后一次信号的时刻。
consumes:
  - id: nexus-core.agents.v1 / nexus-core.agents.phase.v1 / nexus-core.agents.liveness.v1
    contract: ../../modules/nexus-core/module_docs/contract.md
    purpose: 四个端点的实现与语义（「AI 代理运行」「相位」「心跳与失联」三节）
  - id: auth.gate.v1
    contract: ../auth.gate.v1/contract.md
    purpose: 设备令牌（Bearer）；v1.4 起的令牌作用域与无令牌上报
  - id: gateway.v1
    contract: ../gateway.v1/contract.md
    purpose: 令牌请求经网关只开 /api/core/*，租户由网关按令牌定
```

## 一、传输与认证

- **HTTP + JSON**，UTF-8。基址是 Cockpit 的地址（缺省 `http://127.0.0.1:8800`），四个端点都在 `/api/core/agents/` 下。
- **认证**：`Authorization: Bearer <设备令牌>`（`contracts/auth.gate.v1`）。运行属于令牌对应的租户；别的租户的 `runId`
  一律 `404`（同形状，不暴露存在与否）。
  - `auth.gate.v1` v1.4 起令牌带作用域：本协议的四个端点只需要 **`report`**。给适配器发只有 `report` 的令牌——
    它读不了任何数据，也改不了任务。
  - 同样自 v1.4 起：单人部署可以放行**不带令牌**的请求，但只限这四个端点，这样开出来的运行会被标成 `unverified`。
    适配器因此应当允许「没配令牌」：没配就不发 `Authorization` 头，照常上报。
  - 以上两条由 `auth.gate.v1` 定义与实现，本文件只引用；在那之前的部署一律要令牌。
- 请求体里**没有**租户、用户、会话号：身份只从令牌来。
- 错误体统一是 `{"detail": "<给人看的一句话>"}`。适配器不应解析 `detail`，只看状态码。

## 二、四个端点（规范性）

### 1. `POST /api/core/agents/start` —— 开一条泳道

```jsonc
// 请求（只有 agent、tool 必填）
{ "agent": "garden",              // 1–64 字符：代理的名字（参考适配器用工作目录名）
  "tool": "claude-code",          // 1–64 字符：是哪个工具
  "model": "opus",                // 选填，1–64 字符
  "taskId": "t_a1b2c3",           // 选填：挂到哪个任务；与 projectId 至多给一个，都不给 = 收件箱
  "projectId": "p_1",             // 选填：定不出任务时只挂项目
  "phase": "idle",                // 选填：开跑时的相位（见「三」）；缺省 = 不记，读方当 working
  "label": "garden",              // 选填，1–64 码点：泳道上显示的名字；缺省读方用 agent
  "match": "garden",              // 选填，3–128 码点：认「人正在看这个代理」的窗口标题线索
  "clientKey": "9f2c…",           // 选填，1–128 字符，不透明：幂等键，见下
  "heartbeat": true,              // 选填，缺省 false：声明「我会发心跳」，这条运行受活性规则管（见「四」）
  "beatSource": "companion" }     // 选填：谁来发心跳的短标签（见「四」）
// → 201（新开）或 200（同 clientKey 的运行还在跑，回原来那条）
{ "runId": "run_0123456789ab",
  "startedAt": "2026-10-09T09:30:00+00:00",
  "heartbeatSeconds": 900 }       // 建议的心跳间隔（秒）。适配器照它发，不要写死
```

- **幂等（`clientKey`）**：同一租户里带同一个 `clientKey` 的运行**还在跑**时，再 `start` 不开新运行，回原来那条
  （`200`）。所以响应丢了尽管重试，不会多出一条泳道。用不透明值（比如会话号的哈希），不要放原始会话号。
  原运行已经结束（正常 stop、超时、失联）时，同一个 `clientKey` 的 `start` 开一条**新**运行，从此刻算起。
- **改名**：同 `clientKey` 再 `start` 时，这次给了的 `label` / `match` 与存着的不同就换成这次的；别的字段不动。
- 每一次被收下的 `start`（含回原运行的那种）都算一次信号（见「四」）。
- `taskId` / `projectId` 不存在 → `404`；字段超长、枚举外的取值 → `422`。
- 语义全文：nexus-core 契约「AI 代理运行」「只挂项目的运行」「会话改名」。

### 2. `POST /api/core/agents/{runId}/phase` —— 此刻在干什么

```jsonc
// 请求
{ "phase": "waiting_permission",            // 必填，见「三」
  "at": "2026-10-09T10:05:03.120+08:00",    // 必填，带时区偏移：事情发生那一刻取的时间（不是发请求的时间）
  "detail": "Bash",                         // 选填，≤64 码点：短标签（工具名、错误种类），不是正文
  "reply": false }                          // 选填：true = 这次转入是人回话 / 人批准引起的
// → 200
{ "runId": "run_…", "phase": "waiting_permission",
  "applied": true,                          // false 时看 reason
  "reason": null }                          // "duplicate"（同一 at 同一相位，已有）| "capped"（相位条数到上限）| "closed"
```

- 相位是**观测到的转入点**，服务端按 `at` 排序，乱序到达没关系；`at` 超前服务端时钟 300 秒以上 → `422`。
- **`applied:false, reason:"closed"` = 这条运行已经结束了**（见「五」）。
- 语义全文：nexus-core 契约「相位」。

### 3. `POST /api/core/agents/{runId}/heartbeat` —— 我还活着

```jsonc
// 请求：空体，或 {}，或
{ "beatSource": "companion" }    // 选填：谁在发，见「四」
// → 200
{ "runId": "run_…",
  "applied": true,               // false 时 reason 为 "closed"
  "reason": null,
  "heartbeatSeconds": 900 }      // 下一次隔多久（秒）
```

- 便宜、幂等、认证与 `phase` 相同。不改相位、不改任何显示用的字段，只更新「最后一次有信号的时刻」。
- **第一次心跳即声明**：没在 `start` 里带 `heartbeat: true` 的运行，发过一次心跳之后同样受活性规则管。
- `runId` 不存在 → `404`；体里有未知字段 → `422`。

### 4. `POST /api/core/agents/{runId}/stop` —— 结束

```jsonc
// 请求
{ "outcome": "done",             // 必填：done | failed | cancelled（适配器只用这三个）
  "output": "PR #31 已开" }      // 选填，≤512 字符
// → 200
{ "runId": "run_…", "duplicate": false,   // true = 早就结束了，这次什么都没写
  "outcome": "done",                      // duplicate:true 时是**原来**的 outcome（可能是 lost / timeout）
  "durationSeconds": 42, "event": { "…": "…" } }
```

- 重复 stop 不报错（`duplicate:true`）。`lost` 只由服务端写，适配器发 `lost` → `422`；`timeout` 是服务端遗忘超时用的词，适配器不要用。
- 语义全文：nexus-core 契约「AI 代理运行」。

## 三、相位词表

| 相位 | 意思 |
|---|---|
| `working` | 代理在干活 |
| `waiting_input` | 停下来等人**说话** |
| `waiting_permission` | 停下来等人**批准**一个动作 |
| `idle` | 一轮做完了，没在等什么具体的东西 |
| `error` | 一轮因出错结束（限流、认证失败……） |

工具自己的事件怎么映射到这五个词是适配器的事（Claude Code 的映射表在 `tools/agent-hooks/README.md`）。
拿不准就少报：只报 `start` / `stop` 的工具也是一条合法的泳道（整段当 `working` 画）。

## 四、活性：心跳与失联（规范性）

钩子式的适配器只在工具有事件时才说话。工具崩了、被杀了、终端被关了，`stop` 永远不来，泳道就停在最后的相位上。
所以：

- **信号**：被收下的 `start`、`phase`、`heartbeat` 都是信号，都会更新这条运行的 `lastSeenAt`。
- **声明**：`start` 里带 `heartbeat: true`，或者发过一次 `heartbeat`，这条运行就是「会发心跳的」。
- **失联**：会发心跳的运行，距最后一次信号超过 **1800 秒（30 分钟）** 即失联。
  - 读端（`GET /api/core/views/lanes`）不写任何东西，只把它标成 `lost: true`、带上 `lastSeenAt`，它不再算在干活 / 在等人。
  - 之后服务端第一次有机会时把它关掉：`outcome: "lost"`，**结束时刻 = 最后一次信号的时刻**（不是被发现的时刻，
    也不是「开始 + 上限」），所以失联不会把代理时长撑大。
- **间隔**：服务端在 `start` / `heartbeat` 响应里给 `heartbeatSeconds`（当前 **900，15 分钟**，是失联线的一半）。
  适配器照这个值发，没拿到就用 900，并钳在 [60, 900] 里（2026-10-09 PR #96 起上限由 3600 收紧：适配器至少每 `lostAfterSeconds / 2` 发一次，
  即失联线 1800 秒的一半；服务端给了更大的值也按上限用）。**一次没发成（连不上 / 超时 / 5xx）应当在一两分钟内补发**，
  否则下一次正常的心跳正好踩在线上。
- **不声明就不管**：从不发心跳的适配器（老版本、裸 `curl`、只包一条命令的脚本）不受活性规则影响，
  仍然只有服务端的遗忘超时兜底（`NEXUS_AGENT_RUN_TIMEOUT_HOURS`，缺省 12 小时，`outcome: "timeout"`）。
  会发心跳的运行**不看**这个上限（它现在只是给不发心跳的运行留的安全网），但有自己的**安全上限 7 天**
  （`AGENT_DECLARED_MAX_SECONDS`）：到了就按 `outcome: "timeout"` 关，结束 = 开始 + 7 天；之后的信号回 `closed`，
  按「五」重新 `start` 即可。
- **时长是进程寿命，不是活动量**：一条泳道的 `durationSeconds` 从 `start` 算到结束，工具开着没关就一直在涨
  （周末没关的会话会记满 7 天）。分辨「真在干活」要看相位时间（working / waiting / idle），不要看总时长。
- **`beatSource`**（选填，`^[a-z0-9][a-z0-9_-]{0,31}$`）：适配器有不止一种发心跳的办法时，用它标明这次是哪一种
  （参考适配器用 `companion` / `monitor` / `wrapper`）。服务端只把它当标签记在运行上，连同收到的心跳次数 `beatCount`
  一起在 `views/lanes` 里给出，运行结束后留在那条事实里——用来事后比较哪种办法更可靠，不影响任何判定。

语义全文、读端字段、落账形状：nexus-core 契约「心跳与失联」。

## 五、运行被服务端关了之后

机器睡了一觉、网络断了半小时：适配器再说话时，那条运行可能已经被判了失联。

1. `phase` / `heartbeat` 回 `{"applied": false, "reason": "closed"}`；`stop` 回 `duplicate: true`（`outcome` 是 `lost`）。
   都是 `200`，不是错误。
2. 工具其实还活着的话（心跳回 `404` 也算：服务端库重置 / 换了租户，不认这个 `runId` 了），适配器带**原来的 `clientKey`** 再 `start` 一次，
   **只试这一次**，重开也失败就先停发，等工具的下一个事件再说：得到一条新运行（`201`，新的 `runId`，
   从此刻算起），之后的相位 / 心跳发给新的 `runId`。旧的那条保持 `lost`，两条不合并。
3. 工具已经没了的话什么都不用做。

## 六、对适配器的要求（规范性）

适配器跑在别人的工具里，**绝不能拖慢或打断它**：

- **短时限**：每个请求的总时限 ≤ 3 秒（是「总」时限，不是单次 socket 操作的超时）。
- **失败就丢**：连不上、超时、4xx、5xx——都只是「这次没记上」。不重试到成功、不排队攒着、不让宿主工具报错；
  适配器进程一律以 0 退出。唯一值得补发的是心跳（见「四」），而且只是下一轮再发一次。
- **服务端给的数当不可信**：`heartbeatSeconds` 只认正整数（布尔、浮点、`NaN`、字符串、零、负数一律当没给，用 900），
  再钳到 [60, 900]，而且**每次响应都重新钳**；响应体只读有限的字节数（协议里的响应都是几百字节）。
- **不走系统代理、不跟重定向**：Cockpit 多半在本机 / 局域网；跟着 3xx 走会把令牌带去别的源。
- **空着的时候也要有心跳**：钩子没有事件就不会跑，所以声明了心跳的适配器得另有办法在工具空闲时发——
  一个随工具生死的小进程、工具自己的定时器 / 后台任务机制、包装器里的一个线程，都行。那个办法还应当能
  发现「工具没了」，并替它发 `stop`。做不到（认不出工具的进程、没有可靠的存活检测）就**不要声明心跳**，老老实实让遗忘超时兜底，
  比声明了又发不出来（半小时后被判失联）强。
- **一条运行一个心跳源**：同一条运行同时有两个进程在发心跳没有害处，但没有意义；适配器自己保证只有一个。

## 七、隐私：什么离开这台机器

只有上面请求体里列出的字段。具体到参考适配器：

- **发**：代理名与泳道名（工作目录**名**，或用户给会话起的名字）、工具名、模型名、相位、时刻、
  短标签 `detail`（工具名、通知种类、错误种类这样的固定词）、不透明的 `clientKey`、任务 / 项目 id。
- **不发**：提示词、回复、工具的入参与输出、文件内容、完整路径、原始会话号、环境变量。
- `label` / `match` / `detail` 是适配器能自由填的三个文本字段：**不要往里放正文**。

## 八、例子

### curl

```bash
BASE=http://127.0.0.1:8800; AUTH="Authorization: Bearer $COCKPIT_TOKEN"; J="Content-Type: application/json"
RUN=$(curl -fsS -m 3 -H "$AUTH" -H "$J" "$BASE/api/core/agents/start" \
  -d '{"agent":"garden","tool":"my-cli","phase":"working","clientKey":"k-1","heartbeat":true}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["runId"])')
curl -fsS -m 3 -H "$AUTH" -H "$J" "$BASE/api/core/agents/$RUN/phase" \
  -d "{\"phase\":\"waiting_input\",\"at\":\"$(date -Iseconds)\"}"
curl -fsS -m 3 -H "$AUTH" -X POST "$BASE/api/core/agents/$RUN/heartbeat"      # 每 heartbeatSeconds 一次
curl -fsS -m 3 -H "$AUTH" -H "$J" "$BASE/api/core/agents/$RUN/stop" -d '{"outcome":"done"}'
```

### 参考客户端（Python 标准库，约 20 行）

```python
import json, threading, urllib.request
from datetime import datetime, timezone

class Lane:
    def __init__(self, base, token, agent, tool, key):
        self.base, self.token, self.start_body = base.rstrip("/"), token, {
            "agent": agent, "tool": tool, "clientKey": key, "heartbeat": True, "phase": "working"}
        self.run, self.every, self.done = None, 900, threading.Event()
        self._start()
        threading.Thread(target=self._beat, daemon=True).start()
    def _post(self, path, body=None):
        try:                                           # 3 秒时限；任何失败都只是「这次没记上」
            head = {"Content-Type": "application/json", **({"Authorization": f"Bearer {self.token}"} if self.token else {})}
            req = urllib.request.Request(self.base + path, json.dumps(body or {}).encode(), head, method="POST")
            return json.load(urllib.request.urlopen(req, timeout=3))
        except Exception:
            return {}
    def _start(self):
        out = self._post("/api/core/agents/start", self.start_body)
        self.run, self.every = out.get("runId"), min(max(out.get("heartbeatSeconds", 900), 60), 900)
    def _signal(self, path, body=None):
        if self.run and self._post(f"/api/core/agents/{self.run}/{path}", body).get("reason") == "closed":
            self._start()                              # 被服务端收了而我们还活着：同 clientKey 重开
    def _beat(self):
        while not self.done.wait(self.every):
            self._signal("heartbeat")
    def phase(self, phase):
        self._signal("phase", {"phase": phase, "at": datetime.now(timezone.utc).astimezone().isoformat()})
    def stop(self, outcome="done"):
        self.done.set()
        if self.run: self._post(f"/api/core/agents/{self.run}/stop", {"outcome": outcome})
```

（示意用：`urlopen(timeout=3)` 只是单次 socket 操作的超时，生产用的适配器要做成总时限，见 `tools/agent-hooks/cockpit_client.py`。）

## 九、换实现要满足什么

- **换服务端**：四个端点的请求 / 响应形状与「四」「五」的规则照本文件；`heartbeatSeconds` 必须小于失联线的一半或与之相等。
- **写新适配器**：满足「六」「七」；至少实现 `start` + `stop`，相位与心跳按能力加。

## 变更记录

| 日期 | 版本 | 变更 |
|---|---|---|
| 2026-10-09 | v1 | 首版。仓主 2026-10-09：代理泳道全靠 CLI 的钩子，CLI 崩了没人说 stop，泳道要挂到 12 小时的遗忘超时——「同意加心跳，12 小时太长，改成 30 分钟；15 分钟一次心跳」「要通用，走 HTTP，哪个 CLI 都能用」「那就写契约」。把 nexus-core 既有的 `start` / `phase` / `stop`（v2.1、v2.4、v2.13）与本次新增的 `heartbeat` 和活性规则（v2.18）收成一份面向适配器的协议；`beatSource` / `beatCount` 供比较不同的心跳办法 |
| 2026-10-09 | v1 | 未发布前的修订（PR #90 审核，只增）：声明过心跳的运行有 7 天的服务端安全上限（`timeout`）；写明时长是进程寿命不是活动量；心跳回 404 按「已结束」处理、只重开一次；「认不出工具进程就不要声明心跳」落到参考适配器 |
| 2026-10-09 | v1 | Codex 复审（只增，不改协议）：参考适配器的进程身份写明为「确认认出」才监督（`COCKPIT_CLI_PID` / 名字以 `claude` 或 `COCKPIT_CLI_NAMES` 开头的祖先；不猜辅助进程），身份 = pid + 启动时刻、由启动者取，没有启动时刻的平台不监督也不声明心跳；会话被恢复后老的发心跳进程按归属号放手；请求的错误体读取也受总时限管；`runId` 只发 `[A-Za-z0-9_-]{1,64}` |
| 2026-10-09 | v1 | 简化（未发布，原地修订；只涉及参考适配器，协议不变）：发心跳的方式是静态配置 `companion`（缺省，钩子起伴随进程，装成插件时也是）/ `monitor`（显式）/ `off`，没有 auto、备用进程、宽限期；两种起法只靠 `.beat` 文件锁互斥，唯一的交接是有界的 `--wait`；每个改状态的操作（开 run 落状态、相位、改名 / 重开、收尾）持会话锁，拿不到锁就不写状态、不发依赖它的改状态请求（SessionStart 连 `start` 都不发）；`start` → 落状态 → 失败则 `stop` 在同一临界区内；钩子每次调用一个 3 秒总预算；请求卡死是终态（发心跳的进程整个退出）；响应体读取的时限是协作式的，硬上界是等待方不等它 + 进程退出 |
| 2026-10-09 | v1 | PR #96 复审（只收紧适配器一侧，线上协议不变）：适配器至少每 `lostAfterSeconds / 2`（现 900 秒）发一次心跳，客户端钳 [60, 900]；`stop` 没报成时适配器有界重试（约 1 分钟）；心跳请求有整次交换的绝对时限；已知上限：会话锁 2 秒内拿不到时本地 `lastPhase` 不写（相位请求照发，之后的「批准后继续」可能不报 `working`，下一个 Stop / UserPromptSubmit 纠正）；寿命上限按循环圈数算、不是墙钟（休眠 / 慢请求会拉长）；改名卡在最后检查与写之间超过 SessionEnd 的等锁时间可能复活状态 |
| 2026-11-12 | v1 | 只增（只涉及参考适配器，线上协议不变）：后台一次性会话不开运行，见「后台一次性会话」 |
| 2026-12-22 | v1 | 只增：第五个端点 `POST /api/core/agents/{runId}/usage`（这条运行到现在用了多少 token），见「用量」。仓主 2026-12-22：先做时间管理和 token 审计；不给某个策略包单开接口，用量走这份通用协议，适配器照它发 |
| 2026-12-22 | v1 | 只增：`start` 的选填字段 `startedAt`（这条运行真正开始的时刻），见「开始时刻」。适配器晚知道一条运行时用：Codex 只在一轮结束时才通知，那时才 `start`，之前那一轮的时间原来会丢 |
| 2026-12-22 | v1 | 只增：服务端停机之后不立刻判失联、带心跳的运行 `startedAt` 可往前填 7 天，见「服务端停机之后」 |
| 2026-12-23 | v1 | 只增：私人文件夹——员工申请、管理员批准，算数的文件夹里只报用量（`agents/private-folders`、`agents/private-usage`），见「私人文件夹」。仓主 2026-12-22：「管理员批准，看完整路径」 |

## 后台一次性会话（2026-11-12 追加，只涉及参考适配器）

仓主 2026-11-12：泳道上很多运行出现十几秒就消失。查实是别的程序在后台替人起的一次性会话（官方插件 security-guidance 每次 `git commit` / `git push` 之后起的安全审查），不是人在用，也不是人派出去干活的代理。仓主：不能按「活跃多久以内不计入」处理。

- 适配器只认起会话那一方给的**明确标记**，不看会话长短。带标记的会话，钩子对它的全部事件什么都不做：不发 `start`、不报相位、不发心跳、不发 `stop`。
- 标记（进程环境变量）：
  - `COCKPIT_NO_RUN=1`：起会话的程序自己声明「这不是一条要记的运行」。
  - `SECURITY_GUIDANCE_DISABLE=1` 且 `CLAUDE_CODE_ENTRYPOINT` 以 `sdk` 开头：security-guidance 的审查会话。只有前一个而入口是 `cli` 的（人自己关插件）照常记。
- 没有标记的 SDK 会话照常记。
- 这些会话的时间不进任何泳道、不算代理工时。

## 用量 `usage`（规范性，2026-12-22 追加）

第五个端点：这条运行到现在用了多少 token。认证、租户同前四个；`report` 范围的令牌可以调（`contracts/auth.gate.v1` v1.5）。
前文写「四个端点」的几处（「一」的基址与令牌范围、不带令牌的上报、「九」换服务端要满足什么）对它同样适用；适配器不实现它也是一条合法的泳道。
实现与语义全文：nexus-core 契约「代理的 token 用量」（v2.63）。

### `POST /api/core/agents/{runId}/usage`

```jsonc
// 请求
{ "at": "2026-12-22T16:05:03+08:00",   // 必填，带时区偏移：读到这组数的那一刻
  "model": "gpt-5.1-codex",            // 选填，1–64 字符：这组数是哪个模型的
  "tokens": {                           // 必填，四个数都要给，非负整数
    "input": 182340,                    //   输入，含命中缓存的部分
    "cachedInput": 150112,              //   其中命中缓存的输入（≤ input）
    "output": 9120,                     //   输出，含推理
    "reasoningOutput": 3004 } }         //   其中推理的输出（≤ output）
// → 200
{ "runId": "run_…",
  "applied": true,                      // false 时看 reason
  "reason": null,                       // "duplicate"（同一 at 同一组数，已有）| "closed"（运行已结束）
  "tokens": { "input": 182340, "cachedInput": 150112, "output": 9120, "reasoningOutput": 3004 } }  // 服务端此刻记着的总数
```

- **四个数都是这条运行开始以来的累计值**，不是这一轮的增量。丢一次上报不会少算。一个工具会话接着干了几条运行时，由适配器减掉这条运行开始时的基数。
- 服务端每次上报都记下（按 `at` 排，乱序到达没关系）；这条运行的用量 = 各次上报里每个数的最大值。适配器重启后从小数报起，不会把总数报小。
- 数从工具自己的记录里读（Codex 的 rollout、Claude Code 的会话记录），不要让模型自己报。工具分得更细的数怎么并进这四个由适配器定；Claude Code 的缓存写入算进 `input`、不算进 `cachedInput`。
- `at` 早于运行开始的钳到开始；超前服务端时钟 300 秒以上 → `422`。`cachedInput > input`、`reasoningOutput > output`、负数、不是整数、少给一个数、多了未知字段 → `422`。`runId` 不存在 → `404`。
- 每次被收下的上报（含 `duplicate`）都算一次信号（见「四」）。
- **运行已经结束** → `applied:false, reason:"closed"`，不记，`tokens` 是结束时落账的总数（从没报过为 `null`）。最后一次用量要在 `stop` 之前报。
- 上报条数上限 2000。到了上限，新的一条并进按 `at` 排最后的那条，总数不受影响。
- 隐私（补「七」）：这个端点让离开这台机器的东西多了四个数和模型名，没有别的。

## 开始时刻 `startedAt`（规范性，2026-12-22 追加）

有的工具只在一轮结束时才通知适配器（Codex 的 notify），有的适配器要等代理申报了去向才开运行。这时 `start` 发出去已经晚了，而服务端一直把「收到 `start` 的那一刻」记成开始：早于它的相位会被钳到起点，开始之前干的那一轮就没算进代理时间。

`POST /api/core/agents/start` 的请求体追加一个选填字段：

```jsonc
{ "agent": "garden", "tool": "codex",
  "startedAt": "2026-12-22T15:41:07+08:00" }   // 选填，带时区偏移：这条运行真正开始的时刻；不给 = 服务端收到请求的那一刻
```

- 给了就按它记开始：响应里的 `startedAt` 是同一个时刻（服务端换成 UTC 的写法回出），之后 `at` 不早于它的相位、用量都不再被钳。`start` 里带的 `phase` 记在这个时刻。
- 超前服务端时钟 300 秒以上、早于此刻 24 小时以上、没有时区偏移、不是时刻 → `422`。超前但在 300 秒以内的当成此刻。
- `start` 里没有声明 `heartbeat: true` 的运行，遗忘超时从 `startedAt` 起算（参考服务端缺省 12 小时）：早于这个超时的 `startedAt` 同样 → `422`，否则开出来就是一条已经超时的运行。
- 适配器收到带 `startedAt` 的 `start` 回 `422`：去掉这个字段再发一次，不要把这条运行当成被拒。
- 只对**新开**的运行有意义：同 `clientKey` 的运行还在跑时照旧回原来那条，这次带的 `startedAt` 不采用。
- 不带令牌开的运行（`unverified`）不采用它。
- 活性规则不变：最后一次信号的时刻是服务端收到 `start` 的那一刻，不往前填。运行的时长从 `startedAt` 起算，各种上限（遗忘、7 天）也从它起算。

## 服务端停机之后（规范性，2026-12-22 追加）

服务端可能跑在夜里关机的电脑上。适配器的做法：

- 发不出去的记录排队，服务端回来后**按时间顺序**补发（`start` 带真实的 `startedAt`，再 `phase` / `usage`，最后 `heartbeat` / `stop`）。补发的 `at` 没有「太旧」的下限。
- 服务端回来后的**第一个心跳超时窗口（1800 秒）内不会关运行**：失联的参照是 `max(最后一次信号, 服务端启动时刻)`。窗口内有信号，运行照旧活着；整个窗口没有信号，才以 `lost` 关在它真实的最后一次信号。
- 声明了 `heartbeat: true` 的运行，`startedAt` 可往前填至 **7 天**（不声明的仍是 `min(24 小时, 遗忘超时)`），超了 `422`。
- 已被服务端关掉的运行不会重开：补发给它的记录得到通常的 closed 回答（见「五」），适配器照「五」带原来的 `clientKey` 开一条新运行。

## 私人文件夹（规范性，2026-12-23 追加）

员工可以把自己电脑上的文件夹申请成私人文件夹；**管理员批准之后**，在里面干的活不上报，只报用了多少 token。接口全文：nexus-core 契约 v2.66。

**申请**（员工自己动手，适配器提供命令）：

- 先把这句话显示给员工，并要他明确确认（例如输入 `yes`）才继续：「请不要在私人项目以外的工作中关闭此审计。」
- `POST /api/core/agents/private-folders`，体 `{"path": "<这台机器上的绝对路径>", "clientKey": "<这台机器的不透明 id>"}`。`201` / `200` = 已提交，等管理员批准；`403` = 管理员没有给这个员工开放私人文件夹；`422` = 路径不合格或太多了。
- 撤回：`POST /api/core/agents/private-folders/withdraw`，体 `{"id"}`。

**哪些文件夹算数**：`GET /api/core/agents/private-folders` 回 `{"allowed", "folders"}`。`allowed` 为真、`status` 是 `approved`、`clientKey` 是这台机器的，才算数。适配器启动时读一次，之后至少每 10 分钟读一次；员工刚申请、刚撤回之后立刻再读。

- 读不到（网络不通、旧版 cockpit 回 `404`、`401` / `403`）= **没有算数的私人文件夹**，一切照常上报。宁可多报，不可少报。
- 待批准、被拒绝、已撤回、开关关着的，都不算数：照常上报。

**在算数的私人文件夹里（含子文件夹）干的活**：不开运行，不发 `start` / 相位 / 心跳 / 用量 / `stop`，也不提议项目或任务。只报：

```
POST /api/core/agents/private-usage
{ "date": "2026-12-23",            // 必填，这台机器本地的日历日
  "clientKey": "<这台机器的不透明 id>",   // 必填，1–128 码点，与申请时用的相同；不得含路径、文件夹名、用户名
  "tokens": { "input": 0, "cachedInput": 0, "output": 0, "reasoningOutput": 0 } }   // 规则同「用量」
```

- `tokens` 是这个 `(date, clientKey)` 当天到现在、在所有算数的私人文件夹里的**累计值**；服务端每个数留历来最大值，重试、乱序都不会报小。
- `200 {"date", "tokens"}`。`403` = 此刻没有算数的文件夹（刚被撤销批准等）：停止按私人处理，重新读清单。别的字段（路径、名字、模型……）一律 `422`。
- 需要 `write` 范围的令牌。

**会话中途变了**：一个会话开始时所在的文件夹算数，中途不再算数（管理员撤销、员工撤回），从知道的那一刻起照常上报（`start` 可带 `startedAt` 把这一轮的开始时刻填回去）；反过来，开始时不算数、中途变成算数的，到这条运行结束为止照常上报。
