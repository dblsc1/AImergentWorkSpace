# release/ · 发布包

小白路线（不 clone 源码、只装 Docker）用到的全部东西都在这里：

| 文件 | 作用 |
|---|---|
| `web.Dockerfile` | 网关镜像：nginx + 网关模板 + 顶栏 + 登录页 + hive / ring（`/assistant/` 与 `/auto/` 由网关 302 到 `/hive/`，assistant 目录不再放进镜像），文件与源码版挂载的是同一批 |
| `auth.Dockerfile` | 占位认证服务镜像（`contracts/auth.gate.v1` 的参考实现） |
| nexus-core 镜像 | 直接用 `modules/nexus-core/code/backend/Dockerfile` |
| mcp 镜像 | 直接用 `modules/mcp/code/server/Dockerfile`（v0.3 起，`contracts/mcp.tools.v1`） |
| agent 镜像 | 直接用 `modules/agent/code/backend/Dockerfile`（v0.3 起，`contracts/agent.chat.v1`；opencode 钉死版本在里面）。**v0.4 起内置聊天可选、缺省不起**：发布版 compose 里 `agent` 在 profile `agent` 下，缺省安装不拉这张镜像；`.env` 加两行 `COMPOSE_PROFILES=agent` 和 `AGENT_UPSTREAM=agent:8030` 才开（安装脚本升级时，老 `.env` 里填过 `AGENT_API_KEY` / `AGENT_BASE_URL` 且没提到过 `COMPOSE_PROFILES` 的会自动补上这两行；没开时升级会删掉这个项目里旧版留下的 agent 容器） |
| `docker-compose.yml` | 发布版组装，镜像标签是 `__VERSION__`，发布时替换 |
| `honeycomb-install.sh` / `.ps1` | 一键安装 / 升级，`__TAG__` 发布时替换。`.ps1` 必须保留 UTF-8 BOM |
| `honeycomb-connect.sh` / `.ps1` | 用户电脑上的一键连接：装 ai-detector、Claude Code 钩子、桌宠并注册自启，`--uninstall` 全撤回；`__TAG__` 发布时替换，`.ps1` 必须保留 BOM。契约见 `contracts/desktop.pet.v1`「连接脚本」。测试 `tools/test_connect.py` |
| `NOTES.md` | Release 页面的说明文字 |

## 怎么发一版（仓主）

1. dev 合进 main（`dev → main` 的 PR，CI 全绿）。
2. 在 main 上打标签并推：`git tag v0.2.0 && git push origin v0.2.0`。
3. `.github/workflows/release.yml` 自动：构建五张镜像（amd64 + arm64）推到
   `ghcr.io/dblsc1/honeycomb-{nexus-core,web,auth,mcp,agent}`（标签 `0.2.0` 与 `latest`），
   建 GitHub Release 并挂上 compose 与两个安装脚本。
4. **只有第一次**（新加的包也一样：v0.3 的 `honeycomb-mcp`、`honeycomb-agent`）：ghcr 新包缺省是私有的，匿名拉不下来。到 GitHub 个人主页 →
   Packages，把这几个包各自 Package settings → Change visibility 改成 Public。
   改完再从一台干净的机器跑一次安装脚本确认。
   release.yml 最后一个 job「镜像能匿名拉吗」在包还是私有时会**红**，点名是哪个包——
   改成 Public 后在 Actions 里 re-run 这个 job，绿了才算发完。

## 发布前怎么知道它装得起来

`ci.yml` 的「发布包」job 在每个 PR 上：本地构建同样五张镜像，用同一个安装脚本
（sh 与 PowerShell 7 各一遍）从空目录装、冒烟，再跑一次 sh 验升级路径。
Windows 自带的 PowerShell 5.1：CI（windows-latest）只验到解码、解析与随机口令写法；
runner 跑不了 Linux 容器，完整安装要真机验。
