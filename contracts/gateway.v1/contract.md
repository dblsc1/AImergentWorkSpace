# gateway.v1 · 网关对外接口契约

> 网关是整站唯一的入口（nginx）。本契约规定**部署方怎么在不改、不复制本仓任何文件的
> 前提下**接自己的东西：换认证服务、换登录页、加自己的路由、让自己的路由受同一道门
> 保护、拿到当前租户。
>
> 标【冻结】的条目定了就不随便改；要改就发 gateway.v2，v1 保持可用。
> 实现：`deploy/nginx/templates/default.conf.template`（手写的默认组装）与
> `tools/generate.py`（`install.sh add` 生成的组装），共用 `modules/nginx-docker/`
> 里的门片段、注入片段与静态资源。两份组装都由 CI 真起一遍核对本契约。

```yaml
provides:
  - id: gateway.v1
    summary: 整站入口。认证服务 / 登录页 / 额外路由可替换，租户头由网关覆盖
consumes:
  - id: auth.gate.v1
    contract: ../auth.gate.v1/contract.md
    purpose: 登录门。verify 的 204/401 决定放行与否，204 可带租户头
```

## 一、怎么接：只用自己的 `.env` 与 override 文件

部署方的一切改动放在仓外：

```sh
cd deploy
docker compose -f docker-compose.yml -f /你的/override.yml up -d
```

`.env` 里能设的网关变量：

| 变量 | 缺省 | 作用 |
|---|---|---|
| `AUTH_UPSTREAM` | `auth:8010` | 认证服务地址（`host:port`，须在 compose 网络里可达）【冻结】 |
| `HONEYCOMB_LOGIN_DIR` | 登录门占位件自带的页面 | 登录页静态目录，挂在 `/login/`【冻结】 |
| `HONEYCOMB_EXTRA_ROUTES_DIR` | `deploy/nginx/extra`（空） | 额外路由目录，见第四节【冻结】 |
| `HONEYCOMB_BASE_PATH` | `/` | 站点前缀：整站挂在子路径下时设，如 `/Cockpit/`，以 `/` 开头和结尾。见第七节【冻结】 |
| `AGENT_UPSTREAM` | `agent:8030` | 聊天后端地址（`host:port`），实现 `agent.chat.v1`。见第八节（2026-09-28 追加）。**2026-10-14 追加（v0.4）：开源版组装里缺省改为空 = 不转发（见第八节「聊天后端可选」）；契约上的含义不变，要转发就设成 `host:port`** |

路径变量写**绝对路径**最稳；相对路径按 compose 文件所在目录解析。

一个完整的 override 例子——换掉认证服务、换登录页、加一条路由：

```yaml
# /srv/my-deploy/override.yml
services:
  my-auth:
    image: my-org/my-auth:1.0
    networks: [honeycomb-net]
  web:
    depends_on:
      my-auth:
        condition: service_started
```

```sh
# /srv/my-deploy/.env（与 deploy/.env 合并使用，或直接写进 deploy/.env）
AUTH_UPSTREAM=my-auth:9000
HONEYCOMB_LOGIN_DIR=/srv/my-deploy/login
HONEYCOMB_EXTRA_ROUTES_DIR=/srv/my-deploy/routes
```

换掉认证服务时，把缺省的占位认证服务关掉——同一个 override 里加：

```yaml
  auth:
    profiles: [disabled]
```

网关对它的依赖是可选的（`required: false`），关掉之后照常启动。

## 二、认证上游【冻结】

- **整个 `/api/auth/` 前缀**原样转给 `AUTH_UPSTREAM`，不止 verify / login / logout。
  你的认证服务在这个前缀下放什么端点都行（短信登录、账号管理……）。
- 网关内部的放行判据只调一个端点：`GET /api/auth/verify`（auth.gate.v1）：
  **2xx 放行，401 跳登录页，403 回 403；其它状态码网关回 500**（nginx auth_request
  的固定语义）。认证服务出错时请回 401，别回 5xx——否则用户看到的是 500 而不是登录页。
- **责任边界**：`/api/auth/` 这个前缀在网关上**不设门**——登录接口必须未登录可达，
  设门就锁死了唯一的入口。所以**认证服务在这个前缀下的每一个非登录端点都必须自己
  鉴权**，网关不替它挡。别以为「在网关后面」就等于「受保护」。
- 网关转给认证服务的请求**不带**客户端的 `X-Nexus-Tenant`（见第五节）。
- verify 子请求带 `X-Original-URI: $request_uri`（原始请求的路径，含站点前缀、未解码），
  并照 `auth_request` 的缺省把原请求的其余头（含 `Authorization`）原样带过去。
  auth.gate v1.2 的设备令牌靠这两样判断「只开 `/api/core/*`、不开页面」；自己写的门
  子请求也要保留这两样，否则令牌一律被拒（失败方向是拒绝，不是放行）。

## 三、登录页【冻结】

- `HONEYCOMB_LOGIN_DIR` 目录挂在 `/login/`，入口 `index.html`，不设门、不注入顶栏。
- 未登录访问受保护页面一律 302 到 `/login/`（相对 Location，端口由浏览器沿用）。

## 四、额外路由【冻结】

- `HONEYCOMB_EXTRA_ROUTES_DIR` 目录里每个 `*.conf.template` 文件，由网关启动时用
  envsubst 渲染，再 `include` 进 server 块。**只有 `.conf.template` 结尾的文件会被读**。
- 文件内容是若干 nginx `location` 块。可用的模板变量：
  - `${HONEYCOMB_BASE_PATH}`：站点前缀，写在 **location 路径**里（nginx 的 location
    路径不接受运行期变量，只能在渲染时写成字面量）。
  - `${AUTH_UPSTREAM}`：认证服务地址。
- 可用的 nginx 变量（写在**取值处**，如 `proxy_pass`、`return`）：
  - `$honeycomb_base`：同 `HONEYCOMB_BASE_PATH`。
  - `$honeycomb_tenant`：当前租户（仅在 include 了 gate.inc 的 location 里有值）。
- 其余 `$xxx` 照常是 nginx 自己的变量——渲染只替换上面列出的名字。

**站点前缀**：按 `${HONEYCOMB_BASE_PATH}` 写路径，整站挂到子路径时你的路由不用改
（第七节）。

### 让自己的路由受同一道门保护【冻结】

```nginx
location ${HONEYCOMB_BASE_PATH}my-app/ {
    include /etc/nginx/honeycomb/gate.inc;     # 未登录跳登录页；转发租户头
    include /etc/nginx/honeycomb/inject.inc;   # 可选：注入共享顶栏（仅 HTML 页面）
    proxy_pass http://my-app:3000/;
}
```

`gate.inc` 展开后就是下面四行，名字【冻结】，也可以直接手写（2026-10-09 起文件里还多四行转发调用方范围，见第九节）：

```nginx
auth_request /__auth_verify;
auth_request_set $honeycomb_tenant $upstream_http_x_nexus_tenant;
error_page 401 = @to_login;
proxy_set_header X-Nexus-Tenant $honeycomb_tenant;
```

- `/__auth_verify`：内部校验入口（`internal`，外部访问 404）。
- `@to_login`：未登录跳转。
- 注意 nginx 的继承规则：location 里只要写了任意一条 `proxy_set_header`，外层的就全部
  失效——所以 gate.inc 必须和你自己的 `proxy_set_header` 写在同一个 location 里。

## 五、租户头 `X-Nexus-Tenant`【冻结】

- 认证服务的 verify 放行时（204）**可以**带响应头 `X-Nexus-Tenant: <租户 id>`。
- 网关把它原样设到每一条受保护转发的请求上；认证服务没给就是空，**空值不转发**。
- **客户端自己带来的 `X-Nexus-Tenant` 一律被覆盖**，到不了任何后端，也到不了认证服务。
  后端能看到的租户只可能来自认证服务。
- 租户 id 格式：`^[A-Za-z0-9_.:-]{1,64}$`。**由后端校验**（nexus-core 不合规即 400，
  不清洗、不截断）；网关只负责转发与覆盖。
- 单人部署（占位认证服务的共享口令登录不给租户）：后端收不到这个头，按单一租户工作，
  行为不变。占位认证服务的账号登录（auth.gate v1.1）给每个账号一个租户。

## 六、其它固定行为

| 路径 | 行为 |
|---|---|
| `/`（即站点前缀，下同，见第七节）| 302 到主界面（装了哪个前端声明 `home: true` 就去哪）|
| `/healthz` | 200，不设门，给健康检查用 |
| `/__cockpit/*` | 共享顶栏、设计 tokens、站点图标。不设门（不含用户数据）|
| `/__cockpit/current` | 顶栏计时芯片的数据。设门；未登录或后端挂了回 `{"degraded":true,"running":false}`，不跳登录页 |
| `/favicon.ico` `/favicon.svg` | 站点图标 |

前端页面（hive、ring 及以后装的）被注入同一套顶栏：页签按**已装的前端**生成，没装
的前端没有页签。

## 七、整站挂在子路径下【冻结】

前面还有一层反代、要把整站挂在 `https://example.com/Cockpit/` 下时，设
`HONEYCOMB_BASE_PATH=/Cockpit/`（外层反代把 `/Cockpit/` 原样转给网关，**不去前缀**）。

- **对外**：下面第六节的每个路径、登录页、前端页面、`/api/...`、额外路由，全部挂在
  前缀下（`/Cockpit/hive/`、`/Cockpit/api/core/...`）。跳转（未登录跳登录页、根路径跳
  主界面）都带前缀。例外只有两个：`/healthz`（给容器健康检查，外层反代不用转）和
  `/__auth_verify`（内部子请求）。
- **对后端与认证服务**：网关转发时**去掉前缀**——nexus-core 永远看到 `/api/core/...`，
  认证服务永远看到 `/api/auth/...`。它们不需要知道前缀，除了下一条。
- **会话 cookie 的 `Path`** 由认证服务定，应设成站点前缀（同一域名下别的站点收不到这个
  会话）。占位认证服务读 `AUTH_BASE_PATH`，compose 把它设成同一个值。
- **前端页面**：网关往每个注入顶栏的页面里注入 `window.HONEYCOMB_BASE`（值即前缀），
  页面的请求与跳转都从它拼，不写死 `/api/...`。没注入时按 `/` 处理。登录页不注入，
  从自己的地址推前缀（`<前缀>login/`），`next` 只接受前缀内的地址。
- 顶栏页签 `window.HONEYCOMB_NAV` 里的地址已含前缀。

CI 把手写与生成的两份组装各按 `/` 与 `/Cockpit/` 真起一遍。

## 八、AI 桥：聊天后端与 MCP（2026-09-28 追加，v0.3）

两条新的受保护路由，都 `include gate.inc`（过门、覆盖租户头）：

| 对外路径 | 转给 | 契约 |
|---|---|---|
| `<前缀>api/agent/` | `AGENT_UPSTREAM`（缺省 `agent:8030`；2026-10-14 起缺省为空 = 不转发，过门后回 `502`，见下）的 `/api/agent/` | `contracts/agent.chat.v1` |
| `<前缀>api/mcp/` | MCP 服务（缺省 `mcp:8020`）的 `/api/mcp/` | `contracts/mcp.tools.v1` |

- **换聊天后端**：同换认证服务——override 里加自己的服务（接到 `honeycomb-agent-net`），`.env` 里设
  `AGENT_UPSTREAM`，把缺省的 `agent` 服务 `profiles: [disabled]`。前端、MCP 都不用动。
- 两条路由转发时**清掉** `Cookie` 与 `Authorization`（`proxy_set_header ... ""`）：门已经在网关验过了，
  后端只需要租户头；用户凭据不该出现在一个会跑大模型的进程里。门子请求照旧拿得到这两个头
  （子请求读的是客户端原始请求头，不受本 location 的 `proxy_set_header` 影响）。
- `<前缀>api/agent/`：`proxy_buffering off`（SSE 逐条到浏览器），`proxy_read_timeout` 不短于 300 秒
  （聊天后端每 15 秒发心跳）。`<前缀>api/mcp/`：同样关缓冲（Streamable HTTP 可能回 SSE）。
- 设备令牌：auth.gate v1.3 起对 `<前缀>api/mcp/` 也认（让用户自己的 MCP 客户端能接）；
  `<前缀>api/agent/` **不认令牌**，只认浏览器会话。
- 网络：新增内部网 `honeycomb-agent-net`，上面只有网关、MCP、聊天后端。nexus-core、认证服务、mongo
  **不在**这张网上——聊天后端够不着它们，读数据只能经 MCP（`mcp.tools.v1` 第三节）。MCP 同时在两张网上。
- **缺了它们网关照常起**：这两条路由的上游用运行期解析（`resolver 127.0.0.11` + 变量写 `proxy_pass`），
  不在启动时解析——否则关掉 `agent` 服务、或 `AGENT_UPSTREAM` 指向的服务还没起，nginx 直接起不来，整站跟着挂。
  连不上时这两条路由回 502；前端按 `agent.chat.v1` 把聊天面板整块藏起来。
- **聊天后端可选（2026-10-14 追加，接口与上一条不变）**：开源版自 v0.4 起缺省**不起** `agent` 服务（compose profile `agent`；`.env` 设
  `COMPOSE_PROFILES=agent` 才起，缺省组装不要模型密钥、也不拉 agent 镜像）。**同时 `AGENT_UPSTREAM` 在开源版组装里缺省为空**：
  空值 = 内置聊天没开，`<前缀>api/agent/` 过门之后（未登录照旧 302）**直接回 502，不解析任何主机名、不转发任何请求**——否则 Docker DNS 会把
  不认识的名字转给宿主的解析器，局域网 DNS 恰好有个叫 `agent` 的主机时，用户在聊天框里敲的字就发过去了。开内置聊天要 `.env` 里两行：
  `COMPOSE_PROFILES=agent` 与 `AGENT_UPSTREAM=agent:8030`；用自己的聊天后端只设 `AGENT_UPSTREAM=<host:port>`。
  没起时 `<前缀>api/agent/*` 过门后回 **502**（仍是上条的「连不上」，不另立 404 / 503）；前端的判据只是 `GET <前缀>api/agent/health`
  不是 200 + JSON，每次打开页面问一次，不轮询。网关与 `web` 的健康不依赖 `agent`。


**实现落定（v0.3 MCP 实现 PR，追加）**：

- **网络名【冻结】**：compose 里的网络键是 `honeycomb-agent-net`，按 compose 惯例实际网络名是
  `<项目名>_honeycomb-agent-net`（项目名即 `HONEYCOMB_PROJECT`，缺省 `honeycomb` → `honeycomb_honeycomb-agent-net`；
  同机第二套 `honeycomb-2` → `honeycomb-2_honeycomb-agent-net`）。按项目分开是有意的：同一台机器上两套部署的聊天后端
  不能互相够到对方的 MCP。部署方接自己的服务：与本仓 compose 同项目合并（`-f docker-compose.yml -f override.yml`）时
  在 override 里写 `networks: [honeycomb-agent-net]`；从另一个 compose 项目接时声明
  `networks: {honeycomb-agent-net: {external: true, name: <项目名>_honeycomb-agent-net}}`。**键名与这条命名规则改了就是破坏性变更**（发 gateway.v2）。
- MCP 上游固定 `mcp:8020`，不设变量：换 MCP 实现 = override 里用同名服务 `mcp` 顶替。
- 生成的组装（`install.sh add`）：路由由模块清单声明，`bridge: true` 即本节这套（过门、清凭据头、关缓冲、
  运行期解析），`upstreamEnv: <变量>` 让上游可由 `.env` 换（网关的 `NGINX_ENVSUBST_FILTER` 自动放行它）；
  清单的 `service.networks` 追加 `honeycomb-agent-net`，网关随之接上这张网。所以生成的组装里这两条路由跟着
  `mcp`、聊天后端模块装上才出现；手写的默认组装两条都常驻。
- 验证：CI「网关契约」job 把 `mcp` 用 profiles 关掉（网关照常起、`/api/mcp/` 回 502），聊天后端换成回显请求头的
  小服务（收不到 `Cookie` / `Authorization` / 伪造的租户头）；「多账号」job 用设备令牌经网关调 MCP。

## 九、调用方范围与匿名上报（2026-10-09 追加，v0.4）

auth.gate v1.4 让设备令牌带范围（`report` / `read` / `write`），并让不带凭据的请求只能上报。网关这边四件事：

- **门子请求多带一个头**：`/__auth_verify` 加 `proxy_set_header X-Original-Method $request_method;`
  （子请求自己的方法永远是 `GET`，`$request_method` 给的是原始请求的）。认证服务据「方法 + `X-Original-URI`」
  判断范围够不够。这一句同时盖掉客户端自带的同名头。
- **`gate.inc` 多四行**（原来四行不动，名字照旧【冻结】）：

  ```nginx
  auth_request_set $honeycomb_scope $upstream_http_x_nexus_scope;
  auth_request_set $honeycomb_anonymous $upstream_http_x_nexus_anonymous;
  proxy_set_header X-Nexus-Scope $honeycomb_scope;
  proxy_set_header X-Nexus-Anonymous $honeycomb_anonymous;
  ```

  与租户头同一套纪律：认证服务没给就是空，**空值不转发**；**客户端自己带来的 `X-Nexus-Scope` /
  `X-Nexus-Anonymous` 一律被覆盖**，到不了任何 `include gate.inc` 的后端。`/__cockpit/current` 那条手写了门的
  location 也加了同样四行。
  **不设门、但转给上游的 location**（认证服务自己的 `/api/auth/`、`/__auth_verify` 子请求、模块声明 `gated: false` 的
  路由）要把 `X-Nexus-Tenant` / `X-Nexus-Scope` / `X-Nexus-Anonymous` 都置空（`proxy_set_header … "";`）：客户端自带的
  三个头不转给任何上游。两份组装都是这样，`tools/test_install.py` 逐条 location 核对。后端也不得绕过网关被直连
  （auth.gate.v1「部署要求」）。
- **手写门的部署方**：第四节那四行照旧可用。但如果你的 location 自己转给 nexus-core 或 MCP，要把上面四行也写上——
  否则后端看不到范围，只剩认证服务那一道。不带凭据的请求到不了你的路由：认证服务只对
  `<前缀>api/core/agents/…` 的四个上报端点放行匿名（`auth.gate.v1` v1.5 起加 `usage`，共五个）。
- **匿名上报的限速**：`<前缀>api/core/` 这条 location 上有一个专用的限速区 `honeycomb_anon`：
  **不带 `Authorization` 头**、`POST` 到 `/api/core/agents/` 下的请求，按客户端地址每分钟 120 个、突发 60 个，
  超了回 `429`。带令牌的请求不进这个区（网页会话的这类请求也算在内——页面不发这种请求）。前面还有一层反代时，
  所有人共用一个地址的额度（同登录限次的天花板，`auth.gate.v1` 安全约定 6）：这种部署请在外层限速，或关掉匿名上报。

状态码：认证服务回 `403`（令牌有效但范围不够）→ 网关回 `403`；回 `401`（没登录、坏令牌、匿名不许）→ 照旧跳登录页。

验证：CI「组装冒烟」四格（两份组装 × 两种前缀）与「多账号」跑 `deploy/test/scopes.sh`：三种范围各能做什么、
匿名只能上报、单个吊销、伪造的三个头都被盖掉、限速回 `429`。

## 十、本机请求标记（2026-10-27 追加，v0.5）

- 网关对每个转给上游的请求设 `X-Nexus-Same-Host`：TCP 对端是回环地址，或是网关容器所在网络的网关地址（即宿主机本身发来的请求）时为 `1`，否则置空。客户端自带的同名头一律被覆盖，规矩同第九节的三个头。
- 用途：nexus-core 把本机发来的匿名上报当作已核实（nexus-core v2.43）。令牌只用于别的机器。
- 开关：`.env` 里 `HONEYCOMB_SAME_HOST_TRUSTED`，缺省 `true`；设 `false` 时一律置空。网关前面还有一层同机反代时，所有请求都像本机发来的：这种部署请设 `false`。
- 同样请设 `false` 的还有：Docker Desktop、rootless Docker，以及发布了 IPv6 端口而没有 ip6tables 的主机（经 docker-proxy 进来的请求对端就是网关地址）。

## 十一、「团队」页路由（2026-12-22 追加，v0.6，纯追加）

- 新增页面路由 `${HONEYCOMB_BASE_PATH}team/`：过门（`gate.inc`），不注入顶栏（页面自带顶栏，下面用同源 `iframe` 装 `../hive/`）。静态目录是 `contracts/auth.gate.v1/stub/team/`，网关镜像里在 `/usr/share/nginx/html/team/`，源码版以只读卷挂进去。
- 网关不发 `X-Frame-Options` / `frame-ancestors`，同源页面可以装 `hive/`；这一条保持，别加成 `DENY`。
- 页面用到认证服务的 `GET api/auth/team`、`POST api/auth/team/view`（`auth.gate.v1` v1.6）；两个端点在 `api/auth/` 下，照旧不设门、自己鉴权。
- 目前只有手写组装（`deploy/`）与发布版网关镜像带这条路由；`install.sh add` 生成的组装还没有。
- 新增环境变量 `AUTH_TEAM_ADMINS`（传给认证服务，缺省空 = 页面只显示「这个账号不是团队管理员」）。网关自己不读它。

## 十二、「待批准」页与「自动记录」页退役（2026-12-22 追加，v0.6，纯追加）

- 顶栏页签只剩「任务」：`window.HONEYCOMB_NAV.tabs` 里没有 `${HONEYCOMB_BASE_PATH}assistant/` 与 `${HONEYCOMB_BASE_PATH}auto/`。手写组装（`deploy/`）、发布版网关镜像与 `install.sh add` 生成的组装三者逐字相同；清单里不再声明这两个页签。
- `${HONEYCOMB_BASE_PATH}assistant/` 与 `${HONEYCOMB_BASE_PATH}auto/` 下的任何路径（含不带末尾斜杠的 `assistant`、`auto`）都临时跳转 `302` 到 `${HONEYCOMB_BASE_PATH}hive/`，写法同「计时页并入蜂巢页」的 `timer`：不挂目录、不注入顶栏。跳转本身不过门，目标页 `hive/` 过门，所以未登录的人最终还是落到登录页。
- 三份组装都做：手写的 `deploy/nginx/templates/default.conf.template`（发布版网关镜像直接用它）、生成器 `tools/generate.py`（模块清单里的 `retired_pages: [{prefix, to}]`，两个值都形如 `/名字/`）、发布版 `release/web.Dockerfile` 与 `deploy/docker-compose.yml` 不再把 `modules/assistant/code/frontend` 烤进或挂进网关。
- 令牌与活动检测的权限搬到蜂巢页右上角「设置」，待批准的在右上角「AI 决策」（`hive.stage.v1`「三十八」）。第七节的子路径部署对这两个跳转同样生效。
- **取代**：第八节与本契约其它地方凡把「待批准」页、「自动记录」页当作可访问页面的话。原有的 `/assistant/`、`/auto/` 页面源码留在 `modules/assistant/code/frontend/`，没有删除。

## 十三、管理端口与员工端口（2026-12-23 追加，v0.6，纯追加）

仓主 2026-12-22（经部署会话转述，名字仓主直接批过）：「/team这名字不行，改为/admin」「你应该弄一个管理员专用的管理端口，和一个员工上报的端口」。数据仍然只有一份，在这台服务器上；分开的是入口。

### 两个监听（规范性）

| | 员工端口 | 管理端口 |
|---|---|---|
| 容器内 | `80`（原有的那个） | `81` |
| 宿主机 | `HONEYCOMB_BIND`（原有） | `HONEYCOMB_ADMIN_BIND`，缺省 `127.0.0.1:8831` |
| 给谁 | 员工的浏览器、AI 上报、MCP | 管理员的浏览器，缺省只有这台电脑自己连得上 |

网关按**连接进来的监听**定出这个请求在哪一边，写进内部头 `X-Nexus-Port`（`admin` 或 `employee`），随每个转出去的请求带上：认证的 verify 子请求、`api/auth/` 的转发、各上游。客户端自带的同名头一律被覆盖，规矩同第九节。

### 管理端口上有什么（规范性）

| 路径 | 行为 |
|---|---|
| `${HONEYCOMB_BASE_PATH}`（站点根） | `302` 到 `${HONEYCOMB_BASE_PATH}admin/` |
| `admin/` | 管理页（原「团队」页，第十一节），过门，不注入顶栏。静态目录 `contracts/auth.gate.v1/stub/admin/`，镜像里 `/usr/share/nginx/html/admin/` |
| `team/`、`team` | `302` 到 `admin/` |
| `login/`、`api/auth/`、`__cockpit/`、站点图标 | 同员工端口 |
| `hive/`（含 `hive/pets/`）、`api/core/` | 同员工端口的写法（过门）：管理员看某个成员时用。放不放由认证服务按 `auth.gate.v1` v1.10 定 |
| `api/mcp/`、`api/agent/`、`ring/`、别的 | `404` |

未登录过门失败时跳的是**这一边**的 `login/`。

### 员工端口上少什么（规范性）

`admin/`、`admin`、`team/`、`team` 一律 `404`。其余与本节之前完全一样。`api/auth/` 下的管理接口由认证服务按端口回 `404`（`auth.gate.v1` v1.10），网关不另写规则。

### 三份组装与配置

- 手写组装 `deploy/nginx/templates/default.conf.template` 与发布版网关镜像（直接用它）带两个监听；两份 compose（`deploy/`、`release/`）给网关多映射一个端口 `"${HONEYCOMB_ADMIN_BIND:-127.0.0.1:8831}:81"`。
- compose 把 `HONEYCOMB_BIND`、`HONEYCOMB_ADMIN_BIND` 的值原样传给认证服务（`AUTH_EMPLOYEE_BIND`、`AUTH_ADMIN_BIND`），只用来在「登错了端口」的回答里给出端口号。
- 生成的组装（`install.sh add`）只有一个端口、还没有 `admin/` 页：`$honeycomb_port` 恒为空，`X-Nexus-Port` 不发，客户端自带的在每条转发上都被清掉；认证服务按单端口行为工作。
- 第七节的子路径部署对两边同样生效。老的 compose（没有映射 `81`）配新网关：管理端口从外面连不上，员工端口照常。
- 管理端口是白名单：上表之外的路径在选路由之前就回 `404`，不过门。第四节的额外路由只在员工端口上，管理端口对它们回 `404`。
- 发布版安装脚本在 `.env` 里没有 `HONEYCOMB_ADMIN_BIND` 时（第一次装，或从没有管理端口的版本升级）定一个写进去：同名环境变量给了就用它，否则从 `8831` 起取第一个本机容器还没占的端口，绑 `127.0.0.1`。以后沿用 `.env` 里的。
- `gate.inc` 多一行 `proxy_set_header X-Nexus-Port $honeycomb_port;`：include 它的路由（含第四节的额外路由）转给后端的是网关认定的值，客户端自带的被覆盖。照第四节手写那几行的，要自己加这一行。
- **取代**：第十一节的页面路由 `team/`（改为本节的 `admin/`，且只在管理端口）。

## 实现说明（不改接口）

- **2026-09-30 · 上游运行期解析**（0.2.x 修复）：以前 `proxy_pass` 写死主机名，nginx 只在启动时解析一次；
  `docker compose up -d` 只重建了 nexus-core 或认证服务（升级只换了它的镜像）时它换了 IP，网关还打旧 IP，
  `/api/core/`、登录门一直 502，直到重启 web。现在两份组装的每条上游（nexus-core、`AUTH_UPSTREAM`、
  模块清单声明的路由）都用 `resolver 127.0.0.11 valid=10s` + 变量 `proxy_pass`，后端重建后 10 秒内自动跟上；
  转发路径由 `rewrite … break` 去前缀，后端看到的路径与 query 串不变（唯一差别：请求行里**未编码**的
  非 ASCII 或 `"<>` 之类字符，现在按百分号编码转发，含义相同；浏览器本来就会编码）。
  附带：上游没起时网关照常启动，这些路由回 502（顶栏芯片仍回降级 JSON）。
  `AUTH_UPSTREAM` 仍是 `host:port`，主机名须能被 Docker 内置 DNS 解析（compose 服务名 / 网络别名，或直接写 IP）；
  只写在 `extra_hosts`（容器 `/etc/hosts`）里的名字不行。CI：`deploy/test/recreate.sh` 在两份组装、两种前缀下
  单独重建 nexus-core 与 auth，不重启网关，断言 `/api/core/` 200。
- **2026-09-30 · 并入 v0.3**：第八节两条 AI 桥路由（手写与生成的 `bridge: true`）改成同一写法：共用 server 级
  `resolver`（不再每个 location 各写一条），`rewrite` 用 `\Q…\E` 按字面匹配站点前缀并带 `(?s)`，补写与普通路由
  同形的 `proxy_redirect`；生成组装里的变量名统一为 `$honeycomb_up_<序号>`。`recreate.sh` 同样逐个重建 `mcp`、`agent`。
- **2026-10-08 · 让 AI 认窗口（nexus-core v2.15）不动本契约**：第八节的网络划分一个字不改——`honeycomb-agent-net` 上
  仍然只有 web、mcp、agent，nexus-core 不在上面、也不去调聊天后端。「cockpit 主动叫 AI」的方向反过来实现：聊天后端的后台工人
  定时经 MCP 的对内地址去取（`agent.chat.v1` 第十节、`mcp.tools.v1` v1.9），走的是既有的 agent → mcp → nexus-core 这一条，
  带的仍是租户头、不带用户凭据。没有新路由、新变量、新网络。
- **2026-10-14 · 聊天后端可选，`AGENT_UPSTREAM` 缺省改为空（追加，v0.4）**：第二节表里 `AGENT_UPSTREAM` 的契约含义不变，只是开源版三份组装（手写、发布版、生成）的缺省值从 `agent:8030` 改为空；空值时 `api/agent/` 的 location 把上游改指必连不上的回环地址 `127.0.0.1:1`（用 `if` + `set`，改写阶段，在 `auth_request` 之前只改变量、不 `return`，所以未登录照旧 302），已登录回 502，全程不查 DNS。接口、路径、清头、缓冲、超时一字未改。
- **2026-11-10 · 前端不再被浏览器启发式缓存（追加，v0.6）**：`inject.inc` 追加 `add_header Cache-Control "no-cache"`，
  include 了它的前端 location（蜂巢、待批准、自动记录、计时）里所有文件都按 ETag 先确认再用。接口、路径不变。
- **2026-12-22 · 待批准页、自动记录页退役（追加，v0.6）**：新增第十二节。两个前缀 `302` 到蜂巢页，顶栏页签只剩「任务」，发布版网关镜像与源码版挂载不再带 assistant 目录；`/api/` 下所有接口不变。
