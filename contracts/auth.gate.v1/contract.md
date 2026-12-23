# auth.gate.v1 —— 一道登录门（开放契约）

> **契约 id**：`auth.gate.v1`。**当前版本 v1.13**（2026-12-23，纯追加，见文末变更记录）。
>
> **v1.13**：管理端口上，登录的团队管理员不管有没有在看成员，都能调跨员工的待批准私人文件夹两处（`GET api/core/team/private-folders`、`POST api/core/team/private-folders/decision`）。见「管理端口：只能由管理员做的写入」节。
>
> **v1.12**：管理端口上，管理员看着成员时再多放行两处：恢复、清除员工删掉的分区、项目、任务（`POST api/core/planner/deleted/restore`、`…/purge`）。见「管理端口：只能由管理员做的写入」节。
>
> **v1.11**：管理端口上，管理员看着成员时多放行三处只能由管理员做的写入（私人文件夹的开关与批准、导入数据）。见「管理端口：只能由管理员做的写入」节。
>
> **v1.10**：管理端口与员工端口。网关告诉认证服务请求从哪个端口进来；管理员账号只能在管理端口用，员工账号只能在员工端口用，两边的登录 cookie 名字不同；管理接口在员工端口一律 `404`。见「管理端口与员工端口」节。网关不带端口头时行为与 v1.9 完全一样。
>
> **v1.9**：管理员设的密码（网页建账号、重设，或命令行 `--must-change`）必须在第一次登录时由本人改掉，改之前这个账号什么都做不了。见「首次登录必须改密码」节。
>
> **v1.8**：团队管理员能在网页上建账号、停用 / 启用账号、重设成员的密码；每个人能自己改密码。见「团队：管理员管账号；自己改密码」节。
>
> **v1.7**：团队管理员看着某个成员时，可以替他改三处设置（账号级设置、设备的检测设置、「允许 AI 直接改分类规则」）；别的写入照旧不放。见「团队：管理员改成员的设置」节。
>
> **v1.6**：团队管理员（`AUTH_TEAM_ADMINS` 里的账号）可以切换到某个成员，**只读**地看那个成员的数据。见「团队：管理员只读看成员的数据」节。没设这个变量时一切不变。
>
> **v1.5**：上报面多一个端点 `POST <前缀>api/core/agents/{runId}/usage`（`contracts/agent.lane.v1`「用量」）。`report` 范围与匿名上报可以调它；别的一切不变。
>
> **v1.4**：设备令牌带**权限范围**（`report` ⊂ `read` ⊂ `write`），可以**单个吊销**、可以列出；不带任何凭据的请求在单人模式下**只能上报**。见「权限范围与匿名上报」节。v1.3 的令牌与行为不变（= `write`）。
>
> **v1.3**：设备令牌也开 `<站点前缀>api/mcp/`。占位实现已跟上（v0.3 AI 桥实现 PR，`_api_uri`）。
>
> **状态**：规范性。本文件描述的每一条行为都能在 `stub/auth_stub.py` 里找到对应代码，
> 按函数名引用（`token_tenant`、`_login` 等）——**不确定的地方以代码为准，不是以这份
> 文档的措辞为准**。若 stub 改了行为却没同步改这里，或者这里写的东西 stub 根本做不到，
> 说明二者出现了分歧，**先改契约、再改代码**。
>
> **版本号语义**：`v1` 之内只接受**不破坏现有消费方**的追加式变更——新增可选响应字段、
> 可选响应头、新端点。任何会改变**现有端点**的状态码含义、请求/响应形状，或者收紧/放松
> 下面「三条不变量」任何一条的改动，都是**破坏性变更**，必须发布 `auth.gate.v2` 并与
> `v1` 并行存在。理由：契约一经发布，唯一耦合点就是这个 id——任何换掉 `auth.gate.v1`
> 实现的人，都是照着这份文档的承诺去接的。

## 这个契约是什么 / 不是什么

**是**：一道门。校验来人（共享口令，或者账号+密码，或者任何等价的会话机制），通过就发
一个会话凭证，之后每次访问受保护资源前验一次这个凭证；验过的时候**可以**顺带告诉网关
「这是谁的数据」（租户，v1.1）。

**不是**：账号系统。契约只规定门的对外行为，下面这些能力**不在契约内**，消费方不许假设
它们存在：

| 能力 | 状态 |
|---|---|
| 注册 / 建新用户 / 账号管理 | 不在契约内。占位实现用命令行加账号（见「占位实现」），那是实现细节 |
| 找回密码 | 不在契约内 |
| 权限分级（普通用户/管理员…） | 不在契约内——门只有「过」与「不过」两态 |
| 第三方登录（OAuth/SSO/…） | 不在契约内 |
| 监护人同意 / 年龄校验 | 不在契约内 |

契约**只**规定「是谁」的两个出口：`verify` 的 `X-Nexus-Tenant` 响应头，与
`GET /api/auth/me` 的最小形状。

**为什么划这条线**：开源版面向「随便什么人 clone 下来自己跑」，不该替所有下游预先做
「要不要上一套真实账号系统」的决定——捆绑账号系统意味着替他们背下注册流程、密码存储、
找回邮件这些安全责任。需要真账号系统的人写一个实现本契约的新服务替掉 `stub/`，
**网关那边一行都不用改**（`contracts/gateway.v1` 的 `AUTH_UPSTREAM`）。

## 端点

全部前缀 `/api/auth/`。下面没列的路径，占位实现一律 `404`、无 body。替换实现可以在这个
前缀下加自己的端点（gateway.v1 把整个前缀转给认证服务），但**网关不给这个前缀设门**，
非登录端点须自己鉴权。

### `GET /api/auth/health`

| | |
|---|---|
| `200` | `{"status":"ok", ...}`（`application/json`） |

健康检查**不做任何凭证校验**——它必须对没登录的探测器也能打通。

v1.1 占位实现追加两个字段（可选，替换实现可以不给）：`accounts`（开了账号登录且至少
有一个账号）、`sharedPassword`（开了共享口令）。v1.4 再加 `anonymousReport`（此刻不带凭据能不能上报）。自带登录页据此决定显示不显示「账号」
一栏；拿不到这两个字段就当只有共享口令。

### `GET /api/auth/verify`

| | |
|---|---|
| 请求 | 无 body；读 `Cookie` 头里的会话 cookie。（v1.2）带了 `Authorization: Bearer <设备令牌>` 时改读令牌，见下 |
| `204` | 会话有效——**无 body**。**可以**带响应头 `X-Nexus-Tenant: <租户 id>`（v1.1） |
| `401` | 没登录：cookie 缺失 / 签名不对 / 已过期 / 账号已删 / 校验过程抛出任何异常——**无 body**。（v1.2）令牌无效、已吊销、或不是打接口的请求，同样 `401` |
| `403` | （v1.1，可选）登录了，但当前**没有可用租户**（例：家长账号还没选孩子）——**无 body**。（v1.4）设备令牌有效但**范围不够**，同样 `403` |

- **租户头**：格式 `^[A-Za-z0-9_.:-]{1,64}$`（与 gateway.v1、nexus-core 同一格式）。
  不带 = 单一默认租户（nexus-core 的 `u_local`）。网关把它设到每一条受保护转发上，并
  覆盖客户端自带的同名头（gateway.v1 第五节）。
- **多用户实现的纪律**：登录了却给不出租户时回 `403`（或 `401`），**不要回不带租户的
  `204`**——那等于把这个人放进单一默认租户，和所有同样漏了头的人共用一份数据。下游
  （nexus-core `NEXUS_TENANT_STRICT=1`）会兜底拒绝，但源头就该响亮。
- 网关对 `403` 回 `403`（不跳登录页）；这三个状态码之外 nginx 一律当 500。

**设备令牌（v1.2，可选）**：桌面同步程序、AI 代理的钩子这类**没有浏览器 cookie** 的
调用方，带 `Authorization: Bearer <令牌>` 调 `/api/core/*`。

- **只开接口，不开页面**：只有网关转来的 `X-Original-URI`（原始请求的 `$request_uri`，
  含站点前缀、未解码）的路径落在 `<站点前缀>api/core/` 下（v1.3 起也含 `<站点前缀>api/mcp/`，
  给用户自己的 MCP 客户端用，见 `contracts/mcp.tools.v1`）时才认令牌；缺这个头、或落在
  别处（`/hive/`、`/login/`、`/api/auth/`……）一律 `401`。判断前先解一遍 `%XX`，路径里
  有 `.` / `..` 段或反斜杠也 `401`——nginx 按**解码、规范化之后**的路径匹配 location，
  `/api/core/%2e%2e/%2e%2e/hive/` 在它眼里是 `/hive/`，不识破这一层令牌就能开页面。
  查询串不参与判断。
- **带了 Bearer 就只看令牌**，不回落到 cookie：令牌无效就是 `401`，哪怕同时带着有效
  cookie。别的认证方案（如 `Basic`）不算令牌，照旧看 cookie。
- `204` 的租户头与 cookie 路径完全一样：账号令牌带该账号的租户；共享口令身份的令牌
  **不带租户**（= `u_local`）。
- 令牌与会话 cookie **互不通用**：令牌塞进 cookie、cookie 值当令牌，都是 `401`。
- 三条不变量对令牌路径一样成立（无 body、无 IO、任何异常 `401`）。
- （v1.4）令牌可以带范围，`204` 多回 `X-Nexus-Scope`；什么凭据都不带的请求可以只放行上报面。见「权限范围与匿名上报」节。

代码：`do_GET` 的 verify 分支、`verify_access`、`token_tenant`、`device_identity`、`_api_area`。

### `GET /api/auth/me`（v1.1）

| | |
|---|---|
| `200` | `{"ok": true, "user": {"id": "<租户 id>", "name": "<显示名>"}}` |
| `401` | 没登录（同 verify 的 401 判据） |
| `403` | 登录了但没有可用租户（同 verify 的 403），body 可带原因码 |

- **冻结的最小形状**：`ok`、`user.id`、`user.name` 三个字段。实现可以再加字段，不得
  改这三个的含义。
- `user.id` **等于** verify 在同一会话下给出的租户 id；verify 不带租户（单一默认租户）
  时为 `"u_local"`。
- 消费方把**任何非 200** 一律当「没有可用租户」处理，不要只判 401。

代码：`do_GET` 的 me 分支。

### `POST /api/auth/login`

| | |
|---|---|
| 请求体 | JSON 对象：`{"password": "<string>"}`，或 `{"username": "<string>", "password": "<string>"}`（v1.1） |
| `204` | 通过——响应带 `Set-Cookie`（新签发的会话），**无 body** |
| `401` | 账号或口令不对（缺字段按空串比对，同样判不对）——**无 body** |
| `400` | `Content-Length` 不是合法整数（**断开连接**）；或请求体不是合法 JSON 对象（不断连）——**无 body** |
| `413` | `Content-Length` 为负，或超过 4096 字节——**无 body**，**断开连接** |
| `429` | （v1.1）同一来源错太多次，暂时拒绝，带 `Retry-After`——**无 body** |

- 不带 `username`（或为空）= 共享口令登录；带 = 账号登录。实现可以只支持其中一种，
  不支持的那种按 `401` 处理。
- 账号不存在与口令错**不可区分**：同一个 `401`，耗时也要相近（占位实现对不存在的账号
  照样算一遍哈希），否则能拿来枚举账号。
- `login` 在任何分支下都不返回 body。

代码：`_login`、`check_login`、`FailLimiter`。

### `POST /api/auth/tokens`（v1.2，可选）

登录了的网页用户给自己发一个设备令牌——Windows 用户不必碰 docker 命令行。

| | |
|---|---|
| 鉴权 | **只认会话 cookie**，不认 Bearer（令牌不能换出新令牌） |
| 请求 | 必须 `Content-Type: application/json`；body 可空，或 `{"label": "<≤64 字符>"}`。（v1.4）`{"name"?: "<≤64 字符，不含控制字符>", "scope"?: "report" \| "read" \| "write"}`——`name` 与 `label` 同义，`scope` 缺省 `write` |
| `201` | `{"token": "<令牌>", "tenant": "<租户 id>", "expiresAt": "<UTC ISO 8601>"}`（`application/json`）。`tenant` 与 `/me` 的 `user.id` 同义（共享口令身份为 `"u_local"`）。（v1.4 追加字段）`id`、`name`、`scope`、`createdAt`、`expiresAt`，同下面列表里的一条 |
| `401` | 没有有效会话 cookie（只带 Bearer 也是 `401`）|
| `400` | body 不是 JSON 对象、`label` 不是字符串或超长；`Content-Length` 不是合法整数（**断开连接**）。（v1.4）`name` 含控制字符、`scope` 不是三个取值之一 |
| `409` | （v1.4）这个身份名下未到期的令牌已到上限（占位实现每个身份 100 个、全部身份合计 1000 个）。**吊销一个就腾出一个名额**（吊销 = 删记录） |
| `413` | `Content-Length` 为负或超过 4096 字节（**断开连接**）|
| `415` | `Content-Type` 不是 `application/json` |
| `503` | 本实例不发令牌（占位实现：没设 `AUTH_SECRET`，或没有令牌文件）、或写令牌文件失败 |

- `Content-Type` 的要求是 CSRF 防线：跨站表单发不出这个类型，跨站 `fetch` 带它要先过
  CORS 预检（本服务不回 CORS 头）；再加上 cookie 本身 `SameSite=Lax`。
- `label` v1.2 / v1.3 的占位实现只校验、不存；v1.4 起存下来（`name`），列表里看得到。
- 令牌只出现在这个响应体里，**任何日志都不许记令牌**。

### `POST /api/auth/tokens/revoke`（v1.2，可选）

| | |
|---|---|
| 鉴权 / 请求 | 同 `POST /api/auth/tokens`（cookie、`application/json`、body 可空）|
| `204` | 调用者这个身份（租户）的**全部**设备令牌作废，无 body。别的身份不受影响。（v1.4）body 带 `{"tokenId": "<令牌 id>"}` 时**只作废这一个**（记录随即删掉，名额立刻回来；再吊销同一个 id 回 `404`，同「没有这个令牌」）|
| `404` | （v1.4）带了 `tokenId`，但自己名下没有这个令牌（别人的、到期清掉的、从没有过的，同一个回答）|
| 其它 | `401` / `400` / `413` / `415` / `503` 同上；带了 `tokenId` 但不是 16 位十六进制的字符串（含 `null`）→ `400`，不会当成「吊销全部」 |

吊销之后新发的令牌照常可用。占位实现在本进程立即生效；命令行吊销 `RELOAD_EVERY`（2 秒）
内生效。

代码：`_tokens`、`_read_json`、`token_state`、`issue_device_token`。

### `GET /api/auth/tokens`（v1.4，可选）

| | |
|---|---|
| 鉴权 | **只认会话 cookie**（设备令牌看不到令牌列表）|
| `200` | `{"tokens": [{"id", "name", "scope", "createdAt", "expiresAt"}]}`——自己名下未到期、没被吊销的令牌，按签发时间排。时间是 UTC ISO 8601 |
| `401` / `503` | 同 `POST /api/auth/tokens` |

- **永远没有令牌本身**：它只在签发那一次的响应体里出现，服务端哪里都没存。
- `hct1` 老令牌没有 id、没有记录，**列不出来**，也不能单个吊销——要作废它们只能吊销整个身份。
- 不支持的实现回 `404`；消费方把非 `200` 一律当「这里不能管理令牌」。

代码：`_list_tokens`、`list_tokens`。

### `POST /api/auth/logout`

| | |
|---|---|
| 请求体 | 不读 |
| `204` | 总是如此——响应带 `Set-Cookie` 把会话 cookie 覆盖成立即过期（`Max-Age=0`），**无 body** |

`logout` 不校验当前 cookie，它做的是「让客户端清掉自己的会话」，不是「服务端吊销某个
会话」。占位实现的会话是无状态签名，吊销手段见「占位实现」。

## 三条不变量

（2026-10-09 补充，不变量 2 的一部分：**verify 路径也不做同步日志 IO**——写日志的管道一堵，所有认证请求跟着卡死。
占位实现对 `/api/auth/verify` 不记请求日志（200 / 401 / 403 与内部错误→401 都一样）；别的端点照记。）

`verify` 站在 nginx `auth_request` 的关键路径上，对**每一个**受保护请求先做一次内部子
请求。三条都围绕「它绝不能成为整个受保护面的瓶颈或单点故障」。

### 1. `/api/auth/verify` 只返状态码与租户头（v1.4：再加范围头、匿名头），不返 body

nginx `auth_request` 丢弃子请求的 body，返 body 纯属浪费，还会给人「它返了 body 我就能
读到」的错觉。要传给后端的信息只能走响应头（`auth_request_set`），v1.1 的租户头就是这
样传的。

### 2. `verify` 不做 IO、不查库

`auth_request` 是**同步**子请求：`verify` 的延迟叠加到每一个受保护请求上，它依赖的库一
抖动，整个受保护面跟着抖。占位实现的 `token_tenant` 只做字符串切分、一次 HMAC、一次整数
比较；账号信息（租户 → 会话盐）来自内存视图，由后台线程在账号文件变化时重读
（`Accounts`），不在请求里读文件。设备令牌（v1.2）同理：`device_tenant` 比对的吊销
纪元来自内存视图 `Epochs`，同一个后台线程重读令牌文件；只有发令牌 / 吊销这两个
端点在请求线程里写文件，它们不在 `auth_request` 的路径上。

### 3. `verify` 任何内部错误都必须收敛成 401，不许裸奔成 500

nginx 对 `200/204/401/403` 之外的返回一律当错误，整个上游请求失败——auth 一次意料之外
的故障就会连坐全部业务请求。宁可错误地拒绝一个合法用户（重新登录一次），也不能让 auth
的一次抖动波及全部受保护流量。`token_tenant` 用宽 `except` 把所有异常收成「无效」；
`_cookie_value` 自己解析 Cookie 头，不用标准库 `http.cookies`（畸形头在那里会抛）。
`verify_tenant` 再包一层宽 `except`：畸形、超长的 `Authorization` 头一样只是 `401`。

## 权限范围与匿名上报（v1.4）

仓主 2026-10-09：「token 可以让我们给智能体不同权限：读 / 写 / 只上报进度」「token 不是自动生成的，由用户
生成令牌、交给特定的管理智能体」「请求没有 token 的话，就只能上报」。起因：沙箱里的编码代理只需要把自己的
状态报给 cockpit，不该顺带读得到主人的任务与时间；而 v1.2 的设备令牌一律是全部接口权限，吊销只能整个身份一起。

**实现本节是可选的**（同设备令牌）。不实现的门照旧：令牌没有范围（= `write`）、匿名一律 `401`。

### 调用方分类（规范性）

verify 按请求**出示的凭据**把调用方分成四类。**出示了就只看它，绝不降级**：

| 出示的 | 类别 | 无效时 |
|---|---|---|
| `Authorization: Bearer <令牌>` | 设备令牌，范围 `report` / `read` / `write` | `401`——**不**当成匿名，也不回落到 cookie |
| 会话 cookie（值非空） | 人 | `401`（过期的会话去登录页，不当成匿名） |
| 别的 `Authorization` 方案（如 `Basic`），或不止一个 `Authorization` 头 | 不算令牌：前者照旧只看 cookie，后者一律 `401` | `401` |
| **什么都没带**（没有 `Authorization` 头、没有会话 cookie） | 匿名 | —— |

**「出示了」看头在不在，不看值是不是空**（2026-10-09 修订）：`Cookie` 里有 `cockpit_session=`（值为空）、或带了
`Authorization` 头（值为空 / 全是空白），都算出示了凭据，且是无效的 → `401`，不当成匿名。别的 cookie（如 `theme=dark`）
不算出示。否则一个因为变量没设而发出空 `Authorization` 的脚本，会被悄悄降成匿名上报。

### 范围（规范性）

三个范围**严格嵌套**：`report` ⊂ `read` ⊂ `write`。

- **`report`（只上报）**：恰好四个端点——`POST <前缀>api/core/agents/start`、
  `POST <前缀>api/core/agents/{runId}/phase`、`…/{runId}/stop`、`…/{runId}/heartbeat`（「上报面」）。
  v1.5 起上报面再加 `POST …/{runId}/usage`，共五个；下面说「上报面」的地方都包含它。
  别的什么都没有：没有任何 `GET`、没有 `<前缀>api/mcp/`、不能上传事件 / 活动 / 在场心跳。
- **`read`（只读）**：上报面 + `<前缀>api/core/` 下的 `GET` + `<前缀>api/mcp/`（MCP 只收 `POST`；
  会写的工具由 MCP 按范围拒绝，见 `contracts/mcp.tools.v1`）。
- **`write`**：v1.2 / v1.3 设备令牌的全部（`<前缀>api/core/*` 与 `<前缀>api/mcp/`）。**只许人做的端点
  对任何范围都还是只许人**（后端按「带没带 Bearer」拒绝，本契约不改它）。

**放行表（调用方 × 端点，规范性）**。门（verify）是第一道，后端是第二道；括号里写的是哪一层回的。

| 端点 | 人（会话 cookie） | `write`（含 `hct1`） | `read` | `report` | 匿名（单人模式、开关开着） |
|---|---|---|---|---|---|
| 上报面（上面四个 `POST`；v1.5 起加 `usage`，共五个） | ✓ | ✓ | ✓ | ✓ | ✓，且只能动匿名开的运行（后端） |
| `<前缀>api/core/` 的 `GET` | ✓ | ✓ | ✓ | `403`（门） | `401`（门） |
| `<前缀>api/core/` 的其它方法（上传事件 / 活动 / 心跳、计时、planner 写……；`HEAD` / `OPTIONS` 也算） | ✓ | ✓ | `403`（门） | `403`（门） | `401`（门） |
| 只许人的端点（改检测设置 / 规则、给活动配任务、改挂……） | ✓ | `403`（后端） | `403`（门；`GET` 以外） | `403`（门） | `401`（门） |
| `<前缀>api/mcp/` 只读工具 | ✓ | ✓ | ✓ | `403`（门） | `401`（门） |
| `<前缀>api/mcp/` 会写的工具 | ✓ | ✓ | 工具级拒绝（MCP） | `403`（门） | `401`（门） |
| `<前缀>api/agent/`、页面、`<前缀>api/auth/tokens*` | ✓ | `401` | `401` | `401` | `401` |

- **缺省拒绝**：`report`、`read`、匿名只认表里写明的「方法 + 路径」，别的一律不放。`write` 不看方法
  （v1.2 的行为，老网关不转方法时照常）。
- **上报面按原样字节全匹配**：对 `X-Original-URI` 去掉查询串后的**原样**路径做全匹配
  `<前缀>api/core/agents/(start|<runId>/(phase|stop|heartbeat))`（v1.5 起括号里多一个 `usage`），`runId` 只许 `[A-Za-z0-9_-]{1,64}`。
  **不解码、不规范化**——带 `%XX`、`//`、结尾 `/`、大小写不同的写法都不在表里。这样门认的路径与 nginx
  规范化后转给后端的只可能是同一个。`read` 的 `GET` 沿用 v1.2 的判法（解一遍 `%XX`、拒绝 `.` / `..` 段与反斜杠）。
- **方法只认 `X-Original-Method`**（网关转来的原始请求方法，见「消费方怎么接」）。缺这个头时 `report` /
  `read` / 匿名**什么都过不了**（失败方向是拒绝）。`X-HTTP-Method-Override` 之类的方法覆盖头不读。
- 有效令牌但范围不够 → `403`（网关回 `403`，不跳登录页）；匿名不在表里 → `401`。

### verify 多回的两个头（规范性）

| 响应头 | 何时带 | 值 |
|---|---|---|
| `X-Nexus-Scope` | 设备令牌与匿名的 `204` | `report` / `read` / `write`。**人的会话不带** |
| `X-Nexus-Anonymous` | 匿名的 `204` | `1` |

网关把这两个头**总是覆盖**着转给后端（客户端自带的同名头到不了后端，同租户头的纪律，`contracts/gateway.v1`
第九节），后端据此再拦一遍，并把匿名开的运行标成未验证（nexus-core 契约「调用方范围」节）。不变量 1 改述为
「只返状态码与这几个头，不返 body」。

### 匿名只能上报（规范性）

- **只在单人模式**：只开共享口令、一个账号都没有（数据只有 `u_local` 那一份）。有账号 = 没有可归属的租户，
  匿名一律 `401`——不猜是谁的。
- 放行时**不带租户头**（= `u_local`），带 `X-Nexus-Scope: report` 与 `X-Nexus-Anonymous: 1`。
- **开关**：占位实现 `AUTH_ANONYMOUS_REPORT`，缺省 `true`（仓主定）；`false` = 匿名一律 `401`。看不懂的取值（`maybe` 之类）占位实现拒绝启动，不静默当开。
- **这意味着什么，照直说**：开着的时候，**能连到这个端口的任何人**不带任何凭据就能往泳道里加代理运行记录。
  读不到任何东西、改不了任何已有的东西（见下面「后端的隔离」），但能加。端口只在本机 / 可信内网时这是方便；
  端口对外开放时请关掉，或者只发 `report` 令牌。
- **滥用的边界**：网关给不带 `Authorization` 的上报请求单独限速（`contracts/gateway.v1` 第九节）；后端限制
  同时在跑的匿名运行个数；字段长度沿用既有上限。
- **后端的隔离**（nexus-core 实现，写在这里是因为它是匿名能放行的前提）：匿名开的运行标 `unverified`；匿名只能
  给匿名开的运行报相位 / 心跳 / 结束，对别的运行与不存在的运行回同一个 `404`；匿名的 `clientKey` 自成一个名字空间，
  认领不到、也改不了带令牌开的运行；匿名给的 `taskId` / `projectId` / `match` 不采用（否则 404 与否就是一个
  「这个 id 存在吗」的探针）。

### `hct2`：范围写在令牌里

verify 不能查库（不变量 2），所以范围必须在令牌自己身上，并且在签名里。占位实现的新格式：

```
hct2.<签发时间戳>.<到期时间戳>.<纪元>.<范围>.<令牌 id>.<租户>.<HMAC-SHA256(AUTH_SECRET, "device2|" + 前七段 + "|" + 会话盐 + "|" + 代)>
```

- 范围、令牌 id（16 位十六进制的随机数）、到期时刻、租户都在被签的那一段里：改任何一段签名就对不上。
- 签名域是 `"device2|"`，与 `hct1` 的 `"device|"`、会话 cookie 的都不同：把 `hct1` 的各段挪进 `hct2` 的外壳
  （或反过来）签名对不上；`hct1` 的段数里也塞不进一个范围。
- **`hct1` 照常可用 = `write`**。新发的一律 `hct2`（缺省范围 `write`，脚本不用改）；`hct1` 只验不发。
- **令牌从不自动生成**：只有人发——登录了的网页会话（`POST /api/auth/tokens`）或命令行。没有任何端点、
  任何启动流程会替人发一个；设备令牌换不出新令牌（v1.2）。

### 单个吊销（规范性）

- 每个 `hct2` 令牌在令牌文件里有一条记录：`{tenant, name, scope, createdAt, expiresAt}`——
  **不含令牌本身**。verify 读的是它的内存视图（与纪元同一个后台重读），所以仍然不做 IO。
- 这张表是**白名单**：`hct2` 的 id 不在表里、或记录的租户与令牌里的不一致 → `401`。
  单个吊销 = **删掉那一条记录**（不留「已吊销」的墓碑）。于是「列得出来的」与「还能用的」是同一张表，
  手改文件删掉一条等于吊销它。
- **有界**：每个身份名下未到期的记录至多 100 条、全部身份合计至多 1000 条（身份数本身无界——含已删账号留下的
  记录——所以光有前一条不够），满了发新令牌回 `409`；吊销一个就腾出一个名额。到期的记录在下一次写文件时清掉。
  吊销整个身份（v1.2，纪元 +1）照旧，并清掉它名下的全部记录。
- 生效时间同 v1.2：网页操作在本进程立即生效；命令行 `RELOAD_EVERY`（2 秒）内。**命令行新发的令牌也一样**——白名单要等重读才有它，发出来的头两秒里是 `401`（v1.3 的 `hct1` 在令牌文件已存在时是立即可用的；脚本里发完请等一下）。重读按文件的
  「修改时间 + inode + 大小」判断变没变——同一个时间刻度里连写两次也不会漏读。

### 三条不变量照旧成立

1. **不返 body**：多的只有两个响应头。
2. **无 IO**：范围在令牌的签名里；放行表是一条预编译的正则与几次字符串比较；令牌表与纪元一样是内存视图。
   verify 的路径上没有新增任何文件访问（测试：把令牌文件删掉后的两秒内 verify 的结果不变）。
3. **任何异常 `401`**：新增的每一步都在同一层宽 `except` 之内。范围不够的 `403` 是判定结果，不是异常。

代码：`verify_access`、`_verify`、`scope_allows`、`_report_uri`、`REPORT_RE`、`device_identity`、
`issue_device_token`、`revoke_token`、`revoke_identity`、`list_tokens`、`_list_tokens`。

## 团队：管理员只读看成员的数据（v1.6，可选）

一台服务器上放着所有账号，一个账号一份数据（一个租户）。环境变量 `AUTH_TEAM_ADMINS` 里列出的账号是团队管理员；管理员打开 `<前缀>team/` 页，看到别的账号，点一个，就在只读状态下看到那个成员的蜂巢。不做跨账号汇总，不复制任何数据。局域网用的简单版。

### 配置（规范性）

`AUTH_TEAM_ADMINS`：逗号分隔的账号名，两端空白去掉，不分大小写。空或没设 = 这一节的一切都不存在，其余行为与 v1.5 完全一样。启动时读一次。共享口令身份永远不是管理员。

### `GET /api/auth/team`

| | |
|---|---|
| 鉴权 | **只认会话 cookie**，不认 Bearer |
| `200` | `{"ok": true, "members": [{"id", "name"}], "viewing": {"id", "name"} 或 null}`。`members` 是除调用者以外的全部账号，按名字排序；`viewing` 是此刻正在看的成员 |
| `401` | `{"ok": false, "error": "not_logged_in"}` |
| `403` | `{"ok": false, "error": "not_team_admin"}`——登录了但不是管理员（含没开这个功能、共享口令身份） |

### `POST /api/auth/team/view`

| | |
|---|---|
| 鉴权 / 请求 | 同 `POST /api/auth/tokens`：只认会话 cookie，须 `Content-Type: application/json`，体上限与 `400` / `413` / `415` 同上 |
| 请求体 | `{"user": "<账号 id>"}` 开始看；`{}` 或 `{"user": null}` 不看了 |
| `204` | 响应带 `Set-Cookie`：开始看时是看成员 cookie，不看时是立即过期的同名 cookie。无 body |
| `404` | `{"ok": false, "error": "no_such_member"}`——账号 id 不存在，或就是调用者自己 |
| `401` / `403` | 同上 |

### 看成员 cookie（规范性）

名字是会话 cookie 的名字加 `_view`；`HttpOnly`、`SameSite`、`Secure`、`Path` 与会话 cookie 完全一致；有效期 8 小时。`POST /api/auth/login` 成功时同时清掉它（响应多一条立即过期的同名 `Set-Cookie`）：上一次留下的还没过期时，重新登录的管理员不该不知不觉看着别人的数据。没设 `AUTH_TEAM_ADMINS` 时登录、登出的响应与 v1.5 逐字节相同（只有会话那一条 `Set-Cookie`）。值带签名（与会话同一把密钥），签名覆盖：管理员的租户、管理员的会话盐、成员的租户、到期时刻。所以管理员改密码、账号被删，这个 cookie 随之作废。`POST /api/auth/logout` 同时清掉它。

### verify 的行为（规范性）

只改 cookie 那一支；Bearer 与匿名两支一字不变。会话 cookie 解出租户 T 之后，**同时满足** T 是团队管理员、请求带着有效的看成员 cookie、它指向一个存在且不是 T 的账号 M，这个请求就按「以 M 的身份只读」处理：

| 请求的 `X-Original-URI` | 结果 |
|---|---|
| 方法不是 `GET` / `HEAD`（含网关没转 `X-Original-Method`） | `403`。上报面的几个 `POST` 也在内：管理员不往成员的泳道里加记录 |
| `GET` / `HEAD`，落在 `<前缀>api/core/` 或 `api/mcp/` 下 | `read` 范围放行表（「权限范围与匿名上报」节）允许的放行：`204`，带 `X-Nexus-Tenant: M` 与 `X-Nexus-Scope: read`；其余 `403` |
| `GET` / `HEAD`，落在 `<前缀>api/` 下的别处（如 `api/agent/`） | `403`：那些后端不认范围头，放进去就可能以成员的身份写 |
| `GET` / `HEAD`，地址里有网关会改写的写法（`//`、`.` / `..` 段、反斜杠；先解一遍 `%XX` 再看） | `403`：门看到的是原样地址，网关是拿改写之后的路径去配路由，`//api/agent/x` 在网关眼里就是 `/api/agent/x`。这类写法一律不放，上一行的前缀判断才作数 |
| `GET` / `HEAD`，别的（页面、静态文件） | `204`，带 `X-Nexus-Tenant: M` 与 `X-Nexus-Scope: read` |

`<前缀>api/auth/` 不经过 verify，所以看着别人的时候团队接口照常可用，管理员随时能切回自己。

`GET /api/auth/me` 在看着成员时多回 `"viewing": {"id", "name"}`；`user` 仍是管理员本人。

### 失败方向

任何一处存疑——签名不对、过期、成员已删、调用者已不是管理员、cookie 格式不对——都当没有这个 cookie，行为与没开这个功能时完全一样（管理员看到的是自己的数据）。

### 三条不变量照旧成立

1. **不返 body**：verify 多回的只是已有的两个头。
2. **无 IO**：成员与管理员都从内存里的账号视图查，签名一次 HMAC；没有新增文件访问。
3. **任何异常 `401`**：新增逻辑在 `verify_access` 同一层宽 `except` 之内；放行表判定出的 `403` 是结果，不是异常。

代码：`TEAM_ADMINS`、`is_team_admin`、`issue_view_cookie_value`、`viewed_member`、`_team_members`、`_team_view`、`_verify`（cookie 一支）。

## 团队：管理员改成员的设置（v1.7，可选）

仓主 2026-12-22 定：管理员要能替成员改设置。只在上一节「verify 的行为」那张表之前多看一步，别的一字不变。

### 放行的三处（规范性）

管理员带着有效的看成员 cookie（上一节的全部条件）时，下面三处写入按「以 M 的身份、人的会话」放行：`204`，带 `X-Nexus-Tenant: M`，**不带** `X-Nexus-Scope`——与人自己登录后的请求一样，后端的「只许人」守卫照常作数。

| 方法（`X-Original-Method`） | 路径（`X-Original-URI` 里 `?` 之前的部分） | 是什么 |
|---|---|---|
| `PUT` | `<前缀>api/core/activity/settings` | 账号级设置（整份文档） |
| `PUT`、`DELETE` | `<前缀>api/core/detector/settings` | 一台设备的检测设置（`?deviceId=`） |
| `PUT` | `<前缀>api/core/detector/rules/ai-direct` | 「允许 AI 直接改分类规则」开关 |

- 路径按**原样字节全匹配**：不解 `%XX`；结尾多一个 `/`、多一段、大小写不同都不算。方法只认网关转来的 `X-Original-Method`，缺了不算。
- 表外的写入照上一节：`403`。读取不变：`GET` / `HEAD` 仍带 `X-Nexus-Scope: read`。
- `activity/settings` 是整份文档，放行的是这份文档里的全部字段。
- 令牌不在内：`<前缀>api/auth/tokens` 不经过 verify，按管理员自己的会话应答；管理员看不到、也发不了成员的令牌。

### 失败方向

v1.6 的实现不认这三处，只是少一个能力（`403`）。没设 `AUTH_TEAM_ADMINS` 时这一节不存在。三条不变量照旧成立。

代码：`MEMBER_SETTINGS_WRITES`、`_member_settings_write`、`_verify`（cookie 一支）。

## 团队：管理员管账号；自己改密码（v1.8，可选）

仓主 2026-12-22 定：「管理员有超管密码，网页面板把基础功能都做上。」账号原来只能在认证容器里用命令行建；现在团队管理员（`AUTH_TEAM_ADMINS`）在 `<前缀>team/` 页就能建账号、停用 / 启用、重设成员密码，每个人能自己改密码。

### 五个端点（规范性）

共同点：只认会话 cookie（Bearer 不认）；须 `Content-Type: application/json`；体上限与 `400` / `413` / `415` 同 `POST /api/auth/tokens`；**不看看成员 cookie**——调用者永远是登录的那个账号本人；`401` 为 `{"ok": false, "error": "not_logged_in"}`。前四个（`team/accounts` 下）要求调用者是团队管理员，否则 `403 {"ok": false, "error": "not_team_admin"}`（同 `GET /api/auth/team`；没开团队功能、没配账号文件时没有管理员，也是它）。

| 端点 | 请求体 | 成功 | 失败 |
|---|---|---|---|
| `POST <前缀>api/auth/team/accounts` 建账号 | `{"name", "password"}` | `201 {"ok": true, "user": {"id", "name"}}` | `422 bad_name`（名字转小写后须符合 `NAME_RE`，同命令行 `adduser`）；`409 name_taken`；`422 weak_password`（不是字符串或短于 8 位）；`409 too_many_accounts`（账号文件至多 200 个账号）；`503 accounts_unavailable`（账号文件读不出） |
| `POST <前缀>api/auth/team/accounts/disable` 停用 | `{"user": "<账号 id>"}` | `204` | `404 no_such_member`；`409 cannot_disable_self` |
| `POST <前缀>api/auth/team/accounts/enable` 启用 | `{"user": "<账号 id>"}` | `204` | `404 no_such_member` |
| `POST <前缀>api/auth/team/accounts/password` 管理员重设成员密码 | `{"user": "<账号 id>", "password"}` | `204` | `404 no_such_member`；`409 use_own_password_change`（自己）；`422 weak_password` |
| `POST <前缀>api/auth/password` 自己改密码 | `{"old", "new"}` | `204`，响应清掉会话 cookie（开了团队功能时同时清看成员 cookie） | `403 wrong_password`（`old` 不对，计入登录同一个按来源的失败限次）；`429`（超限，**先查限次再验密码**，带 `Retry-After`，无 body）；`422 weak_password`；`403 no_account`（共享口令身份没有账号） |

- 失败体都是 `{"ok": false, "error": "<码>"}`。停用与启用幂等：已经是那个状态也回 `204`。启用自己照常 `204`。
- 建账号的租户 id 与命令行一样随机生成（`u_` + 16 位十六进制）；管理员设初始密码，所以每个人应当自己改一次密码（`POST api/auth/password`）。
- 管理员重设与自己改密码都换掉该账号的会话盐，**与命令行 `passwd` 完全一样**：它的会话 cookie、设备令牌、（管理员的）看成员 cookie 随之作废，两秒内生效。
- `POST api/auth/password` 不要求团队功能：没设 `AUTH_TEAM_ADMINS` 时它照常工作，另外四个都是 `403`。
- 一次请求里的「读—改—写」整段持账号文件的排他锁（命令行用的同一把），写完立刻刷新本进程的账号内存视图；两个同时到的建账号请求不会丢更新。
- 日志与响应里任何地方都不出现密码。

### 停用（规范性）

账号文件里账号的 `disabled: true` 就是停用。停用的账号：

- 登录与密码错**不可区分**（同一个 `401`，同样计入失败限次，同样算一遍哈希）；
- 它的会话 cookie 不再通过 verify（`401`），它的设备令牌不再通过 verify（`401`），它（作为管理员）发出的看成员 cookie 随之失效；
- 数据原样保留；管理员仍能在「团队」页切过去看它；
- 启用后，没有到期的会话与令牌自行恢复（停用不换盐、不动纪元）。

`GET /api/auth/team` 的每个成员多一个 `"disabled": true | false`。

### 失败方向与不变量

verify 仍不做文件 IO：停用标记在后台线程读账号文件时进内存视图，与删账号、改密码同样最多晚 `RELOAD_EVERY` 秒生效（本进程里改的立刻刷新）；仍无 body、任何异常 `401`。没设 `AUTH_TEAM_ADMINS` 时除 `POST api/auth/password` 外，所有已有端点的响应与 v1.7 逐字节相同。

命令行：`users` 给停用的账号多打第三列 `disabled`；新增 `disable <名字>`、`enable <名字>`，写同一个标记。

代码：`ACCOUNTS.disabled`、`_team_account_create`、`_team_account_toggle`、`_team_account_password`、`_own_password`、`_account_write`、`check_login`、`token_tenant`、`device_identity`。

## 首次登录必须改密码（v1.9，可选）

仓主 2026-12-23 定：「帐号密码就是令牌。管理员弄密码让员工第一次登录强制更改一次。」员工的安装器用账号 + 密码登录，自己换出设备令牌；密码是管理员定的，所以本人必须先换掉它。以下名字是**暂定**，仓主确认前可能改：账号标记与 `me` 字段 `mustChangePassword`、错误码 `password_change_required` / `same_password`、命令行选项 `--must-change`。

### 标记（规范性）

账号文件里账号的 `mustChangePassword: true` 就是「须改密码」。

- 置上：`POST api/auth/team/accounts`（建账号）、`POST api/auth/team/accounts/password`（管理员重设）、命令行 `adduser <名字> --must-change`、`passwd <名字> --must-change`。
- 去掉：`POST api/auth/password` 成功；命令行 `passwd <名字>`（不带选项）。
- 命令行 `users`：现有的列位置不变；带标记的账号多一列 `mustChangePassword`（没停用时第三列留空）。

### 有标记的账号（规范性）

- `POST api/auth/login`：照旧 `204` + 会话 cookie（客户端要靠它改密码）。
- `GET api/auth/me`：照旧，多一个 `"mustChangePassword": true`；没有标记时**没有这个键**，回答与 v1.8 逐字节相同。
- `POST api/auth/password`：照 v1.8 工作；另加一条**对所有账号**都适用的规则：`new` 与 `old` 相同 → `422 {"ok": false, "error": "same_password"}`（在验过 `old` 之后、`weak_password` 之前）。
- `POST api/auth/logout`：照旧。
- `GET api/auth/verify`：它的会话 cookie → `401`（页面去登录页，接口被拒，与没登录一样）；它的设备令牌 → `401`（管理员重设后它们本来就因会话盐换了而作废；这一条覆盖命令行 `passwd --must-change` 与其它路径）。
- `api/auth/` 下其余只认会话 cookie 的端点——`tokens`、`tokens/revoke`、`GET tokens`、`team`、`team/view`、全部 `team/accounts…`——一律 `403 {"ok": false, "error": "password_change_required"}`，在认出调用者之后、该端点任何别的检查之前（含 `not_team_admin`）。
- 它（作为管理员）发出的看成员 cookie 失效，与停用的管理员一样。

### 失败方向与不变量

verify 仍不做文件 IO：标记与 `disabled` 一样在后台线程读账号文件时进内存视图，别的进程改的最多晚 `RELOAD_EVERY` 秒生效，本进程里改的立刻刷新；仍无 body、任何异常 `401`。没有标记的账号，所有响应与 v1.8 逐字节相同。日志与响应里任何地方都不出现密码。

代码：`MUST_CHANGE_KEY`、`ERR_PASSWORD_CHANGE_REQUIRED`、`ERR_SAME_PASSWORD`、`CLI_MUST_CHANGE`、`ACCOUNTS.must_change`、`_password_change_required`、`_own_password`。登录页（`stub/web/login.js`）：登录成功后与页面加载时问 `me`，有标记就显示改密码表单。
## 管理端口与员工端口（v1.10，可选）

网关有两个入口（`contracts/gateway.v1` 第十三节）。它在转给认证服务的每个请求上带 `X-Nexus-Port: admin` 或 `X-Nexus-Port: employee`。**没有这个头、或值不是这两个：这一节的一切都不存在，行为与 v1.9 完全一样**（老网关、单端口部署）。下面说的都是带了这个头的情况。

### 账号分两类（规范性）

名字在 `AUTH_TEAM_ADMINS` 里的账号是**管理员账号**，只用来管理；其余是**员工账号**。共享口令身份算员工一边。没设 `AUTH_TEAM_ADMINS` = 没有管理员账号：员工端口照常，管理端口谁也登不进。

### 两边的 cookie（规范性）

| | 员工端口 | 管理端口 |
|---|---|---|
| 会话 cookie | `cockpit_session`（原名） | `cockpit_admin_session` |
| 看成员 cookie | 没有 | `cockpit_admin_session_view` |

浏览器的 cookie 不分端口，两边同名会互相顶掉；名字分开后同一个浏览器能同时登着两边。每一边只读自己那个名字，登录、登出只设、只清自己那个名字。属性（`HttpOnly`、`SameSite`、`Secure`、`Path`、有效期）与签名方式不变。

### 登录（规范性）

密码先照常验；验不过照旧 `401`（哪一类账号都一样，不泄露类别）。验过之后：

| 在哪个端口 | 账号 | 结果 |
|---|---|---|
| `employee` | 员工账号、共享口令 | 照常 `204` |
| `employee` | 管理员账号 | `403 {"ok": false, "error": "admin_account", "port": <管理端口号或 null>}`，不发 cookie |
| `admin` | 管理员账号 | `204`，cookie 是管理端口那个名字 |
| `admin` | 员工账号、共享口令 | `403 {"ok": false, "error": "employee_account", "port": <员工端口号或 null>}`，不发 cookie |

`port` 取自 `AUTH_ADMIN_BIND` / `AUTH_EMPLOYEE_BIND`（形如 `127.0.0.1:8831`，取最后一个冒号后面的数，只写端口的 `8831` 也认；没设或取不出就是 `null`）。这两个 `403` 不计入失败限次。登录页据此写「<名字> 是管理员账号，请到管理端口登录」/「<名字> 是员工账号，请到员工端口登录」，有端口号时带上地址。

### verify（规范性）

`employee`：

- 会话是管理员账号的 → `401`（当作没登录）；管理员账号名下的设备令牌 → `401`。
- 不认看成员 cookie：员工端口上没有「看成员」。
- 其余与 v1.9 完全一样。

`admin`：

- 只认管理端口的会话 cookie，且必须是管理员账号，否则 `401`。`Bearer` 一律 `401`，匿名上报一律 `401`：AI 上报与设备令牌不走管理端口。带 `Authorization` 的请求在管理端口一律 `401`，哪怕同时带着管理端口的 cookie。
- 带着有效的看成员 cookie：按 v1.6 / v1.7 以成员的身份处理（只读，加三处设置写入）。
- 没有看成员 cookie：`<前缀>admin/` 下的页面 `204`（带管理员自己的 `X-Nexus-Tenant`）；`<前缀>api/` 下一律 `403`；别的页面 `403`——管理员账号自己没有蜂巢可看。地址里有网关会改写的写法照 v1.6 的规矩 `403`。

### `api/auth/` 下各端点在两边（规范性）

| 端点 | `employee` | `admin` |
|---|---|---|
| `login`、`logout`、`me`、`password` | 有 | 有 |
| `tokens`、`tokens/revoke` | 有 | `404` |
| `team`、`team/view`、`team/accounts`、`team/accounts/disable`、`team/accounts/enable`、`team/accounts/password` | `404` | 有 |

`404` 的体是 `{"ok": false, "error": "not_found"}`，在鉴权之前就回，不看 cookie。`me` 在两边都多回 `"port": "admin"` 或 `"employee"`。

`GET /api/auth/health` 在管理端口上 `sharedPassword` 与 `anonymousReport` 都是 `false`（登录页不在那里提供共享口令），别的键照旧；员工端口与没有端口头时与 v1.9 逐字节相同。

### 升级（规范性）

账号文件、令牌文件、密钥都不变，员工已登录的会话与已发的设备令牌照常有效。管理员账号原来在员工端口上的会话不再有效，要到管理端口重新登录一次；它名下的数据原样留着。

### 三条不变量照旧成立

verify 仍不做文件 IO（账号类别从内存里的账号视图与启动时读的 `AUTH_TEAM_ADMINS` 得出）、不返 body、任何异常 `401`。

代码：`PORT_HEADER`、`port_of`、`ADMIN_COOKIE_NAME`、`_verify`、登录与各端点的入口处。

## 管理端口：只能由管理员做的写入（v1.11，可选）

v1.7 放行的三处是「替成员改设置」，成员自己也能改。这一节的三处是**成员自己不许做、只有管理员能做**的事，所以只在管理端口上放行。

管理端口上（`X-Nexus-Port: admin`），管理员带着有效的看成员 cookie 时，下面三处按「以 M 的身份、人的会话」放行：`204`，带 `X-Nexus-Tenant: M`，不带 `X-Nexus-Scope`。

| 方法（`X-Original-Method`） | 路径（`X-Original-URI` 里 `?` 之前的部分） | 是什么 |
|---|---|---|
| `PUT` | `<前缀>api/core/agents/private-folders/allowed` | 这个成员能不能有私人文件夹（nexus-core v2.66） |
| `POST` | `<前缀>api/core/agents/private-folders/decision` | 批准 / 拒绝他申请的一个私人文件夹（同上） |
| `POST` | `<前缀>api/core/restore` | 导入数据（快照恢复）到这个成员名下 |

- 匹配规矩同 v1.7：路径按原样字节全匹配，方法只认网关转来的。
- **不在管理端口上不放行**：员工端口上没有「看成员」；没有端口头（单端口的组装）时这三处照 v1.6 回 `403`。
- 后端自己还凭网关的 `X-Nexus-Port` 再判一次「这是不是从管理端口来的」（`contracts/gateway.v1` 第十三节）；两道关各管各的，少了哪一道都不放。
- 表外的写入照旧 `403`。三条不变量照旧成立。

**v1.12（追加）**：同一张表再多两处，规矩全同上——nexus-core v2.68 的「员工删掉的留给管理员」：

| 方法（`X-Original-Method`） | 路径（`X-Original-URI` 里 `?` 之前的部分） | 是什么 |
|---|---|---|
| `POST` | `<前缀>api/core/planner/deleted/restore` | 把员工删掉的分区、项目、任务恢复回他名下 |
| `POST` | `<前缀>api/core/planner/deleted/purge` | 真正清除员工删掉的那一个 |

`GET api/core/planner/deleted`（看清单）是读，管理员看着成员时本来就按 v1.6 的只读放行，不在表里。

**v1.13（追加）**：管理端口上，**登录的团队管理员**（管理员账号、没有待改密码标记）不管有没有在看成员，下面两处都放行：`204`，带**管理员自己的** `X-Nexus-Tenant`，不带 `X-Nexus-Scope`。它们是 nexus-core v2.72 的跨员工接口，后端不看租户头，只凭 `X-Nexus-Port: admin`。

| 方法（`X-Original-Method`） | 路径（`X-Original-URI`） | 是什么 |
|---|---|---|
| `GET` | `<前缀>api/core/team/private-folders` | 所有员工待批准的私人文件夹 |
| `POST` | `<前缀>api/core/team/private-folders/decision` | 批准 / 拒绝其中一项（体里写员工 id） |

- 整串精确匹配：路径按原样字节全匹配，**带查询串的不走这条放行**（与上面三处不同），方法只认网关转来的。管理员正看着成员时，对不上的写法落回 v1.6 的只读放行（`GET` 仍会通过，带成员的租户与 `read` 范围）——调用者仍是管理端口上登录的团队管理员，后端对这条路径只认管理端口。
- 这是在管理端口、管理员会话成立之后、「看成员」分支之前判的；没看成员时管理端口其余照旧只放 `<前缀>admin/` 下的页面，看着成员时其余照 v1.6 / v1.7 / v1.11 / v1.12。
- 员工端口、没有会话、非管理员的 cookie、待改密码的管理员：与以前一样，到不了这两处。

代码：`ADMIN_PORT_MEMBER_WRITES`、`ADMIN_PORT_TEAM_CALLS`、`_listed_write`、`_member_view_answer`、`_verify_admin_port`。

## 消费方怎么接

用 `contracts/gateway.v1`：`include /etc/nginx/honeycomb/gate.inc;` 一行即受门保护并
拿到租户。自己手写 nginx 时要点：

- 承载 `verify` 的 location 标 `internal`；`proxy_pass_request_body off` 并清空转发的
  `Content-Length`；**不把客户端的 `X-Nexus-Tenant` 转给认证服务**。
- `auth_request_set $tenant $upstream_http_x_nexus_tenant;` 取租户，
  `proxy_set_header X-Nexus-Tenant $tenant;` 转给后端——这一句同时覆盖掉客户端自带的同名头。
- `error_page 401 = @登录页跳转;`。
- `/api/auth/` 本身不设门（设门就锁死了唯一入口）。
- （v1.2，要用设备令牌时）verify 子请求须带上 `X-Original-URI $request_uri` 与客户端的
  `Authorization` 头。后者不用写：`auth_request` 子请求默认把原请求的全部头转过去
  （`proxy_pass_request_headers` 缺省 on）；前者 gateway.v1 的两份组装都已设。缺
  `X-Original-URI` 时令牌一律 `401`——失败方向是拒绝，不是放行。
- （v1.4，要用范围 / 匿名上报时）verify 子请求再带 `X-Original-Method $request_method`（子请求自己的方法永远是
  `GET`）；并且**每一条**转给后端的受保护 location 都要
  `auth_request_set $scope $upstream_http_x_nexus_scope;` `proxy_set_header X-Nexus-Scope $scope;`，
  `X-Nexus-Anonymous` 同理——取不到就是空，空值不转发，**同时把客户端自带的同名头盖掉**。只做了前一半
  （转了方法、没覆盖这两个头）的网关会让匿名请求在后端看起来像人的会话：两半必须一起做。
  gateway.v1 的 `gate.inc` 与两份组装都已做好。缺 `X-Original-Method` 时 `report` / `read` / 匿名一律过不了。
- 不设门、但会转给上游的 location（认证服务自己的 `/api/auth/`、验证子请求、不设门的路由）要把三个 `X-Nexus-*`
  头都置空（`proxy_set_header X-Nexus-Scope "";` 等）：空值不转发，客户端自带的那份也一并丢掉。两份组装都是这样，
  `tools/test_install.py` 逐条 location 核对。

### 部署要求：后端不得绕过网关（规范性）

后端（nexus-core、MCP）把**没有** `X-Nexus-Scope` 当成「人的会话 / 对内直连」= 全部权限——这是缺省，不是漏洞，
但它成立的前提是：**到后端的每一条路都经过网关**，且网关**两半都做了**（转 `X-Original-Method`、覆盖转发范围 /
匿名头）。因此：

- 后端的端口不映射到宿主、不对外（compose 里它们只在内部网络上）；谁能直连后端，谁就能自己写这几个头。
- 失败方向（网关这一侧）：老网关不转 `X-Original-Method` → 认证服务对 `report` / `read` / 匿名一律拒绝，放行的
  只剩 `write`（本来就是全部权限），所以「老网关 + 新后端」不会把低权限请求放成无头请求；`error_page` 与内部重定向
  只落到 `@to_login` / 降级 JSON 这样不转给后端的命名位置。
- 唯一没有这层保护的是**转了方法、却没覆盖范围头**的半成品网关：低权限请求会在后端显得像人的会话。上一条的「两半必须
  一起做」就是为它写的。

## 换实现要满足什么

- [ ] 实现上面的端点、方法与每个状态码的含义（含 verify / login / logout「不返回 body」）
- [ ] 满足「三条不变量」，尤其 verify 的**无 IO** 与**异常一律 401**——最容易在「顺手
      给 verify 查一下账号是否被禁用」时被破坏
- [ ] 多用户：verify 带 `X-Nexus-Tenant`（合格式），`/me` 的 `user.id` 与之相等；给不出
      租户时 403/401，不回不带租户的 204
- [ ] 会话 cookie：`HttpOnly`、`SameSite=Lax`、`Secure`（可经配置关闭，仅用于本机 HTTP
      调试，**默认必须开启**）、`Path=<站点前缀>`（缺省 `/`，整站挂子路径时见
      `contracts/gateway.v1` 第七节）。cookie 名不强制叫 `cockpit_session`
- [ ] 口令、签名的比较用抗时序攻击的方式
- [ ] 缺关键配置时**拒绝启动**，不接受弱默认值
- [ ] 登录按来源限次
- [ ] （可选，v1.2）设备令牌：只在 `X-Original-URI` 落在 `<前缀>api/core/` 下时认、识破
      编码过的 `..`；与会话 cookie 互不通用；可吊销；发令牌只认 cookie；日志不记令牌。
      （可选，v1.3）令牌也认 `<前缀>api/mcp/`；不支持的实现在那里对 `Bearer` 回 `401`，
      MCP 仍可凭会话 cookie 用。**只加这一个前缀**，`api/agent/` 等其余路径照旧 `401`
      不支持设备令牌的实现对 `Bearer` 回 `401`，`/api/auth/tokens` 回 `404`
- [ ] （可选，v1.4）范围与匿名上报：范围在令牌的签名里（verify 仍无 IO）；`report` / `read` / 匿名**缺省拒绝**、
      上报面按原样字节全匹配、方法只认 `X-Original-Method`；出示了坏凭据 `401`，**绝不降级成匿名**；匿名只在
      给得出唯一租户时放行，且必须带 `X-Nexus-Anonymous`；`204` 带 `X-Nexus-Scope`；单个吊销不靠请求里读文件。
      不实现的门：令牌一律当 `write`、匿名一律 `401`，后端行为与 v1.3 相同

**不要求**：cookie 值的编码方式（无状态签名或服务端会话表都行）、账号怎么存怎么管。

## 安全约定

**1. 缺关键配置必须拒绝启动，不许有弱默认值。** 占位实现：没设共享口令、账号文件里也
没账号时 `main` 直接 `sys.exit`（「一道没有口令的门等于没有门」）。默认值的问题不是
「这次会被滥用」，是**必然**会被滥用——跑起来了本身会给人「配好了」的错觉。拒绝启动的
失败是响亮的，弱默认值的失败是沉默的。

**2. 口令与签名的比较用定时安全比较，不用 `==`。** `hmac.compare_digest`：共享口令、
账号口令哈希、会话签名三处。`==` 遇到第一个不同字符就返回，耗时泄漏猜对了多长的前缀。

**3. 口令只存哈希。** 占位实现：scrypt（n=2^14, r=8, p=1），每个账号独立随机盐；账号
文件原子写、权限 `0600`。

**4. 日志不记 cookie、不记 body，并截断到 200 字符。** `log_message` 只记方法与状态码。
`BaseHTTPRequestHandler` 会把攻击者可控的原始字节（畸形请求行、超长 URL）塞进日志格式
串，不截断 = 任何人都能往日志里写任意内容、任意长度。

**5. 拒收请求体时必须断开连接。** `_reject_body` 回 `400`/`413` 前先
`close_connection = True`。实测（2026-09-16）：早退而不读完 body，剩下的字节会被当成
**下一个请求行**解析，9KB 的 `aaaa...` 变成一条 400 日志把整个载荷打进日志里——既是协议
错位，也是攻击者可控的日志写入。断连是唯一干净的出路。

**6. 登录限次按网关看到的对端地址算。** 网关转来的 `X-Forwarded-For` 是
`$proxy_add_x_forwarded_for`：客户端自带的值在前，网关亲眼看到的对端在**最后**。只信
最后一个——前面的谁都能伪造，信了就能换个假 IP 无限试。已知天花板：网关前面再套一层
反代时，最后一个是那层反代的地址，所有人共用一个额度；这种部署请在外层反代限次，或
换真账号服务。

**7. 设备令牌（v1.2）只开接口、不进日志。** 令牌是长期凭证（缺省一年），所以：只认
打 `<前缀>api/core/`（v1.3 起加只读的 `<前缀>api/mcp/`）的请求（偷到令牌也打不开页面、换不出新令牌）；只出现在发令牌的
响应体与命令行的标准输出里，不进任何日志与提示；签名域与会话 cookie 分开
（`"device|"` 前缀 + 不同载荷形状），两者互不通用。

**8. 范围与匿名（v1.4）：缺省拒绝，出示了就不降级。** 权限小的调用方（`report`、`read`、匿名）只认放行表里
写明的「方法 + 路径」；路径按原样字节比，不给编码与规范化留缝。带了坏令牌是 `401`，不是「那就当匿名」——
否则吊销一个令牌等于把它降成匿名权限，而不是收回。范围头与匿名头由网关覆盖，客户端写不进去。匿名上报缺省开，
是仓主的决定，代价写在「匿名只能上报」里：**能连到端口的人都能往泳道里加记录**。

## 占位实现

`stub/auth_stub.py` 是本契约的参考实现：纯标准库、零依赖（「它一旦需要 pip install，
就失去了当占位件的资格」）。`tools/install.py` 在没有模块提供 `auth.gate.v1` 时按这个
固定路径找它，所以不能改名或挪位置。怎么跑写在 `stub/stub.yaml`。

**两种登录，可以同时开**：

| | 共享口令 | 账号+密码（v1.1） |
|---|---|---|
| 开法 | `AUTH_PASSWORD` | `AUTH_USERS_FILE` + 命令行加账号 |
| 数据 | 所有人一份（verify 不带租户 = `u_local`） | 每个账号一份（verify 带该账号的租户） |
| 适合 | 单人自用 | 家里 / 小团队局域网 |

多用户部署请**只开账号**，并打开 nexus-core 的 `NEXUS_TENANT_STRICT=1`。两种同时开着
时，知道共享口令的人都进 `u_local`（启动横幅会警告）。

**账号命令**（compose 里在 `deploy/` 下跑；服务没起也能跑）：

```bash
docker compose run --rm auth python /app/auth_stub.py adduser alice   # 加账号，读两遍密码
docker compose run --rm auth python /app/auth_stub.py passwd alice    # 改密码
docker compose run --rm auth python /app/auth_stub.py deluser alice   # 删账号（数据不动）
docker compose run --rm auth python /app/auth_stub.py users           # 列出：名字 + 租户
```

- 名字：小写字母、数字、`_ . -`，1–32 位；登录时不分大小写。密码至少 8 位。
- 租户 id 缺省随机（`u_` + 16 位十六进制）。**从共享口令切到账号、想保留原来的数据**：
  `adduser <名字> --id u_local`，这个账号就接手原来那一份。
- 非终端（脚本）从标准输入读一行密码。
- 账号命令的读—改—写持文件锁（`<账号文件>.lock`），同时跑几条也不丢更新；密码在拿锁之前读。
- 账号文件改了 `RELOAD_EVERY`（2 秒）内生效。**改密码、删账号会作废该账号所有已登录的
  会话**（每个账号有一个会话盐，签名里带着它，改密码 / 删账号时换掉）。
- 共享口令的会话只能靠换 `AUTH_SECRET`（或不设它、重启）整体作废；去掉 `AUTH_PASSWORD`
  后它签过的会话也立即失效。

**设备令牌**（v1.2）：

```bash
docker compose exec auth python /app/auth_stub.py token alice    # 给 alice 发一个，打到标准输出
docker compose exec auth python /app/auth_stub.py token          # 共享口令身份的（须开着共享口令）
docker compose exec auth python /app/auth_stub.py revoke alice   # 作废 alice 的全部令牌
docker compose exec auth python /app/auth_stub.py revoke         # 作废共享口令身份的全部令牌
# v1.4：范围、备注、列出、单个吊销
docker compose exec auth python /app/auth_stub.py token alice --scope report --name 沙箱里的编码代理
docker compose exec auth python /app/auth_stub.py tokens alice   # id、范围、是否有效、到期、备注（没有令牌本身）
docker compose exec auth python /app/auth_stub.py revoke-token 0000000000000000   # 只作废这一个
```

- （v1.4）`--scope report|read|write`，缺省 `write`；新发的都是 `hct2`。令牌打到标准输出，id 与范围打到标准错误。

- 用法：`Authorization: Bearer <令牌>` 调 `<站点前缀>api/core/...`（v1.3 起也可调 `<站点前缀>api/mcp/`）。只开接口，不开页面。
- 格式（`hct1`，v1.4 起只验不发；新格式 `hct2` 见「权限范围与匿名上报」节）：
  `hct1.<签发时间戳>.<纪元>.<租户>.<HMAC-SHA256(AUTH_SECRET, "device|" + 前四段 + "|" + 会话盐 + "|" + 代)>`，
  无状态，服务端不存令牌表。共享口令身份的租户段为空，「会话盐」取共享口令的派生值
  （`_shared_sess`）。
- **吊销**：令牌文件 `{"gen": "<随机>", "epochs": {"<租户，共享口令为 ''>": n}}`（v1.4 多一个键 `tokens`：
  `hct2` 令牌的记录，没有令牌本身；老文件没有这个键 = 空表）（原子写、
  `0600`、持 `<令牌文件>.lock`）。每个租户一个整数纪元，令牌记着签发时的纪元，对不上就
  作废，`revoke` 把纪元 +1；`gen` 是这份文件的「代」，签进每个令牌。文件在发第一个令牌
  （或第一次吊销）时建出来。verify 读的是内存视图，后台线程 `RELOAD_EVERY`（2 秒）内
  重读——命令行发的令牌、命令行的吊销都是 2 秒内生效。
- **失败方向是拒绝**。**威胁模型**：账号文件与令牌文件住在认证容器私有的数据目录里，能写它们的人本来就能发令牌、
  能把吊销撤掉，**恶意写入者不在范围内**。范围内的是意外漂移：写了一半、损坏、被删、**运维把一份旧备份拷回来**、
  两个进程（网关 / 命令行）同时写，以及网页吊销与周期刷新在进程内的竞争。
  - 每个写入者（网页发 / 吊销、命令行）持 `<令牌文件>.lock`，重读文件，改，把文件里的整数 `rev` +1（没有 `rev` 的老文件
    = 0，第一次写时升级），写 tmp、`fsync`、原子改名、目录也 `fsync`。
  - `rev` 只用来分「正常前进」和「分叉」，**不**拿它当信任依据（旧备份上接着写几次，`rev` 就能追平甚至反超内存）。
    网关内存里是最新的好视图，外加两样只增不减的东西：**作废过的令牌 id**（本进程见过它有效、后来从视图里消失的——
    网页吊销、读到的命令行吊销、到期清掉、分叉合并时去掉的；记到它本来的到期时间）和**离开过的 `gen`**。
  - 文件内容没变（按字节比，不看 mtime / inode）就什么都不做；变了：读不出 / 解析不了 / 文件没了 → 设备令牌**全部 `401`**，
    直到读到好的或本进程下一次写。读到好的、同一代：
    - `file.rev > 内存 rev` → 正常前进，采用文件里的令牌表，**作废过的 id 不认**；
    - 否则内容与内存一致 → 没事；
    - 否则 = **分叉**（旧备份被拷回来，或有人在旧文件上接着写）：两边谁对无从判断，取保守的**交集**——只有两边都有的 id
      继续有效。于是：在旧文件上做的命令行吊销**生效**；网页上吊销过的**不会**被旧备份带回来；备份之后才发的令牌**失效**
      （要重发）。stderr 一行日志。
    - `file.rev < 内存 rev`、分叉、或文件里带着作废过的 id 时，后台线程在同一轮（`RELOAD_EVERY` 内）把内存视图**重新落盘**
      （`rev` 取较大者 +1）。之后命令行的写都落在不比内存旧的文件上。
  - 换了一代（`gen` 不同）：没见过的 `gen` = 文件被删后由别的进程重建 → 采用，旧一代的令牌全部作废；本进程**离开过**的
    `gen`（跨代的旧备份）→ 不认，设备令牌全部 `401`，直到本进程下一次写（按内存重新落盘）或重启。
  - 网页吊销在刷新用的同一把锁里写文件并把写下的这份直接换进内存，所以读到旧文件的并发刷新盖不掉它。每个身份的纪元只增不减
    （与内存里的取较大的）。`hct2` 必须在白名单里（记录没了 = 拒绝）；身份纪元 +1 之后 `hct1` 重启后仍是死的。
  - 后台线程任何一步出错（包括日志写不出）都不会让它退出：视图不会因此停在旧的。
  - 命令行的发 / 吊销最多 `RELOAD_EVERY`（2 秒）后在网关里生效，这是写明的延迟，不是绕过。**例外**（都往拒绝的方向偏）：
    旧备份被拷回来之后、网关把内存重新落盘之前（至多一轮）在旧文件上用命令行**发**的令牌不被承认，要重发。
  - **网关进程重启会丢掉内存**（`rev`、作废过的 id、离开过的 `gen`）：之后文件就是事实。启动时被放进来的旧文件由运维负责
    （部署须知）；恢复备份的正确做法是停网关、放文件、启动，然后把备份之后吊销过的令牌再吊销一遍。
  - 运维可见的行为：
    - 运行中把令牌文件删掉 → 设备令牌先是**全部 `401`**（至多 `RELOAD_EVERY` 后开始），这段时间一直持续到**网关下一次写**
      （网页发 / 吊销）为止——那次写按内存重新落盘，原来有效的令牌恢复有效。空闲的网关上这段时间没有上限。
      所以删文件既不是可靠的「全部作废」也不是无害的：要作废请 `revoke`；要换一代，停网关、删文件、再启动。
    - 文件被删后由**命令行**重建（任何一条会写文件的命令）= 换一代：旧令牌全部作废。
    - 启动时读不出来 = 令牌一律 `401` 直到修好。
  - 账号文件没有 `rev`：把一份「没有账号」的旧备份拷回来、或删掉最后一个账号后删文件，匿名上报会重新打开（仍只有上报面、
    仍要设了共享口令）。这在上面的威胁模型之内但没有防护——恢复账号文件之后请确认 `AUTH_ANONYMOUS_REPORT` 是你要的值。
  - 账号文件相反：读成功过之后坏了 / 没了沿用上一份（那是更严的一边），而且「确定没有账号」只认文件不存在（ENOENT）：
    文件在但读不出（损坏 / 写了一半 / 空 / 是目录 / 权限）= 账号模式未知 = 匿名关。
- **跟着账号走**：签名里带账号的会话盐，改密码、删账号时该账号的令牌一并作废；换掉或
  去掉 `AUTH_PASSWORD` 后共享口令身份的令牌失效（会话 cookie 在这一点上维持 v1 行为不变）。
- **必须设 `AUTH_SECRET`**：不设时每个进程随机生成密钥，命令行签的令牌服务端不认、
  重启后全部失效——所以命令行拒绝发、`POST /api/auth/tokens` 回 `503`。发布版安装脚本
  写的 `.env` 已带它；`deploy/` 下手搭的，自己在 `.env` 里加。
- 换 `AUTH_SECRET` 会作废所有令牌与所有会话。

**环境变量**：

| 变量 | 必填 | 默认值 | 说明 |
|---|---|---|---|
| `AUTH_PASSWORD` | 与账号二选一 | 无 | 共享口令。没设它、账号文件里也没账号 = 拒绝启动 |
| `AUTH_USERS_FILE` | ❌ | 无（不开账号登录） | 账号文件路径。compose 里是 `/data/users.json`（named volume `honeycomb_auth_data`） |
| `AUTH_SECRET` | ❌（设备令牌必填） | 每次启动随机 | 签 cookie 与设备令牌用；随机 = 每次重启所有人重新登录，且不发设备令牌 |
| `AUTH_COOKIE_SECURE` | ❌ | `true` | 本机 HTTP 调试须显式设 `false` |
| `AUTH_BIND` | ❌ | `127.0.0.1:8010` | 监听地址 |
| `AUTH_SESSION_DAYS` | ❌ | `30` | 会话有效期天数 |
| `AUTH_BASE_PATH` | ❌ | `/` | 站点前缀，cookie 的 `Path` 跟着它（compose 里 = `HONEYCOMB_BASE_PATH`）；设备令牌只认 `<它>api/core/`（v1.3 起加 `<它>api/mcp/`）。格式不对拒绝启动 |
| `AUTH_TOKENS_FILE` | ❌ | 账号文件同目录的 `tokens.json`（compose 里 = `/data/tokens.json`，同一个数据卷；只开共享口令时也在） | 设备令牌的纪元文件（v1.2）。它与 `AUTH_USERS_FILE` 都没设 = 不发令牌 |
| `AUTH_TOKEN_DAYS` | ❌ | `365` | 设备令牌有效期天数（v1.2） |
| `AUTH_TEAM_ADMINS` | ❌ | 空（功能关） | （v1.6）逗号分隔的账号名，这些账号是团队管理员，能在 `<前缀>team/` 页只读地看别的账号的数据；（v1.7）并能替成员改三处设置；（v1.8）并能建账号、停用、重设密码。见「团队」三节 |
| `AUTH_ANONYMOUS_REPORT` | ❌ | `true` | （v1.4）单人模式下不带凭据的请求能不能上报代理运行。**开着 = 能连到端口的人都能往泳道里加记录（读不到任何东西）**；端口对外开放时设 `false`。有账号时它不起作用（匿名一律 `401`） |

**限次**：同一对端 15 分钟内错 10 次，之后 `429` 直到窗口滑过去。只数失败。

测试：`contracts/auth.gate.v1/tests/test_stub.py`（真起进程、真发 HTTP）；端到端见
`deploy/test/accounts.sh`、`deploy/test/tokens.sh`（CI「多账号」）。

## 变更记录

| 日期 | 变更 |
|---|---|
| 2026-09-17 | v1 首版。契约文本从 `stub/auth_stub.py` 的实际行为反推得出 |
| 2026-09-23 | 站点前缀（`contracts/gateway.v1` 第七节）：cookie `Path` 从固定 `/` 改为站点前缀（缺省仍是 `/`，未挂子路径的部署零变化）；占位实现加 `AUTH_BASE_PATH`；自带登录页从自己的地址推前缀，`next` 只接受前缀内地址 |
| 2026-09-23 | **v1.1（纯追加）**：verify 的 `204` 可带 `X-Nexus-Tenant`，可回 `403`（登录了但没有可用租户）；新增 `GET /api/auth/me`，冻结最小形状 `{ok, user:{id, name}}`，`user.id` 等于 verify 的租户；login 请求体可带 `username`；login 可回 `429`；health 可带 `accounts` / `sharedPassword`；换实现清单加多用户与限次两条；安全约定加「只存哈希」「限次按网关看到的对端算」。占位实现加账号+密码（scrypt、账号文件、命令行管理、改密码/删账号作废会话），共享口令模式行为不变。引用改为按函数名，不再按行号 |
| 2026-12-23 | **v1.13（纯追加，契约先行）**：管理端口上，登录的团队管理员不管有没有在看成员，都放行 `GET api/core/team/private-folders` 与 `POST api/core/team/private-folders/decision`（nexus-core v2.72：管理员一处看全所有员工待批准的私人文件夹；仓主 2026-12-23 同意）。整串精确匹配，带查询串不放行；答复带管理员自己的租户、不带范围头。见「管理端口：只能由管理员做的写入」节 |
| 2026-12-23 | **v1.12（纯追加，契约先行）**：管理端口上、管理员看着成员时再多放行两处——`POST api/core/planner/deleted/restore`、`POST api/core/planner/deleted/purge`（仓主 2026-12-23 设计第 4 节第 1 条：员工删掉的东西留给管理员，管理员能恢复、能真正清除）。规矩同 v1.11，不在管理端口上不放行。见「管理端口：只能由管理员做的写入」节 |
| 2026-12-23 | **v1.11（纯追加，契约先行）**：管理端口上、管理员看着成员时多放行三处只能由管理员做的写入——`PUT api/core/agents/private-folders/allowed`、`POST api/core/agents/private-folders/decision`（仓主 2026-12-22：私人文件夹「管理员批准，看完整路径」）、`POST api/core/restore`（导入数据只留在管理端口）。不在管理端口上不放行。见「管理端口：只能由管理员做的写入」节 |
| 2026-12-23 | **v1.10（纯追加，契约先行）**：管理端口与员工端口（仓主 2026-12-22 批准两端口设计与 `/admin/`、`8831`、`HONEYCOMB_ADMIN_BIND` 三个名字）。网关在每个请求上带 `X-Nexus-Port`；管理员账号（`AUTH_TEAM_ADMINS`）只在管理端口可用、员工账号只在员工端口可用；管理端口的会话 cookie 改名 `cockpit_admin_session`；登错端口回 `403 admin_account` / `employee_account`；`team*` 接口在员工端口 `404`、`tokens*` 在管理端口 `404`。不带端口头时与 v1.9 完全一样。见「管理端口与员工端口」节 |
| 2026-12-23 | **v1.9（纯追加，契约先行）**：首次登录必须改密码（仓主 2026-12-23）。账号多一个 `mustChangePassword` 标记：网页建账号、管理员重设、命令行 `--must-change` 置上，自己改密码成功去掉；有标记时 login 照旧、`me` 多回 `mustChangePassword: true`、会话 cookie 与设备令牌过不了 verify（`401`）、`tokens` / `team` 各端点 `403 password_change_required`；`POST api/auth/password` 对所有账号新增 `422 same_password`；登录页多一个改密码表单。没有标记的账号响应与 v1.8 逐字节相同。三条不变量不变。见「首次登录必须改密码」节 |
| 2026-12-22 | **v1.8（纯追加，契约先行）**：网页管账号（仓主 2026-12-22：「网页面板把基础功能都做上」）。新增 `POST api/auth/team/accounts`（建账号）、`.../disable`、`.../enable`、`.../password`（管理员重设成员密码），都只认会话 cookie、须 `application/json`，要求团队管理员；新增 `POST api/auth/password`（自己改密码，任何账号，错旧密码计入登录的失败限次）；账号多一个 `disabled` 标记，停用的账号不能登录、会话与设备令牌不再通过 verify，`GET api/auth/team` 的成员多 `disabled`；命令行 `users` 多一列、新增 `disable` / `enable`。没设 `AUTH_TEAM_ADMINS` 时只有 `api/auth/password` 是新的。三条不变量不变。见「团队：管理员管账号；自己改密码」节 |
| 2026-12-22 | **v1.7（纯追加，契约先行）**：管理员改成员的设置（仓主 2026-12-22）。带着有效的看成员 cookie 时，verify 多放行三处写入——`PUT activity/settings`、`PUT` / `DELETE detector/settings`、`PUT detector/rules/ai-direct`——回成员的租户、不带范围头；路径原样字节全匹配，表外的写入照旧 `403`。令牌接口不在内。v1.6 的实现不认它只是少一个能力，失败方向是拒绝。三条不变量不变。见「团队：管理员改成员的设置」节 |
| 2026-12-22 | **v1.6（纯追加，契约先行）**：团队。新增 `GET /api/auth/team`、`POST /api/auth/team/view`（只认会话 cookie）、看成员 cookie；`AUTH_TEAM_ADMINS` 里的账号带着有效的看成员 cookie 时，verify 回成员的租户与 `X-Nexus-Scope: read`，接口只放 `read` 范围放行表允许的，页面照常；`me` 在看着成员时多回 `viewing`。没设变量 = 与 v1.5 完全一样；任何存疑当没有这个 cookie。占位实现：`viewed_member`、`_team_view` |
| 2026-12-22 | **v1.5（纯追加，契约先行）**：上报面加 `POST <前缀>api/core/agents/{runId}/usage`（代理运行的 token 用量，`contracts/agent.lane.v1`「用量」），`report` 范围与匿名上报可调。只多放行一个「方法 + 路径」，缺省拒绝、原样字节全匹配的规则不变；v1.4 的实现不认它只是少一个能力，失败方向是拒绝（`403`）。占位实现：`REPORT_RE` |
| 2026-10-09 | **v1.4（纯追加，契约先行）**：权限范围与匿名上报（仓主 2026-10-09）。① 新令牌格式 `hct2`，签名覆盖身份 + 范围 + 令牌 id + 到期；范围 `report` ⊂ `read` ⊂ `write`，`hct1` 照常可用 = `write`；② verify 读网关转来的 `X-Original-Method`，对 `report` / `read` / 匿名按放行表缺省拒绝，范围不够回 `403`，`204` 多回 `X-Nexus-Scope` / `X-Nexus-Anonymous`；③ 什么凭据都不带的请求在单人模式下只放行上报面（`AUTH_ANONYMOUS_REPORT`，缺省开），出示了坏凭据仍是 `401`；④ `POST /api/auth/tokens` 收 `name` / `scope`、多回 `id` 等字段、可回 `409`；`POST /api/auth/tokens/revoke` 收 `tokenId`（单个吊销，可回 `404`）；新增 `GET /api/auth/tokens`；命令行 `token --scope --name`、`tokens`、`revoke-token`；⑤ health 可带 `anonymousReport`；⑥ 令牌文件多一个键 `tokens`（令牌记录 = 白名单，有界）。**2026-10-09 评审修订（仍是 v1.4）**：单个吊销 = 删记录、不留墓碑（吊销腾出名额，列表与 `201` 不再有 `revoked`，重复吊销回 `404`）；全部身份合计 1000 条的总上限；出示了空的会话 cookie / 空的 `Authorization` = `401`，不再当匿名；verify 路径不记请求日志；网关不设门的 location 也要置空三个 `X-Nexus-*` 头；补「部署要求」一节。三条不变量不变（不变量 1 的措辞补上新的两个头）。消费方（网关）须转 `X-Original-Method` 并覆盖转发两个新头——`gateway.v1` 第九节 |
| 2026-09-28 | **v1.3（纯追加，契约先行）**：设备令牌认的路径从 `<前缀>api/core/` 扩到再加 `<前缀>api/mcp/`（`contracts/mcp.tools.v1` 的对外入口）。只多开一个只读接口前缀，页面、`api/auth/`、`api/agent/` 照旧 `401`；v1.2 的实现不认它只是少一个能力，失败方向是拒绝。三条不变量不变。占位实现随 v0.3 AI 桥实现 PR 跟上（`_api_uri` 认两个前缀，测试 `test_bearer_opens_mcp_but_not_agent`） |
| 2026-09-28 | **v1.2（纯追加）**：设备令牌。verify 可读 `Authorization: Bearer`（只在 `X-Original-URI` 落在 `<前缀>api/core/` 下时认，带了 Bearer 不回落到 cookie；原有 cookie 路径行为不变）；新增 `POST /api/auth/tokens`、`POST /api/auth/tokens/revoke`（只认 cookie、须 `application/json`）；消费方须给 verify 子请求带 `X-Original-URI`（gateway.v1 两份组装早已带）；换实现清单加一条可选项；安全约定加第 7 条。占位实现：`hct1.` 无状态令牌、按租户纪元吊销（`AUTH_TOKENS_FILE`）、`AUTH_TOKEN_DAYS`、命令行 `token` / `revoke`；没设 `AUTH_SECRET` 不发令牌。三条不变量不变 |
