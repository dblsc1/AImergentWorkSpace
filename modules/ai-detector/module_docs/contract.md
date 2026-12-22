# ai-detector · 对外接口契约

> 本文件是 ai-detector 对外行为的**唯一事实**。先改这里、再改代码，顺序不可颠倒。
> 破坏性变更必须先评估消费方并留变更记录，禁止悄悄删除既有承诺。
>
> ai-detector 是**桌面程序**（Go 单文件，Windows / macOS / Linux），不是服务端模块：
> 没有 `module.yaml`，`install.sh` 不装它，用户在自己电脑上下载运行。
> 它读本机 ActivityWatch 记下的窗口活动，合并成「段」，**在本机脱敏**，
> 附上分类建议，上传成 nexus-core 的**待确认建议**。它从不写事实：
> 人在界面上确认了，才由 nexus-core 写 `session.completed`。
>
> **当前版本**：`ai-detector.upload.v1` **v1.1**、`ai-detector.config.v1` **v1.1**、新增
> `ai-detector.archive.v1`（2026-09-30）。v1.1 全是追加：隐私从「一套写死的脱敏」变成
> 「写死的强制脱敏 + 一组可单独勾选的选项」（缺省值 = v1.0 的行为），选项可以在 Cockpit 网页上改
> （`detector.settings.v1`）；离开判定四个可选项；本机留档。上传形状只多一个可选字段 `idle`。
> **2026-10-02 追加**：`ai-detector.upload.v1` **v1.2**、`ai-detector.config.v1` **v1.3**——终端类程序
> **按标签页（程序 + 标题）各自成段**（见「合并」的「按标签页分段」）。上传形状一个字段不改，变的只是段怎么切。
> **2026-10-08 追加**：`ai-detector.upload.v1` **v1.3**、`ai-detector.presence.v1` **v1.1**、`ai-detector.config.v1` **v1.4**——
> 规则可以只到项目（`suggestion.projectId`）；网页设置 `autoTrack` 打开时在场心跳带规则对当前窗口的猜测 `guess`。
> 都是追加，`autoTrack` 关着时发出去的内容与此前逐字节相同。打开之后 nexus-core 会把规则高把握命中的段直接记成事实
> （nexus-core v2.14）——上面「人在界面上确认了，才……写」那句从此只在 `autoTrack` 关着时无条件成立。
> **2026-10-09 追加**：`ai-detector.presence.v1` **v1.2**、`ai-detector.config.v1` **v1.5**——在场心跳缺省改为
> **每 5 秒一拍**，每拍带上一拍以来人**依次**在过的窗口与各自的停留（`sentAt` + `spans`，串行、不重叠）。
> 仓主 2026-10-09：「把检测程序设置成每 5 秒汇报一次，每次汇报里带各个窗口的停留时间」「人的注意力只能串行」。
> 顶层的 `app` / `title` / `afk` / `guess` 含义不变（= 此刻），老 nexus-core 忽略多出来的键。

## 契约索引声明（provides / consumes）

```yaml
provides:
  - id: ai-detector.upload.v1
    summary: >
      「什么会离开这台电脑」的承诺：只有脱敏后的段（程序名、脱敏标题、起止、时长、建议），
      原始窗口切换记录不上传（v1.4：用户打开三级分类后，另传同样脱敏的 ≥ 1 秒原始记录）。形状见「上传」节。隐私默认值（默认关、可暂停、脱敏规则）
      是本条的一部分，由测试锁住。v1.1：强制脱敏（关不掉）+ 可选隐私项（detector.settings.v1）、
      段增可选 idle。v1.4：另传 ≥ 1 秒的原始记录（同样脱敏，见「原始记录」节）与只有时间格的键盘鼠标活动（见「键盘鼠标活动」节）。
  - id: ai-detector.archive.v1
    summary: >
      本机留档 `<配置目录>/archive/YYYY-MM-DD.jsonl`：每次发给 cockpit / 分类服务的内容
      （原始标题只过强制脱敏的 raw + 实际发出的 sent），只在本机，按 archiveDays 清理。
      `ai-detector archive` / `preview` 读它。形状见「本机留档」节。
  - id: ai-detector.config.v1
    summary: >
      本机配置文件 `<系统配置目录>/honeycomb/ai-detector.json` 的字段与语义，
      以及规则文件 `rules.json` 的形状。用户可手改，程序每轮重读。
  - id: ai-detector.presence.v1
    summary: >
      （v0.3 追加，**已实现** 2026-09-30）在场心跳：默认关；开了之后约每 15 秒把「此刻前台的程序 + 脱敏标题 + 是否离开」
      报给 nexus-core，只给页面画实时的人那条线。脱敏同上传。见「在场心跳」节。
      v1.2（2026-10-09）：缺省每 5 秒一拍，每拍追加 sentAt + spans（上一拍以来依次在过的窗口与各自的停留，串行、不重叠）。
  - id: ai-detector.agent-status-bridge.v1
    summary: >
      （v0.3 追加，**已实现** 2026-09-30）状态文件桥：默认关；指向一个本机状态文件（通用格式，见「状态文件桥」节，
      例如某个桌面状态守护进程写的），把里面各代理的状态变化报成 nexus-core 的代理运行 + 相位。
      只报相位与时刻，不报状态文件里的自由文本。

consumes:
  - id: nexus-core.activity.presence.v1
    contract: ../../nexus-core/module_docs/contract.md
    purpose: >
      POST /api/core/activity/presence 在场心跳（v2.4）。形状以本文件「在场心跳」节为准。
  - id: nexus-core.agents.phase.v1
    contract: ../../nexus-core/module_docs/contract.md
    purpose: >
      状态文件桥：POST /api/core/agents/start（带 phase/label/match）、/{runId}/phase、/{runId}/stop
      （后两条属 agents.v1 / agents.phase.v1，v2.4）。
  - id: nexus-core.activity.suggestions.v1
    contract: ../../nexus-core/module_docs/contract.md
    purpose: >
      POST /api/core/activity/suggestions 上传段 + 建议。**nexus-core 侧在兄弟切片里
      同步建设，接口形状以本文件「上传」节为准**（那边按这里写的请求体实现）。
      服务端防重键 `aw:<deviceId>:<startAt 归一化 UTC>`，所以本程序重发同一段是安全的。

  - id: detector.settings.v1
    contract: ../../../contracts/detector.settings.v1/contract.md
    purpose: >
      每轮 GET /api/core/detector/settings?deviceId= 拉网页上设的隐私 / 离开选项，有就整节替换本机配置的
      privacy / idle；null 或 404 用本机；其他失败这一轮不上传。

  - id: detector.rules.v1
    contract: ../../../contracts/detector.rules.v1/contract.md
    purpose: >
      有段要上传的每一轮 GET /api/core/detector/rules（设备令牌，只读）：服务端存过（version > 0，哪怕是空集）
      就只用它（停用的跳过、Go 编译不过的跳过并写日志）；没存过 / 404 / 拉不到用本机 rules.json。

  - id: nexus-core.views.tree.v1
    contract: ../../nexus-core/module_docs/contract.md
    purpose: >
      只在配了外部分类服务时读：拼出「分区 / 项目 / 任务」路径作为候选任务发给服务。
      规则分类不读树（规则里直接写 taskId）。

  - id: activity.classifier.v1
    contract: ../../../contracts/activity.classifier.v1/contract.md
    purpose: >
      可选的外部分类服务。规则没认出来的段才发过去；失败一律按「无建议」上传，不阻塞。

  - id: auth.gate.v1
    contract: ../../../contracts/auth.gate.v1/contract.md
    purpose: >
      所有对 cockpit 的请求带 `Authorization: Bearer <设备令牌>`。设备令牌是 auth.gate
      的小版本扩展（兄弟切片建设中）；**头的形状是定的**，本程序只负责原样带上。
```

外部依赖（不在本仓，不进上面的索引）：**ActivityWatch** 本地 REST 接口
`http://localhost:5600/api/0/`，只读，用到三处：

| 接口 | 用途 |
|---|---|
| `GET /buckets/` | 发现桶：`type` 为 `currentwindow`（窗口）、`afkstatus`（离开）、`web.tab.current`（浏览器扩展，可选）。**只认 `hostname` 等于本机主机名的桶**（ActivityWatch 可多设备同步，猜错就会把别的电脑的活动当成本机的上传）；对不上就报错，主机名改过的用配置 `windowBucket` / `afkBucket` 指定 |
| `GET /buckets/<id>/events?start=&end=` | 取时间段内的事件；服务端按「有重叠」筛并裁剪到区间，本程序本地再裁一遍 |

事件形状 `{id, timestamp(UTC ISO8601), duration(秒，浮点), data}`；窗口桶 `data={app,title}`，
离开桶 `data={status:"afk"|"not-afk"}`，浏览器桶 `data={url,title,incognito?,audible?}`。

## 上传（`ai-detector.upload.v1` · 规范性）

```
POST <cockpitUrl>/api/core/activity/suggestions
Authorization: Bearer <deviceToken>
Content-Type: application/json
```

```jsonc
{
  "deviceId": "dev_3f9a1c2b7d4e5a60",
  "segments": [
    { "startAt": "2026-09-26T11:05:00+08:00",   // 本机时区偏移，精确到秒
      "endAt":   "2026-09-26T12:07:00+08:00",
      "durationSeconds": 3600,                   // 整数；已扣离开时间，≤ endAt-startAt
      "app": "code",
      "title": "plot.gd — garden — Visual Studio Code",   // 已脱敏；app-only 类程序为 ""
      "suggestion": {
        "taskId": "t_a1",                         // 或 null
        "confidence": 0.9,                        // 0..1
        "reason": "规则 #1 命中",
        "classifier": "rules" },                  // "rules" | "service"；v1.3：规则只到项目时 taskId 为 null、多一个 "projectId"
      "idle": true }                              // v1.1 可选：只在 idle.idleSuggestions 开着、这段是「无操作但前台没换」时出现
  ]
}
```

- **v1.1 `idle`**：只有 `true` 时才带；普通段不带这个键（v2.5 之前的 nexus-core 会忽略它，照收）。
  带 `idle: true` 的段 `suggestion.confidence ≤ 0.3`，`reason` 以「无操作，可能在阅读」开头
  （老服务端不存 `idle`，人从 `reason` 也看得出来）。

- **`suggestion.needsAI`（nexus-core v2.34，`detector.rules.v1` v1.4）**：命中网页规则里 `mode: "ai"` 的规则时，建议是 `{taskId: null, confidence: 0, classifier: "rules", needsAI: true}`
  （没命中的建议不带这个键；先命中先赢，所以 ai 规则能拦住后面更宽的规则；在场心跳的 guess 同带 `needsAI: true`、不带目标）。只来自网页规则，本机 `rules.json` 不支持 `mode`。
  老服务端不会下发 ai 规则；老检测程序见到无目标的规则会跳过并写日志。
- **v1.3 `suggestion.projectId`**：命中的规则只到项目（`detector.rules.v1` v1.1，本机 `rules.json` 也能写）时，
  `suggestion` 是 `{taskId: null, projectId: "p_…", confidence, reason, classifier: "rules"}`；到任务的规则、没命中的段
  不带这个键（形状与 v1.2 相同）。v2.14 之前的 nexus-core 忽略它（这段没有任务建议，照收）。

- **每段都带 `suggestion` 对象**，认不出时 `taskId: null, confidence: 0`，形状不变。
- `durationSeconds` 是段内**在电脑前**的秒数（扣掉离开），`endAt - startAt` 是墙钟跨度，
  中间被吸收的短暂切换算在段里（见「合并」）。
- **幂等**：同一段每次重算出的 `startAt` 相同，重发只留一条（服务端防重）。
  重叠的窗口事件（记录器重启、数据恢复）在本机先裁掉重叠部分，否则起点会随重算位置漂移。
- **分批**：每次请求至多 200 段，上传请求单独 60 秒超时。分类服务在一轮里请求失败一次，
  这一轮剩下的批次就不再调用它（规则照用，没命中的按「分类服务不可用」上传）。
- **游标只在 2xx 之后前进**：一批被确认，游标挪到下一批第一段的开始（从段开始处重算得到同样的段）；
  全部确认才挪到本轮末尾。非 2xx / 网络错误 → 游标停在未确认那一批的开始，下一轮重算重发。
- **送达过的不再算**（v1.2）：游标因为别的段没收口而停着时，已经送达的活动记在状态文件的 `sent` 里，重算时先挖掉，见「按标签页分段」。
- 2xx 响应里的 `rejected`（服务端逐段拒收的段）**不重发**——游标照常前进；日志记拒收条数和第一条理由，
  不记标题。
- 重定向：只跟随同主机、同方法、不从 https 降到 http 的重定向（带着设备令牌，不能被转到别处；
  301/302 会把 POST 改成 GET，GET 的 2xx 不能被当成上传成功）。
- 上一轮失败后用户改了合并参数 G / M：重算的段起点可能不同，服务端防重对不上，日志里明确提示。
- 积压上限 `maxBacklogHours`（缺省 72）：离线太久，游标落后超过上限的部分丢弃并打日志。
  原始记录本来就留在 ActivityWatch 里，本程序不另存队列——ActivityWatch 就是队列。

## 隐私默认值（规范性，测试锁住）

1. **默认关**：`init` 写出的配置 `enabled=false`。关着时**零 HTTP 请求**（连本机
   ActivityWatch 都不读），日志写明「未开启，不上传」。
2. **暂停**：`paused=true`（或 `ai-detector pause`）同样零请求。关 / 暂停期间的活动
   **以后也不补传**：重新打开时游标直接跳到「现在」。
3. **本机脱敏，先脱敏再合并再上传**：每条窗口标题（以及浏览器扩展报的标签页标题、网址）读进来的第一步是
   **强制脱敏**（下节），然后按**隐私选项**（`detector.settings.v1` 的 `privacy` 节，逐项定义、缺省值、
   前后例子以那里为准）处理。缺省值组合 = v1.0 的全部行为：路径只留文件名、标题里的网址只留域名、
   邮箱 / 电话 / 6 位以上数字替换、聊天邮件密码管理器只留程序名、浏览器只留「域名 · 页面标题」且
   无痕 / 对不上标签页只留程序名。v1.1 新增的 `addresses`、`ips`、`usernames` 缺省也开着。
   **缺省值下的完整行为（v1.0 承诺，仍然成立）**：
     | 形状 | 变成 | 对应选项 |
     |---|---|---|
     | 任意 `scheme://` 网址（http、https、ftp、smb、ssh……） | 只留主机名（主机名是 IP 时再按 `ips` 换成 `[IP]`） | 总是 |
     | `file://…`、没有主机的网址 | `[路径]` | `paths: full` |
     | Windows 共享路径 `\\server\share\…` | `[路径]` | `paths: full` |
     | 没写 scheme 的 `域名/路径?查询` | 只留域名 | 总是 |
     | 本机绝对路径 `C:\Users\…\a.docx`、`/home/…/a.txt`、`~/a.txt`（前面紧挨的字符不是字母数字、`_`、`/` 即可，如「打开/home/…」「(/home/…)」；`/` 开头的至少一层目录） | 只留文件名 | `paths: full` |
     | 邮箱 | `[邮箱]` | `emails` |
     | 手机 / 电话号 | `[电话]` | `phones` |
     | 6 位以上数字串 | `[数字]` | `longNumbers` |
   - `appOnlyApps` 名单里的程序（`appOnly: true`）：`title` 一律为空串，只留程序名。
   - `browserApps` 名单里的程序：`title` = `域名 · 页面标题`（`browser: domain`；`full` 换成网址），取浏览器扩展桶里
     与这段时间重叠最多的标签页，且**窗口标题须以该标签页标题开头**才算对得上（浏览器窗口标题一般是
     「页面标题 - Google Chrome」；对不上多半是扩展没在无痕窗口里跑、重叠的是普通窗口的标签页）。
     无痕窗口（扩展报 `incognito:true`）、**没有对得上的标签页记录**（没装扩展、这段时间扩展没报、标签页标题为空
     或与窗口标题对不上）**一律只留程序名**，不管 `browser` 选什么——这时分不清是不是无痕。
4. 原始窗口事件不离开本机；只有「段」离开。
5. 规则分类（`rules.json`）匹配的是**隐私选项处理后、换代号之前**的标题（本机匹配，不离开本机）；
   发给分类服务的是和上传**完全相同**的标题（换过代号的就是代号）。

### 强制脱敏（规范性，关不掉）

两类场合都跑，**先于**一切别的处理：读进窗口标题 / 标签页标题 / 标签页网址的第一步；以及最后一道——
上传体、分类服务请求体（含候选任务路径）组装时每个字符串字段再过一遍（幂等）。本机留档（`raw` 与 `sent`）
与标题代号对照表里存的也都是强制脱敏之后的文字。

| 类别 | 认法（实现：`secrets.go`） | 换成 |
|---|---|---|
| 私钥 | `-----BEGIN … PRIVATE KEY-----` 到 `-----END … PRIVATE KEY-----` 或行尾 | `[已隐藏:私钥]` |
| 密钥 / 访问令牌 | gitleaks 默认规则的子集，改写为 Go 正则：AWS 访问密钥 ID（`AKIA`/`ASIA`/`ABIA`/`ACCA`/`A3T…` + 16 位）、GitHub（`ghp_`/`gho_`/`ghu_`/`ghs_`/`ghr_` + 36 位、`github_pat_` + 82 位）、GitLab `glpat-`、OpenAI / Anthropic / DeepSeek 等 `sk-`（`sk-proj-`/`sk-svcacct-`/`sk-admin-`/`sk-ant-api03-` 等，或含一段 ≥20 位无连字符字母数字的 `sk-…`）、Slack（`xox[abposr]-`、`xapp-`、`hooks.slack.com/…`）、Google（`AIza` + 35 位、`GOCSPX-`、`ya29.`）、Stripe（`sk_`/`rk_` + `live`/`test`/`prod`）、npm `npm_`、PyPI `pypi-AgEIcHlwaS5vcmc…`、Hugging Face `hf_`、JWT（`ey….ey….`）、`Bearer <≥16 位>`、网址里的 `用户:密码@`、通用 `关键词(access/auth/api/credential/creds/key/secret/token…) = / : 值`（值 8–150 位、同时有字母数字、香农熵 ≥ 3.5） | `[已隐藏:密钥]`（Bearer、key= 这类只盖值，留下前面的词） |
| 密码 | `password` / `passwd` / `pwd`（含前后缀，如 `db_password`）+ `=`/`:`/`:=`/`=>` + 值；`密码` / `口令` + `：`/`:`/`=`/`是`/`为` + 值。**值不看熵，一律盖** | 只盖值：`password=[已隐藏:密码]` |
| 银行卡号 | 13–19 位数字（组间可有空格 / `-`），首位 2–6（Visa、万事达、银联、运通、JCB、Discover 的发卡行前缀范围），且过 Luhn 校验。一串用空格分组的数字里，**任意连续几组**拼起来满足条件就只盖那几组 | `[已隐藏:银行卡]` |
| 身份证号 | 18 位（末位可为 `X`），GB 11643 校验位正确，且第 7–14 位像出生日期（18xx/19xx/20xx 年、01–12 月、01–31 日） | `[已隐藏:身份证]` |

- **配置文件、网页设置里都没有开关**。`ai-detector.json` 的 `privacy` / `idle` 节里出现不认识的键
  （例如 `secrets: false`、`mandatory: false`）一律忽略，并在日志与 `status` 里警告；网页设置的 schema
  里没有这些键，发了 `422`。**测试锁住**：带着这些键跑，密钥照样被盖。
- 唯一关法是改源码：`secrets.go` 顶部的 `mandatory*` 常量改成 `false` 后自己编译（README「自己构建」）。
  官方发布的程序全是 `true`。
- 取舍：宁可多盖。`Settings: Password: Reset` 这种标题里 `Reset` 也会被当成密码盖掉。
  已知不会误伤（测试锁住）：git 提交号、UUID、日期时间、Unix 时间戳、以 1 / 7 / 8 / 9 开头的长订单号、
  校验位不对的 18 位数字、`Hotkey: Ctrl+Shift+P`、`max tokens: 4096`。
- 为什么不直接引 gitleaks：它是整套扫描器（带 viper、zerolog 等几十个依赖），这个程序零第三方依赖、
  单文件分发；我们只需要其中十几条正则。挑出来的规则保留 gitleaks 的 MIT 许可声明（`secrets.go` 文件头）。

### 标题代号（`titles: "pseudonymize"`）

- 代号按「隐私选项处理后的标题」分配：没见过的标题拿下一个号，「窗口名1」「窗口名2」……；标题里还带着路径的
  （只可能在 `paths` 为 `half`/`off` 时）用「路径1」「路径2」……，两套号各自递增。
- **稳定**：对照表存本机 `pseudonyms.json`（0600），跨轮、跨天、跨重启同一条标题同一个代号；删掉这个文件
  代号从 1 重新编。对照表**从不上传**、不进留档的 `sent`；`ai-detector pseudonyms` 在本机查看。
- 对照表读不了（坏了）：这一轮不上传——重新编号会让旧代号指向新标题。
- 代号在合并之后换：合并键仍按真实标题算，换不换代号，段的切法完全一样。

## 离开判定（规范性，`detector.settings.v1` 的 `idle` 节）

窗口事件扣掉「离开」区间之前，离开区间先按下列选项缩减（缺省全关 = v1.0 行为）：

- `afkThresholdMinutes = N > 0`：短于 N 分钟的离开区间整段不算离开。
- `audibleAsPresent`：前台是 `browserApps` 里的程序时，离开区间与「`audible: true` 的浏览器标签页事件」重叠的部分不算离开。
- `focusAppsEnabled`：前台是 `focusApps` 里的程序时，每个离开区间的前 `focusMaxMinutes` 分钟不算离开。
- `idleSuggestions`：其余仍算离开、但这段时间前台窗口没换（窗口事件覆盖着它）的部分，**不丢**：
  单独做成「无操作碎片」，只和无操作碎片合并（规则同「合并」，键同普通碎片），**绝不并进普通段**
  （否则会被当成在电脑前的时间吸收进去）；收口、丢短段规则相同。上传时带 `idle: true`，
  规则 / 分类服务照常给建议，但把握夹到 ≤ 0.3，理由前加「无操作，可能在阅读」。
  无操作段与普通段可能在墙钟上相邻或被普通段的跨度覆盖——这是有意的，由人确认时判断。

## 合并（规范性）

输入：窗口事件裁到 `[游标, 现在]`，扣掉 `afk` 区间，脱敏后得到「碎片」（按开始时刻排序）。

- **键**：浏览器 = 程序 + 域名；app-only = 程序；其他 = 程序 + 标题归一化
  （小写、去掉开头的未读计数「(3) 」与未保存标记「● / *」；标题按 ` — ` / ` - ` / ` | `
  切开有 3 段及以上时去掉第一段——编辑器的「文件 — 项目 — 程序」形状，同项目换文件不拆段）。
- 从一个碎片开段；往后看，碎片开始时刻距本段**最后一个同键碎片的结束** ≤ `mergeGapMinutes`（G）
  就继续看，同键则延长本段；超过 G 就收段。中间夹着的异键碎片（短暂切出去）被吸收进本段。
- 段内在电脑前的秒数 < `minSegmentMinutes`（M）的段丢掉。
- 只上传**已收口**的段：`段结束 + G ≤ 现在`。没收口的段下轮从它的开始处重算。
- 全程用绝对时刻（`time.Time`），不按日切：跨午夜、跨夏令时都是一段。
- **短于 1 秒的碎片不参与合并**（v1.2）：每一段都从一个 ≥ 1 秒的碎片开始，碎片互不重叠，所以任何两段的
  `startAt`（精确到秒）一定不同——服务端按 `deviceId + startAt` 防重，撞了就会丢一段。

### 按标签页分段（upload.v1 v1.2 · 规范性）

一个终端窗口开很多标签页、每个标签页是一件事（一个 AI 代理会话、一个项目），标签页标题就是这件事的名字。
按上面的规则，20 分钟里在 5 个标签页之间来回切会并成**一段**、挂第一个标签页的标题，其余标签页的时间被吸收掉，
规则也匹配不上。所以对终端类程序改成**每个标签页各自成段**：

- **适用的碎片**（「标签页碎片」）：`segmentByTitle` 开着（缺省开），程序在 `segmentByTitleApps` 名单里
  （缺省内置终端名单，见「本机文件」），不在 `browserApps` 里，且**隐私选项处理后的标题非空**。
  `titles: "drop"`、app-only 名单里的程序标题为空 → 不适用，照旧只按程序合并。无操作碎片（`idle`）不适用，键与合并都照旧。
- **键** = 程序 + 标签页键。标签页键由**隐私选项处理后、换代号之前**的标题算出（和别的合并键一样，
  只在本机用、不上传，所以开着它不多暴露任何东西；`titles: "pseudonymize"` 时段的切法与 `keep` 完全一样）：
  1. 首尾去空白、连续空白压成一个空格；
  2. 去掉结尾的「` - 程序名`」（分隔符 ` - ` / ` — ` / ` – ` / ` | `；最后一节归一后 ≥ 3 个字符且是程序名的一部分，
     如 `org.gnome.Ptyxis` 的窗口标题结尾的 ` - Ptyxis`）；
  3. 标题是 shell 提示符形状「`用户@主机: 当前目录`」（脱敏后是「`[用户]@[主机]: …`」）时，键只取「`用户@主机:`」——
     没起名字的 shell 标签页换目录不拆段（同一台主机上的这类标签页算一件事）；这种标题不做第 4 步，只再小写；
  4. 去掉开头的未读计数「(3) 」和**开头连续的非字母、非数字字符**——状态符号、转圈动画
     （`✳ `、`⠋ `、`● `、`* `……）一直在变，不去掉的话同一个标签页会碎成很多键；
  5. 小写。
- **每个键一条独立的流**：只和同键的标签页碎片合并（间隔 ≤ G 接上，超过 G 收段）；
  `durationSeconds` **只算自己的碎片**——不吸收中间切出去的别的碎片，也不被别的段吸收
  （普通碎片的合并里看不见标签页碎片，那段时间相当于空着）。丢短段（M）、收口规则不变。
  例：A 5 分 → B 20 秒 → A 3 分 → C 4 分 → A 2 分：A 一段（墙钟 14 分 20 秒、`durationSeconds` 600）、
  C 一段（240），B 不足 M 丢掉。
- **段的墙钟跨度可以互相交叠**（A 的跨度盖着 C），`durationSeconds` 不重复计：同一秒只算在一段里。
  同设备交叠的段服务端照收（防重键只看 `startAt`；无操作段早就可以和普通段交叠），由人逐条确认。
- 段的标题仍取该段里停留最久的那条（处理后的）标题。
- **游标与「已送达的区间」**：一个标签页的段可能几个小时不收口（一直每隔几分钟回来一次），期间游标停在它的开始处，
  每轮从那里重算。这期间早已收口、送达的别的段不能每轮再发一遍（多调分类服务、多写留档），更不能在设置变了之后
  被换一种切法再算一次。所以状态文件记 `sent`：**游标之后已经确认送达（2xx）的段所占的时间区间**（段里每个碎片的起止，
  相接的并成一条）。每轮算碎片时先把这些区间挖掉（和扣离开时间一样），送达过的活动不会再进任何段——
  不管从哪重算、合并参数或设置变没变。游标越过的区间随即丢掉；没有交叠的流时游标总在已送达的段之后，`sent` 是空的。
  上传失败的那一轮什么都不记，下一轮重算出一模一样的段重发（幂等同前）。
- **升级后的第一轮按老切法**：老版本的状态文件没有 `sent`，而它的游标可能停在一个已经送达的段的开头
  （开着 `idleSuggestions`、无操作段和普通段交叠时）。所以状态文件里没有 `sentReady` 的那一轮不按标签页分段、短于 1 秒的碎片也照旧参与合并，
  把那样的段原样重算重发（服务端防重）并记进 `sent`；这一轮成功后写 `sentReady: true`，下一轮起按标签页分段。
- **缺省开的理由**：只影响内置名单里的终端程序；不多上传任何字段、键在本机算完就丢；
  对「一个标签页一件事」的用法是必需的，对别的用法最多是终端里短暂停留（不足 M）不再算进相邻的段。
  不想要：本机 `segmentByTitle: false` 或网页设置里关掉，回到 v1.1 的切法。
- **已知限制**：标题以别的方式一直在变的标签页（程序把进度写进标题的中间或结尾）每个标题是一个键，
  各自不足 M 就都被丢——v1.1 里也是如此（异键碎片只有在开头那个键回来时才被吸收）。
  给标签页起固定的名字，或把这个程序从 `segmentByTitleApps` 里拿掉。
  几个没起名字的 shell 标签页分不开（键都是「`用户@主机:`」），段的标题取其中停留最久的那条；`usernames` 开着（缺省）时
  提示符已被换成「`[用户]@[主机]:`」，所以 ssh 到不同主机的 shell 标签页也并在一起——键只能用脱敏后的标题算。

## 原始记录（upload.v1 v1.4 · 规范性，**已实现** 2026-10-24）

nexus-core v2.38「三级分类」要每个窗口块里有细到 1 秒的使用记录。段（上一节）只有 ≥ 3 分钟、跨窗口吸收过的合并结果，不够。所以另起一条流：

- **是什么**：「合并」之前的片段（`buildFragments` 的产物：已裁到游标与现在之间、已去掉离开与空闲、已做强制脱敏与隐私处理），
  **不跨窗口吸收**：只把同一合并键、首尾间隔 ≤ 1 秒的相邻片段接起来。时长 < 1 秒的丢掉。按标签页分段的程序，键同「按标签页分段」。
  同一台设备的原始记录**在墙钟上不重叠**。
- **标题**：与段完全相同的处理——强制脱敏、隐私选项、换代号（`titles: "pseudonymize"` 时上传的是代号）。**不多传任何东西。**
- **代号标记**：每条带 `titleIsPseudonym`（标题是不是代号），服务端据此决定能不能按新规则重算块名。
- **块名**：每条用服务端规则集里的第一级规则（`detector.rules.v1` v1.5 `kind: "block"`）匹配，规则匹配的标题与旧式规则相同
  （隐私处理后、换代号前）。第一条命中的给出 `block`；没命中给 `null`。本机 `rules.json` 不含第一级规则。
- **忽略**：「忽略并记住」只在服务端（v2.22）；检测程序不另做。
- **何时传**：`detector.settings.v1` v1.4 的 `records` 为 `true`；或为 `null` 且账号的三级分类开着（每轮随设置一起 `GET /api/core/activity/settings`，`tiers` 为 `true`；
  拿不到、404 = 不传）。为 `false` 不传。第一次 `POST` 回 `404` 就记下，这次运行内不再传（进程重启再试）。**缺省不传**：没打开三级分类的用户什么都不多上传。
- **怎么传**：`POST /api/core/activity/records`，每批 ≤ 500 条，形状见 nexus-core 契约「三级分类」节一；`startAt` / `endAt` 带偏移、到毫秒。
  游标独立于段的游标（`State.RecordsCursor`）：只在 2xx 后前进；`rejected` 写日志、不重传；片段收口（结束 + 1 秒 ≤ 现在）才传。
  与段的上传互不影响：一边失败不挡另一边。
- **本机留档**（`ai-detector.archive.v1`）：原始记录也进留档（同一个按天文件，每行 `kind: "record"`，只存实际发出的 `sent`），同样按 `archiveDays` 清理——「发出去的东西本机都查得到」的承诺不变。

## 键盘鼠标活动（upload.v1 v1.4 · 规范性，**已实现** 2026-10-24，仅 Linux GNOME）

- **默认关**。只有网页设置 `inputActivity` 为 `true` 才采集（`detector.settings.v1` v1.4）。
- **只有时间格**：每 10 秒一格，这一格里碰过键盘或鼠标（移动也算）= 有活动。**不记、不传任何按键内容、按键次数或鼠标位置。**
- **怎么知道有没有活动**：
  - Linux GNOME（Wayland 与 X11）：每 10 秒读一次 `org.gnome.Mutter.IdleMonitor` 的 `GetIdletime`（会话总线，`gdbus` 或等价调用），空闲 < 10 秒 = 这一格有活动。不需要额外权限。
  - 其他桌面 / 系统：本版不采集（日志写一次「此系统暂不支持键盘鼠标活动」）。以后可接 ActivityWatch 的 `aw-watcher-input`（只在 X11 有效）。
- **怎么传**：`POST /api/core/activity/input {deviceId, bins}`，`bins` 是有活动的格的起点（UNIX 秒，10 的倍数），每分钟传一次，失败的格留在内存里下次再传（至多保留 6 小时）。
  服务端 `404` → 这次运行内不再传。

## 本机留档（`ai-detector.archive.v1`，规范性）

「原始的 AI 抓的数据留档可查」：每次真的把段发出去（上传给 cockpit、发给分类服务），在本机追加一行 JSON 到
`<配置目录>/archive/YYYY-MM-DD.jsonl`（本机日期；目录 0700、文件 0600；只追加）。

```jsonc
{ "at": "2026-09-30T10:05:12+08:00",   // 发出去的时刻（本机时区）
  "to": "cockpit",                     // "cockpit" | "classifier"
  "ok": true,                          // 收到 2xx
  "result": "accepted=2 duplicates=0 rejected=0",   // 人读的一句话；失败时是错误
  "segments": [                        // ok=false 时省略（见下）
    { "startAt": "…", "endAt": "…", "durationSeconds": 3600, "app": "code",
      "raw":  "plot.gd — garden — Visual Studio Code",   // 本机原始标题：**只过了强制脱敏**
      "sent": "窗口名3",                                   // 实际发出去的标题
      "idle": false,
      "suggestion": { "taskId": "t_a1", "confidence": 0.9, "reason": "规则 #1 命中", "classifier": "rules" } } ],
  "tasks": 12 }                        // 仅 to=classifier：随请求发出的候选任务条数
```

- **成功才记全文**：失败的请求只记一行 `ok:false` + 错误 + 段数。失败的那批下一轮会**原样**重算重发
  （同一批段、同样的标题），成功时再记全文——这样离线几天也不会每 5 分钟把同一批几百段写一遍。
  「请求其实到了服务端、只是响应丢了」的情况，内容与随后成功那次相同，照样查得到。
- `raw` 是本机原始窗口标题（强制脱敏后），浏览器段也是窗口标题（不是扩展报的网址）。它比 ActivityWatch
  自己存的还少（强制脱敏过），但仍是隐私数据：**只在本机**，从不上传。
- **保留期** `archiveDays`（缺省 30，最小 1）：每轮开始时删掉文件名日期早于「今天 − archiveDays + 1」的文件。
- **磁盘上限估算**：一段一行至多约 2 KB（两份标题 + 建议）；段短于 `minSegmentMinutes`（缺省 3）就丢，
  一天至多 1440 / 3 = 480 个普通段，加同样多的无操作段、再加发分类服务的一份，最坏约 4 MB / 天、
  30 天约 120 MB；日常一天几十段，几十 KB。
- 留档写失败（磁盘满、权限）：日志报错，**不影响上传**（已经发出去的收不回来，不能因为记不下就重发）。
- `ai-detector archive [YYYY-MM-DD]` 打印某天（缺省今天）的留档；`ai-detector preview [N]` 取留档里最近 N 段
  （缺省 20）的 `raw`，按**当前**隐私选项重新处理，与当时的 `sent` 并排打印，改选项前先看效果；
  `ai-detector preview --app <程序> --title <标题>` 对一条样例标题试。预览只在本机终端输出，不联网
  （浏览器段在预览里没有扩展数据，按「对不上标签页」只留程序名）。

## 本机文件（`ai-detector.config.v1`）

目录 = Go `os.UserConfigDir()` + `/honeycomb/`：Windows `%APPDATA%`、macOS
`~/Library/Application Support`、Linux `$XDG_CONFIG_HOME` 或 `~/.config`；
环境变量 `AI_DETECTOR_HOME` 可整体覆盖（测试 / 多份配置用）。

| 文件 | 内容 |
|---|---|
| `ai-detector.json` | 配置（里面有设备令牌）。macOS / Linux 权限 0600；**Windows 上不另设 ACL**，靠 `%APPDATA%` 默认的「仅本用户」访问控制。字段见 README「配置参考」 |
| `ai-detector.lock` | `run` 常驻时持有；`once` 发现锁被别人拿着就拒绝，避免两个进程各自推进游标互相覆盖。**锁是系统的建议锁**（Unix `flock`、Windows `LockFileEx`），跟着持有者进程走，进程一退出（崩溃、断电、容器被杀）系统就收回——残留的文件从不挡人（2026-09-30 改：之前按「文件里的 pid 活没活着」判，容器里程序总是 pid 1，重启后旧文件的「pid 1」被当成活着的持有者，永远拒绝）。文件内容是持有者的 pid，只用于报错提示；文件不删 |
| `ai-detector.state.json` | 游标、`sent`（v1.3，游标之后已送达的区间，见「按标签页分段」）与上一轮结果，程序自己写，别手改 |
| `rules.json` | 规则分类，用户可编辑 |
| `pseudonyms.json` | 标题代号对照表（v1.1），0600，只在本机，见「标题代号」 |
| `archive/YYYY-MM-DD.jsonl` | 本机留档（v1.1），见「本机留档」 |
| `ai-detector.log` | `run` 模式的日志，超过 5 MB 启动时清空 |

配置文件 v1.1 新增（全部可省略，省略 = 缺省）：

| 字段 | 缺省 | 说明 |
|---|---|---|
| `privacy` | 见 `detector.settings.v1`「privacy 节」 | 与网页设置同形状（不带 `schemaVersion`）。网页上设过就以网页为准（整节替换） |
| `idle` | 见 `detector.settings.v1`「idle 节」 | 同上 |
| `archiveDays` | 30 | 本机留档保留天数，< 1 按 30 |
| `presence` | `false` | 在场心跳（v0.3），见「在场心跳」。网页设置 `presence` 非 null 时以网页为准 |
| `presenceSeconds` | 5（config.v1 v1.5；此前 15） | 心跳间隔，5–300，越界 / 没有这个键按 5；**大于 30 的实际按 30 秒发**（presence.v1 v1.2.1，值仍合法、配置文件不动，启动后记一次日志）。**老配置文件里写着的 `15` 不会自动改**：每拍带的是整段间隔里的停留，所以 15 秒一拍也不丢短的停留，只是页面晚一点看到；想跟到 5 秒把它改成 5 或删掉这一行 |
| （没有本机键）`autoTrack` | — | 「允许 AI 管理进行中的任务」只在网页设置里（`detector.settings.v1` v1.3）：服务端要读它，只写本机没有用 |
| `agentStatusFile` | `""` | 状态文件桥读的本机路径，空 = 关 |
| `agentStatusIgnore` | `[]` | `key` 前缀，命中的条目忽略 |

配置文件 v1.3 新增（可省略）：

| 字段 | 缺省 | 说明 |
|---|---|---|
| `segmentByTitle` | `true` | 终端类程序按标签页（程序 + 标题）各自成段，见「按标签页分段」。网页设置（`detector.settings.v1` v1.2）里有这个键时以网页为准 |
| `segmentByTitleApps` | `null` | 上一项的名单；`null` = 内置终端名单：GNOME Terminal、Ptyxis、GNOME Console、kitty、Alacritty、WezTerm、Konsole、xterm、Tilix、foot、Terminator、Xfce Terminal、Ghostty、macOS Terminal、iTerm2、Windows Terminal、cmd、PowerShell、Warp、Hyper、Tabby 等（以 `config.go` 的 `defaultTabApps` 为准，只增）。比较规则同 `appOnlyApps`。网页设置里是数组时以网页为准 |

`privacy.appOnlyApps: null` 时用顶层 `appOnlyApps`（`init` 写入内置默认名单；顶层也没有就用内置默认）。
`privacy` / `idle` 里出现不认识的键：忽略并警告（见「强制脱敏」）。枚举值写错、白名单正则编译不过：
这一轮报错不上传（同规则文件写坏），`status` 里看得到。

规则文件形状：

```jsonc
{ "rules": [
    { "app": "code|goland", "title": "garden", "taskId": "t_a1", "confidence": 0.9 },
    { "title": "blog", "projectId": "p_2" }      // config.v1 v1.4：只到项目；taskId 与 projectId 恰好写一个
] }
```

`app` / `title` 是正则（不分大小写），空 = 不限，至少写一个；`title` 匹配的是**脱敏后**的标题
（用户在待确认列表里看到的就是它）。按顺序第一条命中生效；`confidence` 缺省 0.9。

**config.v1 v1.2（追加）**：网页上（Cockpit「自动记录 → 分类规则」；多由 AI 助理起草，草稿在「待批准 → 分类规则草稿」由人应用）存过规则后，
以服务端为准，本机 `rules.json` 不再读；服务端从没存过、老 nexus-core、或拉不到时仍用本机文件（离线后备）。
服务端规则命中的 `reason` 是「网页规则 #N 命中」。规则来源变化时写一行日志。见 `contracts/detector.rules.v1`「四」。

## 平台差异（只有这两处）

- 配置目录：见上。
- 开机自启 `ai-detector autostart install|uninstall`：记录的是程序被启动时的路径，**不解析符号链接**
  （mise / asdf / brew 的链接升级后仍指向新版）；程序挪了位置要重新 `autostart install`。Windows 启动文件夹放一个
  `.vbs`（隐藏窗口启动）、macOS `~/Library/LaunchAgents/*.plist`、Linux
  `~/.config/autostart/*.desktop`。
- 系统权限（macOS「辅助功能」、GNOME Wayland 的扩展）是 ActivityWatch 的事，见 README。

## 在场心跳（`ai-detector.presence.v1` · 规范性，v0.3 追加）

```
POST <cockpitUrl>/api/core/activity/presence
Authorization: Bearer <deviceToken>
```

```jsonc
{ "deviceId": "dev_3f9a1c2b7d4e5a60", "app": "code",
  "title": "plot.gd — garden — Visual Studio Code",   // 已脱敏
  "afk": false }
```

- **默认关**：配置 `presence`（缺省 `false`）。只有 `enabled && !paused && presence` 时才发；关 / 暂停时零请求
  （同「隐私默认值」第 1、2 条）。只在 `run` 常驻模式下发，`once` 不发。
- 网页开关（`detector.settings.v1` v1.1 的 `presence`）：非 `null` 时以网页为准。开没开先按最近一次拉到的设置
  （同步一轮每 5 分钟拉一次）判断；**要发之前再拉一次设置**，用此刻的隐私选项脱敏，拉不到（404 以外的失败）这次就不发。
- 实现：`run` 里单独一个 goroutine，不等 5 分钟一轮的同步；脱敏调用与上传同一段代码（`buildFragments` + `sendTitles`，
  测试逐条比对心跳与上传出去的标题完全相同）。
- 节奏：`presenceSeconds`（缺省 15，取值 5–300，越界按缺省）。**v1.2：缺省改为 5。**
  **v1.2.1（2026-10-09）：实际间隔不超过 30 秒**（= 一拍往回带的 60 秒的一半）。`presenceSeconds` 写 31–300 仍然合法，
  只是按 30 秒发、常驻进程记一次日志：一拍只往回带 60 秒，间隔比它长，两拍之间多出来的停留没人报；取一半是为了
  丢一拍时下一拍还带得回来。请求的形状不变。
- 内容：ActivityWatch 窗口桶**最新一条**事件的 `app`/`title` + 离开桶最新状态。**脱敏规则与上传完全相同**
  （标题表、`appOnlyApps`、`browserApps` 须对得上标签页否则按 app-only），在本机做完再发；
  离开时 `app`、`title` 都发 `""`。
- **`guess`（presence.v1 v1.1，追加）**：网页设置 `autoTrack`（`detector.settings.v1` v1.3）为 `true`、人没离开时，
  对当前窗口跑**与上传同一个规则匹配函数**（匹配的是隐私选项处理后、换代号前的标题与程序名，同上传），命中就在心跳里加
  `"guess": {"taskId": "t_a1", "confidence": 0.9, "classifier": "rules"}`（只到项目的规则是 `"projectId"`）；
  **没命中、`autoTrack` 关着、离开时都没有这个键**（请求体与 v1.0 逐字节相同）。规则与上传同源（网页存过用网页的，否则本机
  `rules.json`），心跳这边每 60 秒重拉一次；拉不到 / 本机规则写坏 → 这次不带 `guess`，心跳照发。
  **隐私**：猜测在本机算，发出去的只有目标 id 与把握；`app` / `title` 仍是同一条脱敏路径出来的那份，一个字符不多。
  老 nexus-core 忽略这个键。
- **`sentAt` + `spans`（presence.v1 v1.2，追加）**：每拍带上一拍以来人依次在过的窗口，而不只是「此刻这一个」——
  每 3 秒切一次窗口的人，中间那些短的停留不再丢。

  ```jsonc
  { "deviceId": "dev_…", "app": "ptyxis", "title": "✳ garden", "afk": false,      // 顶层仍是此刻 = 最后一段
    "sentAt": "2026-10-09T02:00:05Z",                 // 本机发这一拍的时刻（本机的钟，UTC，RFC 3339）
    "spans": [ { "app": "code",   "title": "plot.gd — garden", "from": "2026-10-09T02:00:00Z",     "seconds": 2.4 },
               { "app": "ptyxis", "title": "✳ garden",         "from": "2026-10-09T02:00:02.4Z",   "seconds": 2.6,
                 "guess": { "projectId": "p_1", "confidence": 0.9, "classifier": "rules" } } ],
    "truncated": true }                               // 只在这一拍被截断过时才有
  ```

  - **取哪一段时间**：从上一次**成功**发出的那一拍覆盖到的时刻起、到此刻；没有上一拍（刚启动）或隔得太久时只往回
    **60 秒**。所以一拍没发出去，下一拍会把那一段带上——仍然**不重试、不排队**，只是这一拍看得远一点；服务端把
    已经记过的部分裁掉，同一秒不会记两遍。
  - **串行**：段来自 ActivityWatch 窗口桶的事件，按时间排、互不重叠（记录器重叠的事件按上传同一段代码裁开），
    **离开的时间已扣掉**（按 `idle` 节的四个选项，同上传；无操作碎片不算在内）。旧 → 新；人没离开时最后一段就是当前窗口、
    一直到此刻，顶层的 `app` / `title` / `guess` 取自它。
  - **太短的不单独成段**：短于 0.5 秒的停留丢掉（标题刚变时记录器写的 0 秒事件之类；最后一段再短也留）；同一个窗口被
    这样的闪现隔开时并回一段。`seconds` 精确到毫秒。
  - **上限**：一拍至多 **12** 段；超了留当前窗口 + 其余里最长的 11 段（仍按时间排），并带 `"truncated": true`。
  - **脱敏**：每一段的 `app` / `title` 走与顶层、与上传**同一条路径**（`buildFragments` + `sendTitles`）；测试比对
    最后一段与顶层、与上传出去的逐字相同。每段的 `guess` 是同一个规则匹配函数对那一段的结果（`autoTrack` 开着才可能有）。
  - **没有段时**（这段时间一直离开）`sentAt` / `spans` 两个键都不带，请求体与 v1.1 相同。离开的那一拍顶层
    `app` / `title` 仍发 `""`，`spans` 是离开之前的那几段。
  - **时钟**：`sentAt` 与各段的 `from` 是本机的钟；服务端只拿 `sentAt` 与自己收到的时刻的差把各段平移过去，
    本机的钟不准也无妨（nexus-core v2.17「串行的注意力时间线」节）。
  - **隐私**：多离开设备的是「上一拍以来的那几个窗口（已脱敏）与各自的秒数」，不再只是此刻这一个；别的一个字不多。
    每拍之前仍重拉一次网页设置，用此刻的隐私选项。

- 不带时间：服务端按收到的时刻算。**失败就丢**：不重试、不排队、不补发——心跳只描述「现在」，
  补发一条过去的「现在」没有意义。日志只记失败分类，不记标题。
  （v1.2 补注：顶层仍如此；`spans` 带的是「上一次成功以来」的停留，见上——没发出去的请求本身依旧丢掉。）
- 服务端只留最近 2 小时、不进导出（nexus-core v2.4「在场心跳」节）；想留成记录的仍走上面的「上传」→ 人确认。

## 健康报告与拉起 ActivityWatch（`ai-detector.health.v1` · 规范性，v0.4 追加）

对应 nexus-core v2.27。只在 `run` 里：在场心跳的 goroutine 每次尝试之后把最新的 AW 状态交给健康报告（自己另有一个 goroutine 去发），不拖慢心跳与同步。

- **报告**：`PUT /api/core/detector/health?deviceId=`（带设备令牌），体 `{awState, autoStart?, autoReason?, restart?}`。`awState`：ActivityWatch 接口连不上 = `unreachable`；
  连得上但最近一分钟没有窗口记录 = `no_window`；配置 `paused` / 没 `enabled` = `paused` / `disabled`；否则 `ok`（心跳没开、或这一拍说不准——比如拉网页设置失败——时，健康报告自己探一下本机接口有没有回应，报 `ok` / `unreachable`；自动拉起不看这个兜底的结果）。
  状态变了立刻报（上一次发送失败后例外：按 15 秒退避），否则每 15 秒一次；有重启结果要回报时下一次就报。观察超过 60 秒没更新（心跳线程没在观察了，比如本机配置读不了）就**停止报告**，让面板显示离线，并记一行日志。**报告失败只记一次日志（一段连续失败只记一次），按 15 秒退避，绝不阻塞、不影响心跳与同步**；回报不出去的重启结果留 5 分钟后丢弃（服务端的请求 5 分钟就作废）；
  老服务端答 404 → 本进程不再试，记一行。体里没有任何自由文本。`ai-detector status` 打印最近一次报出去的 `awState`。
- **独立线程**：健康服务器卡住不影响心跳的节拍。状态没变时也每 15 秒报一次（面板最多等 75 秒，要赶得上取 nonce）。
- **按钮拉起**：响应里的 `restartNonce` 与上次处理的不同时：ActivityWatch 连得上 → 结果 `already_running`；否则用**本机**命令拉起。
  **先把 nonce 记进状态文件再动手**，记不下来就不拉：结果 `failed`、原因 `state_unwritable`；检测程序重启后不重放。30 秒限频内到的 nonce **不回 failed**：先放着不处理，限频一过（健康线程每秒查一次，不必等下一次从服务端取）就处理，但被挡超过 60 秒（按墙钟算，挂起期间也走）就作废、记成已处理，限频过了再处理。
  **按钮在检测程序暂停 / 没开同步时也能用**（仓主定：这是人明确点的动作，它只检测并重启 ActivityWatch）；自动拉起在 `paused` / `disabled` 时仍然从不动。
  结果在下一次健康报告里回报：`started` / `already_running` / `failed`（带 `reason`）/ `unsupported`（没有可运行的命令）。
- **`started` = ActivityWatch 的接口确实起来了**：拉起后在不阻塞心跳与同步的后台最多探测 20 秒；接口通了 → `started`，进程以非 0 退出 → `failed`/`exited_early`（退出码 0 如 macOS 的 `open` 继续等），20 秒内没通 → `failed`/`not_up`。
  失败原因枚举 `reason`：`not_found`（找不到程序）、`spawn_error`（其他启动错误）、`exited_early`、`not_up`、`no_display`（Linux 且没有 `DISPLAY` 也没有 `WAYLAND_DISPLAY`：拉起前就判定，不拉）、`state_unwritable`。
- **本机诊断（不上服务端）**：被拉起进程的 stdout / stderr 写到 `<检测程序目录>/aw-start.log`（0600，每次拉起前把上一份挪成 `aw-start.log.1` 再重建，进程根本没拉起来（找不到程序等）就原样放回，不挤掉上一次有用的日志；绝不接检测程序自己的标准输入输出）。
  每次尝试都往检测程序的日志里记一行，并在状态文件 `health.lastStart` 里存一条记录：时间、触发（`auto` / `button`）、解析出的命令、结果、原因、错误串、探测窗口内进程退出的退出码。
  `ai-detector status` 用中文打印这条记录、`aw-start.log` 的路径和最后 20 行（`not_found` / `spawn_error` / `no_display` / `state_unwritable` 没有拉起进程，不贴日志——那是更早一次的），以及按原因给的「可以试试」。**错误串和日志内容绝不发给服务端**（测试断言 PUT 体里没有）。
- **命令只来自本机**（`ai-detector.config.v1` 追加 `awStartCommand`：argv 数组，不经 shell）。没写就按系统缺省：Windows `%LOCALAPPDATA%\Programs\ActivityWatch\aw-qt.exe`（要存在）、
  macOS `open -a ActivityWatch`、Linux 在 PATH 里找 `aw-qt`；都没有 = `unsupported`。以脱离本进程的方式拉起（Linux/macOS 新会话，Windows 脱离控制台与进程组），不继承标准输入输出。
- **安全底线（测试锁住）**：服务端发来的任何东西都不是命令，也不拼进命令；它只给一个不透明 nonce（形状 `[A-Za-z0-9_-]{1,64}`，不合的整个不理），程序原样回报。
  `awStartCommand`、`awAutoStart` 只认本机配置文件；`detector.settings.v1` 不收这两个键（网页设置里带它们仍是未知键，不改变任何行为）。
- **自动拉起**（`ai-detector.config.v1` 追加 `awAutoStart`，布尔，缺省 `true`，只认本机配置）：与按钮是**同一条启动路径**——同样的命令解析、同样的脱离式拉起、**共用**「两次拉起至少隔 30 秒，不管 nonce 换了几个、也不管是按钮还是自动」。
  条件：连续两次心跳尝试都是 `unreachable` 才拉（一次抖动不拉）；`paused` / `disabled` 从不拉；没有可运行的命令 → 不尝试、记一行日志（之后不再记，直到 ActivityWatch 连续稳定 60 秒清零）。
  连续自动拉起 3 次仍没把 ActivityWatch 拉回来 → 记一行并停手，直到 ActivityWatch 连续连得上 60 秒（或进程重启）；面板上的按钮在停手期间照样可用（仍受 30 秒限制）。
  **滚动 24 小时内最多自动拉起 20 次**，超过就 `autoStart: "gave_up"` 到窗口空出来（或进程重启）；按钮不受影响。
  「已自动拉起几次 / 已停手」要等 ActivityWatch **连续连得上 60 秒**才清零——一闪一灭不算恢复；paused / disabled / 状态说不准的时候这段计时也断开。
  “没把它拉回来”以上面的接口探测为准（`not_up` / `exited_early` 等都算失败，不是「进程拉起来了」就算数）。
  最近一次自动动作的结果随健康报告上去：`autoStart` ∈ `off`（配置关了）/ `idle`（没有拉过，或上一次自动拉起失败但还没到停手——失败时 `autoReason` 带着原因）/ `started`（接口确实起来了）/ `gave_up` / `unsupported`；失败时 `autoReason` 带同一套原因枚举（`no_display` 时不拉，3 次尝试后同样停手），再加 `daily_cap`（滚动 24 小时 20 次上限，此时 `autoStart: gave_up`）。
- **边界**：按钮和自动拉起都只在检测程序自己活着（在用户的桌面会话里运行）时有效，救不了已经死掉的检测程序——那是 `ai-detector autostart install` 的事；重启后 ActivityWatch 自己开机自启才是根治。

### 启动日志上传（`ai-detector.config.v1` 追加 `awLogUpload` · 规范性，v0.4 追加）

对应 nexus-core v2.28。**这是上面「体里没有任何自由文本」的唯一例外，而且默认关、只由用户在本机打开。**

- **开关**：`awLogUpload`（布尔，缺省 `false`），**只认本机配置文件** `ai-detector.json`（用户手改；`ai-detector status` 会打印它的当前值）。服务端、网页设置（`detector.settings.v1` 不收这个键）、
  MCP 都改不了它。每轮配置重读，改了稍后自动生效，不用重启检测程序。
- **每份健康报告都带 `logUpload`（布尔）**：服务端据此知道开关此刻的状态；变化（开 ↔ 关）立刻报，不等 15 秒。
- **开着时**，报告还带 `startLog`：`aw-start.log` 的**脱敏尾巴**。只在**内容比上一次成功送出的有变化**时带（没变就不再发，但 `logUpload: true` 每次都报）；开关关了再打开会重新送一次。
- **硬上限**：最多 **40 行**、总共 **4096 字节**、每行 **300 字符**（超字节从最老的一行开始整行丢，不截断单行）。只读文件最后 32 KiB。
- **脱敏（发出前在本机做；规则有单测；尽力而为，不是保证）**：策略是**整行盖掉**，不去猜凭据的写法。
  - 含这些词（不分大小写）的整行换成固定占位 `[整行已隐藏：可能含凭据]`（行首的时间戳保留）：`password` / `passwd` / `pwd` / `passphrase` / `token` / `secret` / `credential` / `api key`（`api-key`、`api_key`）/ `authorization` / `bearer` / `private key` / `cookie` / `session id`；
    单独的 `key` 只认 `key=` / `key:` / `--key` / `-key` 的写法。这样一行以 `:` 或 `=` 结尾（值在下一行）时，**下一行也整行盖掉**。
  - 命令行里的短选项 `-p <值>` / `-S <值>`（`mysql -p x`、`sudo -S x`）：整行盖掉，尽力而为，认不全。
  - 其余的行：家目录换成 `~`；网址里 `://` 到最后一个 `@`（在下一个 `/` 或空白之前）的 userinfo 盖掉；沿用「强制脱敏」的全部规则（已知密钥格式、银行卡、身份证……）；
    ≥ 24 字符的十六进制串、字母数字混合的长串盖掉；操作系统用户名（不分大小写的子串，非 ASCII 也行）在任何位置换成 `<user>`——短于 3 字符、或 `root` / `user` / `admin` 这类满篇都是的名字不按用户名替换（家目录照换）；
    控制 / 格式 / 私用区字符（含 ANSI 转义、零宽、双向控制）去掉。
  - **文件从中间读起时**（只读最后 32 KiB），第一个换行之前的半截行整段丢掉（否则 `password=` 后被切开的值会成为一整行）。
  - **拿不准就不发**：读不到家目录或用户名、脱敏后仍含家目录 / 用户名子串、文件读不了、没有内容。
  - **已知盖不住的**：全角 / 形近字 / 变形拼写的关键词、值在关键词前一行、既没有关键词也没有固定形状的口令、没有数字的 24 位以上纯字母串。
  - 补充规则：被整行盖掉的行、超长行（> 4000 字节，关键词可能在没读到的部分）都会让**下一行**也被盖；空行不改变这个状态；从文件中间读起丢掉半截行后，第一整行也盖；`key` / `auth` / `pass` / `login` 只认后面紧跟 `=` 或 `:` 的写法；用户名按不分大小写的子串替换（非 ASCII 也行）；空白类字符（tab、不间断空格、行分隔符）变成普通空格，其余只保留 `unicode.IsPrint` 的字符；长串先于用户名替换盖掉；`scrubSecrets` 认出已知格式密钥的行也整行盖（网址 userinfo 除外，只盖 userinfo）。
  - 用户打开开关后应当在面板的「查看启动日志」里看一眼实际上传的文字。
- **兼容老服务端**：`PUT /detector/health` 的体是严格的，不认 `logUpload` / `startLog` 的老服务端会回 422。检测程序遇到带新字段的报告被 422、或 413（老服务端先量 1 KiB 的体积，日志一长就超）时，**去掉新字段立即重发**，一小时内不再带它们（本机日志记一行）；
  **一小时后再试一次**（服务端可能升级了），仍被拒就再退回去；老检测程序对新服务端不受影响（新字段都可选，不带 = 按「关」，服务端删掉已存的日志）。
- 关掉开关：下一份报告 `logUpload: false` 且不带日志，服务端**删除**这台设备存着的日志。

## 状态文件桥（`ai-detector.agent-status-bridge.v1` · 规范性，v0.3 追加）

给**没有钩子**的代理（或已经有一个桌面状态守护进程在看着它们的用户）用：本程序定期读一个本机 JSON 文件，
把里面各代理的状态变化报成 nexus-core 的代理运行与相位。**本程序不猜代理状态**——怎么从各代理的日志 / 状态里
认出「在干活 / 等授权」是写这个文件的那一方的事，不在本契约里。

### 文件格式（通用，谁都可以写）

```jsonc
{ "updated_at": 1790000000,            // 写文件那一刻，Unix 秒
  "agents": [
    { "key": "codex:7f3a",             // 必填，1–128 字符，在这个文件里唯一、在代理这次会话里不变
      "label": "garden",               // 选填：显示名（如工作目录名）
      "state": "working",              // working | waiting_input | waiting_permission | complete | idle | error
      "detail": "…" } ] }              // 选填，自由文本——**本程序不读、不上传**
```

- `state` 映射：`working`→`working`，`waiting_input`→`waiting_input`，`waiting_permission`→`waiting_permission`，
  `complete`/`idle`→`idle`，`error`→`error`；其他值 → 这一条本轮跳过（不产生转入）。
- 格式不对（不是对象、`updated_at` 不是数、`agents` 不是数组）→ 当作「文件过期」处理。单条缺 `key`/`state` → 跳过那一条。

### 行为

- **默认关**：配置 `agentStatusFile`（缺省 `""` = 关）填本机路径才开。同样只在 `enabled && !paused` 且 `run`
  常驻模式下工作；关 / 暂停时不读文件、零请求。
- 约每 3 秒读一次。**文件过期**（读不到、解析不了、`updated_at` 早于现在 30 秒以上）→ 这一轮**什么都不报**：
  不编转入、不 stop。在跑的运行留给服务端的遗忘超时去收（守护进程停了 ≠ 代理停了，本程序分不清）。
- `agentStatusIgnore`（字符串数组，缺省 `[]`）：`key` 以其中任一前缀开头的条目整个忽略。用来**避免重复上报**
  ——例如已经装了 `tools/agent-hooks` 的 Claude Code 钩子，就把 Claude 那一类的前缀填进来，否则同一个会话会有两条泳道。
- 新鲜文件里**第一次看到**某个 `key` → `agents/start`：`agent`、`tool` 都取 `key` 第一个 `:` 之前的部分，
  须在内置白名单里（`claude`、`codex`、`hermes`、`gemini`、`opencode`、`aider`、`cursor`；只增），否则一律报 `"agent"`
  ——格式对不代表不是隐私（`secret_project:1` 也合格式）；
  `clientKey` = SHA-256(`deviceId` + `key`) 前 32 位十六进制（丢了响应重试不会多开一条运行；原始 `key` 不上传）；`phase` 为映射后的相位，`label` 为脱敏后的 `label`（按上传的标题
  脱敏规则，截到 64 码点；空则不发），`match` 同 `label`（不足 3 码点不发）。不挂任务（落收件箱）。
- 映射后的相位**变了** → `agents/{runId}/phase`：`at` = 本程序发现变化的时刻（本机时钟，最多晚一个轮询间隔），
  **不发 `detail`**；只在从 `waiting_input`/`waiting_permission` 转入 `working` 时带 `reply: true`（等人的状态解除，
  通常是人答了）。从 `idle`/`error` 转回 `working` **不带**——可能是人说了话，也可能是自动重试、定时任务，
  文件格式里没有能分清的信号，宁可少一根连线也不编一根。
- 新鲜文件里某个 `key` **不见了** → `agents/{runId}/stop`：最后状态是 `error` 报 `failed`，否则报 `done`。
- `key → runId` 存进 `ai-detector.state.json`，重启后接着用。`phase`/`stop` 回 404 或 `applied:false, reason:"closed"`
  （服务端已按超时收掉）→ 忘掉这个映射，下次看到这个 `key` 当作第一次看到（同一 `clientKey` 的旧运行已关，会开新运行）。
- 网络失败：本轮不重试，映射与「上次报过的相位」都不前进；那条观测**连同原始 `at`、`reply`** 记进状态文件的待发队列
  （每个 `key` 至多留最近 20 条），下一轮原样重发——`(at, phase)` 相同，服务端按 `duplicate` 去重，`reply` 不会记两次。
  之后新发现的变化另起一条排在后面。
- 实现：`run` 里单独一个 goroutine。一轮里碰到网络失败后，这一轮剩下的请求都不再发（观测照样排进队列）；
  `phase`/`stop` 回 4xx（404、401、403、408、429 以外）表示请求本身不合格，丢掉那一条。
  开新运行时要给 `label` 脱敏，才拉一次网页设置（拉不到这一轮不开新运行）。
- **离开本机的只有**：`key` 的前缀（合规的代理种类名，作 agent/tool 名）、`clientKey`（哈希）、脱敏后的 `label`、相位、时刻、结束状态。`key` 的其余部分、
  `detail`、文件路径都不上传。

## 编号代号（`ai-detector.config.v1` 追加 `privacy.numberedAliases` · 规范性，v0.5 追加）

- 配置 `privacy.numberedAliases`：字符串数组，列出哪些类型在本该遮盖时改用编号代号。可选值 `ips`、`emails`、`users`、`hosts`、`domains`。缺省 `["ips", "emails", "users", "hosts"]`；`[]` 等于全部照旧遮盖。只对已经开着遮盖的类型生效（例如 `privacy.ips: false` 时 IP 原样，不编号）；`domains` 例外：网站域名本来不遮，列上它才换代号。
- 代号写法（按类型各自从 1 编号，同一个原值永远同一个代号）：
  - IP：`127.0.0.0/8`、`::1` 写 `本机IP<n>`；`10/8`、`172.16/12`、`192.168/16`、`169.254/16`、`fc00::/7`、`fe80::/10` 写 `局域网IP<n>`；`100.64.0.0/10` 写 `组网IP<n>`；其余写 `公网IP<n>`。四类各自编号。
  - 邮箱 `邮箱<n>`；终端提示符里的用户名 `用户<n>`、主机名 `主机<n>`；网站域名 `网站<n>`（网址、`域名/路径` 里的主机部分，端口保留）。
- 对照表：配置目录里的 `aliases.json`，`{类型: {原值: 代号}}`，只在本机，不上传。读不了（坏了）就报错、不上传，同标题代号（删掉它会从 1 重新编号）。
- 预览命令同时列出本次用到的代号与原值，方便人写规则时对照。
- 电话、住址、长数字、路径不编号，照旧遮盖。

## 红绿灯（`ai-detector.agent-lights.v1` · 规范性，v0.5 追加）

检测程序自己看本机各个命令行 AI 的状态：给本机的红绿灯显示用，并替没有钩子的 AI 上报蜂巢。与 `tools/agent-hooks` 的钩子同时工作。

- 配置 `agentLights`（布尔，缺省 `true`）：开着时约每秒看一次，写显示文件；关着时不读任何 AI 的文件、不写显示文件。同样只在 `run` 常驻模式下工作。
- 配置 `agentLightsReport`（字符串数组，缺省 `["hermes"]`，可选值 `claude`、`codex`、`hermes`）：哪几类由红绿灯上报蜂巢。不在里面的只显示不上报（它们有钩子）。未知值报错。
- 看哪里（只读，不改这些文件）：
  - Claude Code：`~/.claude/sessions/*.json`，每个文件一个会话；`pid` 不在了算出错；`waitingFor` 含 permission 算等批权限；`status` 为 busy / running / active 算干活；waiting / idle / done / complete / completed 算闲着。
  - Codex：`~/.codex` 下的状态与日志库，只看最近 12 小时内更新过的最近一个对话；有待批准标记且其后没有完成标记算等批权限；15 秒内有动静算干活；否则闲着。
  - Hermes：`~/.hermes/gateway_state.json`（显示名 `Hermes`）与 `~/.hermes/profiles/<名>/gateway_state.json`（显示名 `Hermes <名>`）；网关 `pid` 不在了的配置**不显示、不上报**；`active_agents > 0` 算干活；网关状态正常算闲着；其余算出错。
  - 读不到、格式不对的跳过，不报错。
- 显示文件：`~/.agent-traffic-light/agents.json`，格式同「状态文件桥」的文件格式（`updated_at` + `agents[{key, label, state, detail}]`），先写临时文件再改名。显示文件只在本机，不上传。
- 上报：在 `agentLightsReport` 里的那几类，按「状态文件桥」同样的规则开运行、报相位、结束（`key` 用 `<类>:<会话或配置名>`，`label` 照常脱敏）。同一个 `key` 不会同时被状态文件桥和红绿灯各报一遍：红绿灯开着时，状态文件桥跳过 `agentLightsReport` 里的那几类。
- 离开本机的只有：类名、`clientKey`（哈希）、脱敏后的显示名、相位、时刻、结束状态。`detail`、文件路径、会话内容都不上传。
- Codex 的实现取舍：读 `~/.codex/sessions` 下最近 12 小时内改过的那份会话记录（JSONL，只看事件类型，不读内容），不读数据库。

## 记录 `folder` 与桌宠桥接（v0.6 追加，规范在契约里）

- 上传记录追加 `folder`（upload v1.5）：`contracts/onboarding.v1`「二·2」。
- 桌宠桥接（配置 `pet`、PetEvent、http / dsh-pet 两种美术实现）：`contracts/desktop.pet.v1`「一」「二」。

## 信息源体检（`ai-detector.source-health.v1` · 规范性，v0.6 追加，对应 nexus-core v2.47）

- 在健康报告里追加可选字段 `sourceIssues`：问题编码数组（枚举，无自由文本），`[]` = 全好。**不新增端点**；沿用健康报告的设备令牌与节奏。
- 体检在健康线程里做（不碰心跳与同步），至多每 5 分钟一次，只读 ActivityWatch（桶列表 + 近 30 分钟事件，只认本机主机名的桶）；检测程序暂停 / 没开同步时不体检、也不带该字段。体检结果变了立刻随下一次报告带上，否则每次报告都带最近一次的结果。
- 编码（只增）：`aw_down`（连不上 ActivityWatch，此时只报它）、`window_missing`（没有窗口桶，或近 30 分钟没有窗口事件）、`window_wayland`（同上，且 Linux 的 `XDG_SESSION_TYPE=wayland`，需要支持 Wayland 的记录器）、`afk_missing`（没有 afkstatus 桶）、
  `web_extension_missing`（近 30 分钟见过浏览器窗口、但 `web.tab.current` 桶没有近 30 分钟事件）、`titles_pseudonymized`（`privacy.titles` 为 `pseudonymize`）、`terminal_title_no_path`（近 30 分钟见过终端窗口、标题都不含 `/` `~` `\`）。
- 老服务端不认 `sourceIssues`（422）：去掉字段立即重发，一小时内不再带，之后再试一次。
- 怎么修的文字与链接在网页（`hive.stage.v1`「信息源体检」），不在这里、也不随报告上传。

## 变更记录

| 日期 | 变更 |
|---|---|
| 2026-11-08 | source-health.v1（追加）：仓主 2026-11-08「信息源体检」。健康报告追加可选 `sourceIssues`（编码数组），检测程序每 5 分钟读 ActivityWatch 判断窗口 / 离开 / 浏览器扩展 / 标题代号 / 终端标题是否齐全；老服务端 422 即退回。其余键、节奏不变 |
| 2026-10-24 | upload.v1 v1.4（追加）：仓主批准三级分类（nexus-core v2.38）：另传 ≥ 1 秒、不跨窗口吸收的原始记录（`POST activity/records`，带按第一级规则算出的 `block`，脱敏同段，独立游标，`records` 设置控制）；键盘鼠标活动（默认关，GNOME 读空闲时间，只传有活动的 10 秒格）。段的上传与形状不变 |
| 2026-10-12 | health.v1 追加、config.v1 追加 `awLogUpload`（仓主：记录丢了 80 分钟，要让 AI 助理能读真实的启动日志排查，但必须是本机开关）：缺省关；开着时健康报告带 `logUpload` 与脱敏后的 `aw-start.log` 末尾（≤ 40 行 / 4096 字节 / 每行 300 字符，变了才发），强制脱敏、拿不准不发；老服务端 422 时去掉新字段重发并不再带。对应 nexus-core v2.28。 |
| 2026-10-12 | health.v1 追加（第三轮评审后）：被限频挡住的 nonce 按墙钟超过 60 秒就作废（笔记本挂起恢复后不拉）；`autoReason` 追加 `daily_cap`（nexus-core 严格枚举同步追加，`restart.reason` 不收）；拉起进程失败不再挤掉上一次的 `aw-start.log`。
| 2026-10-12 | health.v1 追加（第二轮评审后）：说不准时健康报告自己探接口；观察过期（60 秒）不再续报；失败退避 15 秒、结果 5 分钟丢弃；限频内的 nonce 限频一过就处理；自动拉起滚动 24 小时至多 20 次；稳定计时在 paused / disabled / 说不准时断开；`status` 对没拉起进程的失败不贴旧日志。
| 2026-10-12 | health.v1 追加（评审后）：健康报告独立线程、15 秒一报；先记 nonce 再拉；冷却取动手时刻的时钟；限频内的 nonce 留着不答 failed；按钮在暂停 / 没开同步时可用；`started` 以拉起后 20 秒内接口真的起来为准；失败原因枚举 `reason` / `autoReason`；本机 `aw-start.log` + `health.lastStart` + `status` 打印。
| 2026-10-12 | health.v1 首版、config.v1 追加 `awStartCommand` / `awAutoStart`（均只认本机配置，不进网页设置）：检测程序向 nexus-core v2.27 报告自己与 ActivityWatch 的状态；网页「重启」经不透明 nonce 让它用本机命令拉起 ActivityWatch；ActivityWatch 连续两次连不上时自动拉起（30 秒限频、连拉 3 次不成功停手）。服务端数据不进命令 |
| 2026-10-09 | presence.v1 v1.2.1（修订，PR #87 审核）：`presenceSeconds` 大于 30 时实际按 30 秒发（值仍合法，记一次日志）。v1.2 起每拍只往回带 60 秒的停留，而配置允许到 300 秒一拍——那样大部分停留没人报。请求的形状、配置文件的键都不变 |
| 2026-10-09 | presence.v1 v1.2、config.v1 v1.5（追加）：仓主 2026-10-09「每 5 秒汇报一次，每次汇报里带各个窗口的停留时间」「人的注意力只能串行」。`presenceSeconds` 缺省 15 → 5（越界同样按 5；已写进配置文件的值不动）；心跳追加 `sentAt` + `spans [{app, title, from, seconds, guess?}]`：上一次成功的那一拍以来（至多往回 60 秒）人依次在过的窗口，串行、不重叠、离开已扣、短于 0.5 秒的不成段、至多 12 段（超了带 `truncated`）；脱敏与规则匹配同顶层同一条路径。顶层四个键含义不变，没有段时请求体与 v1.1 相同；老 nexus-core 忽略新键。对应 nexus-core v2.17 |
| 2026-10-08 | upload.v1 v1.3、presence.v1 v1.1、config.v1 v1.4（追加）：仓主 2026-10-08「我的操作自动替代进行中计时」。规则可以只到项目（`projectId`，上传 `suggestion.projectId`）；网页设置 `autoTrack` 打开时在场心跳带规则对当前窗口的猜测 `guess`（同一个匹配函数，本机算，只发目标 id 与把握）。`autoTrack` 关着时两条请求体与此前逐字节相同。**取代条目**：本文件开头「它从不写事实：人在界面上确认了，才由 nexus-core 写 `session.completed`」仍然成立于本程序（它只上传建议）；但设备打开 `autoTrack` 后，nexus-core 会把规则把握 ≥ 0.9 的段直接记成事实（nexus-core v2.14） |
| 2026-10-02 | upload.v1 v1.2、config.v1 v1.3（追加）：仓主 2026-10-02：终端类程序**按标签页分段**（程序 + 归一化标题各自一条流，`durationSeconds` 只算自己的碎片，段的墙钟跨度可交叠）；新配置 `segmentByTitle`（缺省开）/ `segmentByTitleApps`（缺省内置终端名单），网页设置 `detector.settings.v1` v1.2 可改；短于 1 秒的碎片不参与合并（保证 `startAt` 按秒唯一）；状态文件增 `sent`（游标之后已送达的区间，重算时挖掉，不重发也不重复计）。上传形状不变；关掉 `segmentByTitle` = v1.1 的切法 |
| 2026-09-30 | 实现在场心跳与状态文件桥（状态改为已实现）；在场心跳可由网页设置 `presence`（`detector.settings.v1` v1.1）开关；`agentStatusIgnore` 缺省维持 `[]`。单实例锁改为系统建议锁（修容器里 pid 1 重启后永远拒绝），`ai-detector.lock` 的对外语义（`once` 在 `run` 跑着时拒绝）不变 |
| 2026-09-30 | config.v1 v1.2（追加）：分类规则可以存在 nexus-core（`detector.rules.v1`），每轮拉；服务端存过就以它为准，本机 `rules.json` 变成没存过 / 拉不到时的后备。上传形状不变 |
| 2026-09-30 | v0.3 追加（契约先行）：`ai-detector.presence.v1` 在场心跳、`ai-detector.agent-status-bridge.v1` 状态文件桥；都默认关，新增配置 `presence`/`presenceSeconds`/`agentStatusFile`/`agentStatusIgnore`。上传、脱敏、游标的既有承诺一条不改 |
| 2026-09-30 | upload.v1 v1.1、config.v1 v1.1、archive.v1：仓主 2026-09-30：强制脱敏（密码、密钥、私钥、银行卡、身份证，写死在程序里）；隐私做成可单独勾选的选项（`detector.settings.v1`，缺省 = v1.0 行为，另加地址 / IP / 用户名默认开）；标题代号；离开判定四项；段增可选 `idle`；本机留档与 `archive` / `preview` / `pseudonyms` 命令；每轮从 nexus-core 拉网页设置。在场心跳、状态文件桥里的「脱敏」同样指强制脱敏 + 隐私选项 |

- **2026-12-22 更正（追加）**：config.v1 v1.2 上文说的「Cockpit「自动记录 → 分类规则」」「「待批准 → 分类规则草稿」」两处页面已退役：网页上存规则的入口暂时没有，规则草稿由人在蜂巢页右上角「AI 决策」批准；检测设置在蜂巢页右上角「设置」→「活动检测」。
