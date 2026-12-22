# HoneyComb

事件溯源的时间与任务内核。分区 → 项目 → 任务，计时流水只进不改，所有读端都是投影。

**不是** 又一个待办清单。它记的是**你实际把时间花在哪了**，而不是你计划花在哪。

English: [README.md](README.md)

---

## 只想用，不看代码

只需要 Docker（Windows / macOS 装 Docker Desktop），不需要源码、不需要 Python。

```sh
# Linux / macOS
curl -fsSL https://github.com/dblsc1/AImergentWorkSpace/releases/latest/download/honeycomb-install.sh | sh
```

```powershell
# Windows（PowerShell）
irm https://github.com/dblsc1/AImergentWorkSpace/releases/latest/download/honeycomb-install.ps1 -OutFile honeycomb-install.ps1
powershell -ExecutionPolicy Bypass -File .\honeycomb-install.ps1
```

装在 `./honeycomb`，登录口令打印一次（也存在 `honeycomb/.env`），打开 <http://127.0.0.1:8800/>。以后用新版本的同一个脚本再跑一次就是升级，数据保留。镜像来自 `ghcr.io/dblsc1/honeycomb-*`，见 `release/`。

下面是源码路线：clone、看、改、跑。

## 三十秒跑起来

```sh
cd deploy
cp .env.example .env
# 编辑 .env，给 HONEYCOMB_PASSWORD 设一个真正的口令 —— 没有默认值，不设起不来
docker compose up -d
```

然后开 <http://127.0.0.1:8800/>。

需要 Docker 和 Docker Compose，**其余什么都不用装**。没有 npm install，没有 pip install。

### 新装是空库，先灌演示数据

登录后进入任务蜂巢（`/hive/`），但新库是空的。灌一批**编造的**演示数据：

```sh
read -rsp '口令: ' HONEYCOMB_PASSWORD && export HONEYCOMB_PASSWORD
python3 seed/seed_demo.py
python3 seed/seed_demo.py --big     # 大盘：10 分区 / 40 项目
```

4 分区、9 项目、18 任务，再补 14 天的历史计时段，这样统计面板和右上角人的页面一打开
就有东西。纯标准库，零依赖。**可以重复跑** —— 同名的跳过，重复的补登由服务端
按 dedupe 去重（实测跑三遍，events 总数恒为 43）。

`read -rsp` 不回显、也不进 shell 历史（写成 `HONEYCOMB_PASSWORD=xxx python3 ...`
那种一行式**会**进历史）。脚本从环境变量读而不收命令行参数，所以也不出现在
`ps` 输出里。

### 默认只绑回环，这是有意的

`.env.example` 里 `HONEYCOMB_BIND=127.0.0.1:8800`。要放到局域网或公网：

- 改 `HONEYCOMB_BIND`
- **在前面加一层 TLS**（Caddy / nginx / Traefik 随你）
- 别把 80 直接暴露出去
- 在 `.env` 里设 `AUTH_ANONYMOUS_REPORT=false`：缺省单人部署接受**不带任何凭据**的代理状态上报（只能往泳道里加记录，读不到任何东西），端口对别人开放时应当关掉，见下面「给桌面程序、AI 代理用的令牌」

登录门是单口令的，cookie 默认带 `Secure`。本机用 `127.0.0.1` / `localhost` 打开不受影响——浏览器把本机当安全来源。**用局域网 IP 走 HTTP 时浏览器不会保存它**：前面加 TLS；只在内网调试时才设 `AUTH_COOKIE_SECURE=false`，别在公网上设这个。

### 升级

`git pull` 之后照旧 `docker compose up -d`，nexus-core 会按新代码重新构建（有缓存，很快）；数据在卷里，不动。

---

## 它是怎么搭起来的

```
modules/      各模块的真代码。每个模块**独立可用**，不依赖别的模块
contracts/    契约。模块之间唯一的耦合点
deploy/       组装层。**零代码副本**，只用 compose + nginx 把模块拼成一个站点
install.sh    读契约解析依赖，生成 compose 与路由
```

### 模块只依赖契约 id，不依赖别的模块

这是整套结构的地基。`nexus-core` 不知道有没有前端，前端不知道登录门背后是一个 30 行的占位脚本还是一整套带数据库的账号系统。它们只认契约 id 和状态码。

于是"装哪几个模块"可以自动算出来：

```sh
./install.sh list              # 有哪些模块、各自 provides / consumes 什么
./install.sh plan nexus-core   # 依赖怎么解，不写文件
./install.sh add  nexus-core   # 解依赖并生成 compose/nginx
./install.sh doctor            # 核对已装清单与当前文件是否还对得上
```

缺的依赖按顺序找三个去处：**有模块提供它** → **有纯规范文档**（比如事件信封格式）→ **有占位实现**。三个都没有就**硬失败并列出缺了哪些 id**。

不会静默跳过。一个依赖悬空的安装比装不上更糟，因为它会在运行时以奇怪的方式坏掉，而你以为它装好了。

### 两份 compose，分工不同

| | 谁维护 | 什么时候用 |
|---|---|---|
| `deploy/docker-compose.yml` | 手写 | 默认组装，**零依赖开箱跑** |
| `deploy/generated/` | `install.sh add` 产出 | 换模块组合时 |

`install.sh doctor` 会比对两者的服务集合，漂移了就告警。

`list` / `plan` / `doctor` 零第三方依赖；只有 `add` 需要 `pyyaml`（要解析模块清单的嵌套结构）。**默认组装根本不用安装器**，这样"拉下来就能跑"不依赖任何 `pip install`。

---

## 这个版本里有什么

| | |
|---|---|
| `modules/nexus-core` | 事件溯源内核（FastAPI + MongoDB）。提供 13 个契约：计时、任务 CRUD、事件写入口与档案读端、以及树/圆环/甘特/导出等读端投影 |
| `modules/hive` | 任务蜂巢（`/hive/`），主界面。纯静态前端，数据全走 `/api/core/` |
| `modules/ring` | 计时台（`/ring/`）：贡献圆环 + 开始/停止/取消/补登。纯静态前端 |
| `modules/assistant` | 待批准（`/assistant/`）与自动记录（`/auto/`）两页已退役：两个地址 302 到蜂巢页，顶栏只剩「任务」。令牌与活动检测的权限搬进蜂巢页右上角「设置」，待批准的在右上角「AI 决策」。页面源码还在目录里，不再有地址可达 |
| `modules/nginx-docker` | 网关的公用件：共享顶栏、设计 tokens、站点图标，以及门片段与注入片段。网关把顶栏注入每个前端，页签按已装的前端生成 |
| `contracts/yq-event.v1` | 事件信封规范。**整个系统的核心契约** —— 所有写操作都是往这个信封里投事件 |
| `contracts/auth.gate.v1` | 登录门契约 + 占位实现（纯标准库，零依赖）+ 最小登录页 |
| `contracts/gateway.v1` | 网关对外接口：换认证服务、换登录页、加自己的路由、拿当前租户——都不用改本仓文件 |

两个前端都在登录门后面：打开 `http://127.0.0.1:8800/`，登录后落到任务蜂巢。前端目录是只读挂载进 nginx 的，改 `modules/<名>/code/frontend/` 里的文件，浏览器刷新就生效。

---

## 登录门是一道门，不是账号系统

`contracts/auth.gate.v1` 的占位实现做两件事：**共享口令**（所有人一份数据）和简单的**账号+密码**（每个账号一份自己的数据）。它刻意**没有**：自助注册、找回密码、权限分级、第三方登录。

### 多个账号，各用各的数据

适合家里或小团队局域网。在 `deploy/` 下：

```sh
# .env：HONEYCOMB_PASSWORD 留空，NEXUS_TENANT_STRICT=1
docker compose run --rm auth python /app/auth_stub.py adduser alice   # 输两遍密码
docker compose run --rm auth python /app/auth_stub.py adduser bob
docker compose up -d
```

登录页随之多出「账号」一栏。

团队：在 `.env` 里设 `AUTH_TEAM_ADMINS=alice`（账号名，逗号分隔），`docker compose up -d` 后，用这个账号登录并打开 `<站点>admin/`（管理端口：在服务器这台电脑上开 `http://127.0.0.1:8831/admin/`，`.env` 里的 `HONEYCOMB_ADMIN_BIND` 控制它的监听地址）。
点一个成员，就看到他的蜂巢：数据只读，「设置」里的 AI 权限、活动检测、分类可以替他改；点「不看了」收起。管理员也可以在 `<站点>admin/` 上新建账号、停用 / 启用账号、重设成员的密码；每个人在「设置」的「密码」卡里改自己的密码。管理员新建或重设的账号，第一次登录时必须先改掉密码。
`AUTH_TEAM_ADMINS` 里的账号是管理员账号，只能在管理端口登录；其余所有人（含共享口令）只能在员工端口登录，登错端口会提示该去哪个端口。

`passwd <名字>` 改密码，`deluser <名字>` 删账号（数据不动），`users` 列出全部；改密码、删账号两秒内把该账号所有已登录的地方踢下线。从共享口令切过来、想保留原来的数据：`adduser <名字> --id u_local`，这个账号就接手那一份。`NEXUS_TENANT_STRICT=1` 让后端拒绝没带账号的请求，而不是悄悄落进共用的那一份。

为什么这么划：开源版不该捆绑任何真实账号系统。需要更多的人，换掉那个实现就行 —— 只要还满足同一份契约的端点和三条不变量，**组装层一行都不用改**。

### 给桌面程序、AI 代理用的令牌：读 / 写 / 只上报

同步程序、代理钩子没有浏览器 cookie，给它一个令牌，请求头带 `Authorization: Bearer <令牌>`。令牌**只开接口、不开页面**，缺省一年有效。**令牌从不自动生成**：你发，你决定交给哪个代理、给多大权限。

| 范围 | 能做什么 | 给谁 |
|---|---|---|
| `report`（只上报） | 只能报告代理运行的开始 / 相位 / 心跳 / 结束。**读不到任何数据**，也写不了别的 | 编码代理的钩子（`tools/agent-hooks`） |
| `read`（只读） | 上报 + 读 `/api/core/` + MCP 的只读工具。什么都改不了 | 只需要了解情况的助理、你自己的 MCP 客户端 |
| `write`（读写） | 以前设备令牌的全部：还能上传活动与事件、让 AI 起草建议 | 桌面检测程序（`modules/ai-detector`）、完全信任的管理代理 |

只许人做的事（改检测设置与规则、确认建议、改挂时间……）对任何令牌都不开放。

- 网页上：登录 → 蜂巢页右上角 →「设置」→「Agent 令牌」：选范围、写备注、生成。令牌**只显示一次**，同时给出可以直接粘贴的配置；列表里可以单独吊销某一个。
- 接口：`POST /api/auth/tokens`（`Content-Type: application/json`，body `{"scope":"report","name":"笔记本"}`，都选填，缺省 `write`）；`GET /api/auth/tokens` 列出（没有令牌本身）；`POST /api/auth/tokens/revoke` body `{"tokenId":"…"}` 吊销一个，空 body 吊销自己名下的全部。
- 命令行（`deploy/` 下）：`docker compose exec auth python /app/auth_stub.py token alice --scope report --name 笔记本`、`tokens alice`、`revoke-token <id>`、`revoke alice`；不带名字 = 共享口令身份。

**不带令牌的请求只能上报。** 单人部署（只开共享口令）缺省接受不带任何凭据的上报：钩子不配令牌也能把状态报上来，这样报的运行记为「未验证」（`views/lanes` 里 `unverified: true`）、一律落收件箱。照直说它的代价：**开着的时候，能连到这个端口的任何人都能往你的泳道里加记录**——读不到任何东西、改不了已有的，但能加（网关限速、同时在跑的最多 20 个；一直发心跳的匿名调用方能把这 20 个名额占满最长 7 天，而不是 12 小时，期间别的匿名上报得 `429`）。缺省只绑本机回环时这没什么；**把端口开到局域网或公网时，在 `.env` 里设 `AUTH_ANONYMOUS_REPORT=false`**，改发 `report` 令牌。带了坏令牌、过期令牌的请求一律被拒，不会被当成匿名。开了账号登录（多用户）时没有匿名上报。

要先在 `.env` 里设 `AUTH_SECRET`（发布版安装脚本已写好；`deploy/` 下手搭的自己加一行随机串）——没有固定密钥时令牌重启就废，所以干脆不发。改密码、删账号、换掉或去掉共享口令，对应的令牌跟着作废；吊销两秒内生效。v0.3 发的老令牌（`hct1` 开头）照常可用，等于 `write`，不在列表里。

想自己实现，读 `contracts/auth.gate.v1/contract.md` 的「换实现要满足什么」一节；怎么把它接进网关（`AUTH_UPSTREAM`、换登录页、关掉占位件），读 `contracts/gateway.v1/contract.md`。

### 把你的 CLI 接到 HoneyComb

HoneyComb 的 MCP 服务器（Streamable HTTP，地址 `<你的站点地址>api/mcp/`，请求头
`Authorization: Bearer <TOKEN>`）任何 MCP 客户端都能接，直接用你已有的 AI 命令行即可。

1. 登录 → 蜂巢页右上角 →「设置」→「Agent 令牌」，选范围并生成令牌。默认选 **`write`（读写）**：AI 能起草建议 / 规则、提议新项目（缺省仍要你本人确认才生效；你打开「允许 AI 直接改分类规则」开关后，AI 才能直接改规则，可一键撤回它的上一次改动）。只想让 AI 读就选 **`read`（只读）**（13 个只读工具）。`report`（只上报）令牌用不了 MCP。
2. 把它写进客户端的 MCP 配置。`<你的站点地址>` 含子路径、以 `/` 结尾（如 `http://127.0.0.1:8800/`）。

Claude Code：

```sh
claude mcp add --transport http honeycomb <你的站点地址>api/mcp/ \
  --header "Authorization: Bearer <TOKEN>"
```

Codex CLI（`~/.codex/config.toml`，令牌从环境变量读）：

```toml
[mcp_servers.honeycomb]
url = "<你的站点地址>api/mcp/"
bearer_token_env_var = "HONEYCOMB_TOKEN"   # export HONEYCOMB_TOKEN=<TOKEN>
```

opencode（`opencode.json`）：

```json
{
  "mcp": {
    "honeycomb": {
      "type": "remote",
      "url": "<你的站点地址>api/mcp/",
      "headers": { "Authorization": "Bearer <TOKEN>" }
    }
  }
}
```

安全提醒：窗口标题等屏幕上的文字是不可信输入（网页标题里可以藏着写给你的 AI 的指令），
而命令行 AI 能在你的电脑上执行命令。先用 `read` 令牌，需要时再放宽。

桌面检测程序 `ai-detector` 的二进制未签名。macOS：「系统设置 → 隐私与安全性」点「仍要打开」，
或 `xattr -d com.apple.quarantine <文件>`；Windows：SmartScreen 点「更多信息 → 仍要运行」。
详见 `modules/ai-detector/README.md`。

### 内置 AI 聊天（可选，缺省关）

**缺省路径是用你自己的 AI CLI**（Claude Code / Codex / opencode），见上面「把你的 CLI 接到 HoneyComb」：不需要模型密钥。
所以缺省安装**不启动聊天服务**（`agent`）、不拉它的镜像，聊天面板和「让 AI 匹配」按钮也不提供。

想用页面里自带的聊天（问「这周我在哪个项目上花的时间最多」之类）：在 `.env` 里加两行 `COMPOSE_PROFILES=agent` 和 `AGENT_UPSTREAM=agent:8030`（前一行起服务，后一行告诉网关往哪转，缺一不可），
再填 `AGENT_API_KEY`（缺省模型 `deepseek/deepseek-flash`），然后 `docker compose up -d`；
开了但不填密钥，面板会提示你去填，别的功能不受影响。
之前在 `.env` 里填过 `AGENT_API_KEY` 的老安装，重跑安装脚本升级时，只要 `.env` 里一行 `COMPOSE_PROFILES` 都没提到，就会自动补上这两行，聊天照旧；想关就把这两行注释掉（脚本以后不会再动），升级时脚本还会删掉旧版留下的 agent 容器。**源码安装**（clone 仓库用 `deploy/`）不走安装脚本：填过密钥的要自己加这两行；要清掉旧容器：`docker compose --profile agent rm -sf agent`。
它只能经 MCP 的只读工具读你的数据，什么都不写、不跑命令、不上网。换模型、接本机 Ollama 或内网里的 OpenAI 兼容服务，
见 `deploy/.env.example` 的「AI 助手」一节。接口是 `contracts/agent.chat.v1`，缺省实现（opencode）在 `modules/agent/`。
想看它每一轮到底发了什么给模型、模型回了什么：`.env` 设 `AGENT_DEBUG=1` 重启，每条回答下面多一个「调试」。
那些记录就是你的数据（完整提示与工具结果）——**只在自己机器上调试时开**，用完改回 `0`。
打开「允许 AI 管理进行中的任务」之后，规则认不出你正在用的窗口时，助手会在后台自己认一下（计时页显示「自动 · …（AI 认的）」，
点「不对」就撤；每小时最多 12 次）。不想要它自己动：`.env` 设 `AGENT_AUTOTRACK=0`。

### 挂在子路径下

前面还有一层反代、要挂在 `https://example.com/Cockpit/` 下？`.env` 里设 `HONEYCOMB_BASE_PATH=/Cockpit/`，外层反代把 `/Cockpit/` 原样转过来（不去前缀）。页面、接口、跳转、登录 cookie 都跟着前缀走。见 `contracts/gateway.v1/contract.md` 第七节。

### 加自己的路由或前端

在仓外放一个目录，里面写 `*.conf.template`（nginx 的 location 块），`.env` 里设 `HONEYCOMB_EXTRA_ROUTES_DIR` 指过去。加一行 `include /etc/nginx/honeycomb/gate.inc;` 就受同一道登录门保护；再加 `inject.inc`，页面就带上共享顶栏。写法见 `contracts/gateway.v1/contract.md`。

---

## 数据在哪

Mongo 的 named volume `honeycomb_mongo_data`。

```sh
docker compose down      # 不删数据
docker compose down -v   # 连数据一起删
```

`modules/nexus-core/code/backend/scripts/` 下有备份/恢复/清理孤儿事件的脚本。备份**不进业务仓** —— 备份进业务仓会让每次备份后工作树永远是脏的。

---

## 想改点什么

**契约先行。** 有外部消费方的行为变更，先改 `contract.md` 再改代码，否则消费方按文档写的东西会在某次部署后悄悄坏掉。

**破坏性变更发新版本号**，不要就地改 v1。`auth.gate.v1` 就是 `auth.gate.v1`，改状态码或改不变量都得叫 `v2`，新旧并行。

**关键路径缺文件必须报错，不许静默跳过。** 可选件缺失要打印"已跳过"。唯一不许的是静默跳过然后报成功 —— 崩溃会让人停下，撒谎让人以为装好了。

---

## 贡献

见 [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md)。用 **DCO**（`git commit -s`），
不用 CLA —— 你的贡献以 AGPL-3.0 进来也永远是 AGPL-3.0，不会被以闭源条款转卖。

## 许可

**AGPL-3.0**，全文见 [LICENSE](LICENSE)。

自行部署、自己用、组织内部用 —— 完全自由，和 GPL 没区别。
**若你修改了代码并通过网络向他人提供服务**，需要向该服务的使用者提供你
修改后的完整源码（[AGPL-3.0 §13](LICENSE)）。这是 AGPL 区别于 GPL 的唯一
实质条款，也是选它的原因。自己一个人用、或组织内部不对外提供服务，不触发。

商标不在授权范围内 —— 这是 AGPL 本身的性质，不需要额外声明：
代码许可和商标许可是两件事，拿到前者不等于拿到后者。

> `LICENSE` 里是 AGPL-3.0 的**官方英文文本**。FSF **不授权任何翻译作为
> 有法律效力的版本**，所以**不要添加翻译版的 `LICENSE`** —— 非官方译文
> 拿来读可以，但不能替换英文原文，也不能并排放着让人以为两份同等有效。
> 这条写在中文版里，因为会动手加中文 LICENSE 的正是读中文的人。

### 关于 v0.1 的 MIT

**v0.1（2026-09-14）以 MIT 发布过，那份授权对当时已取得副本的人不可撤销。**
换许可只对之后的版本生效，收不回已发出去的。v0.1 的快照保留在 `v0.1`
分支上，仍按 MIT 条款。

写在这里是因为这件事会被反复问，而答案是确定的。

### 依赖的许可

运行期依赖不随本仓库分发，各自遵循自身许可：
FastAPI (MIT)、Uvicorn (BSD-3-Clause)、Pydantic (MIT)、PyMongo (Apache-2.0)、
pytest (MIT)、HTTPX (BSD-3-Clause)。

本仓库**不内嵌任何第三方源代码**。`contracts/auth.gate.v1/stub/web/`
下的前端是手写的，零依赖零框架。

**MongoDB 的 SSPL 值得单独看一眼。** 它不是 OSI 认可的开源许可，约束的是
"把 MongoDB 作为服务提供给第三方"这种用法。本项目只连接一个 MongoDB 实例，
不分发它也不转售它，所以不受约束。但如果你要把 HoneyComb 打包成 SaaS 卖，
自己去读 SSPL —— 那是你和 MongoDB 之间的事，与本项目的 AGPL 无关。
