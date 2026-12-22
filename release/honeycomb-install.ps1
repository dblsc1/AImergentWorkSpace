# HoneyComb 一键安装（Windows）。只需要 Docker Desktop，不需要源码、不需要 Python。
#
#   irm https://github.com/dblsc1/AImergentWorkSpace/releases/download/__TAG__/honeycomb-install.ps1 -OutFile honeycomb-install.ps1
#   powershell -ExecutionPolicy Bypass -File .\honeycomb-install.ps1
#
# 本文件带 UTF-8 BOM：Windows PowerShell 5.1 读无 BOM 的文件会按系统代码页（GBK）解，
# 中文全变乱码。别用编辑器"顺手"去掉它。
#
# 与 honeycomb-install.sh 做同样的事：放下本版 compose；第一次装生成 .env（随机口令，
# 打印一次）；再次运行保留 .env 与数据、只换镜像（升级）；拉镜像、起服务。
#
# 环境变量（都可不设）：HONEYCOMB_DIR（缺省 .\honeycomb）、HONEYCOMB_BIND（缺省 127.0.0.1:8800）、
# HONEYCOMB_ADMIN_BIND（管理端口，缺省 127.0.0.1:8831；本机已有容器占着就依次 8832、8833……，定下后写进 .env）
$ErrorActionPreference = 'Stop'

$Tag = '__TAG__'
$Repo = 'https://github.com/dblsc1/AImergentWorkSpace'
$Dir = if ($env:HONEYCOMB_DIR) { $env:HONEYCOMB_DIR } else { Join-Path (Get-Location) 'honeycomb' }
$Bind = if ($env:HONEYCOMB_BIND) { $env:HONEYCOMB_BIND } else { '127.0.0.1:8800' }

function Die($msg) { Write-Host "[错误] $msg" -ForegroundColor Red; exit 1 }

# 跑 docker 这类原生命令：输出（含 stderr）收成文本返回，退出码照常看 $LASTEXITCODE。
# ⚠️ 必须临时把 ErrorActionPreference 放回 Continue：Windows PowerShell 5.1 里，
# 原生命令写到 stderr 的东西一经 2>&1 / *> 重定向就变成 ErrorRecord，在 'Stop' 下
# 直接当终止错误抛出——而 docker 的正常进度本来就走 stderr，于是一拉镜像就崩
# （Codex 审核 v0.2.1 指出；PowerShell/PowerShell#4002）。PowerShell 7 不受影响。
function Invoke-Native([scriptblock]$Cmd) {
  $old = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  try { return (& $Cmd 2>&1 | ForEach-Object { "$_" }) }
  finally { $ErrorActionPreference = $old }
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
  Die '没找到 docker。先装 Docker Desktop：https://docs.docker.com/desktop/install/windows-install/'
}
$null = Invoke-Native { docker compose version }; if ($LASTEXITCODE -ne 0) { Die '没找到 docker compose（v2）。更新 Docker Desktop。' }
$null = Invoke-Native { docker info }; if ($LASTEXITCODE -ne 0) { Die 'docker 在，但连不上。Docker Desktop 启动了吗？' }

New-Item -ItemType Directory -Force -Path (Join-Path $Dir 'extra') | Out-Null
Push-Location $Dir
try {

if ($env:HONEYCOMB_ASSETS) {
  Copy-Item (Join-Path $env:HONEYCOMB_ASSETS 'docker-compose.yml') 'docker-compose.yml'
} else {
  Invoke-WebRequest -UseBasicParsing "$Repo/releases/download/$Tag/docker-compose.yml" -OutFile 'docker-compose.yml'
}

# 宠物素材下载器（pets-download 服务挂 ./pets-download；素材本身不在 Release 里，由它起来后下）。
New-Item -ItemType Directory -Force -Path 'pets-download' | Out-Null
foreach ($f in 'assets-download.js', 'download-server.js', 'manifest-stills.json', 'manifest.json', 'mood-map.json') {
  if ($env:HONEYCOMB_ASSETS) { Copy-Item (Join-Path $env:HONEYCOMB_ASSETS "pets-$f") "pets-download/$f" }
  else { Invoke-WebRequest -UseBasicParsing "$Repo/releases/download/$Tag/pets-$f" -OutFile "pets-download/$f" }
}

function Rand {  # 32 位十六进制；这种写法 PowerShell 5.1 与 7 都有
  $b = New-Object byte[] 16
  [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
  -join ($b | ForEach-Object { '{0:x2}' -f $_ })
}

# compose 项目名 = 容器、网络、数据卷的前缀。以前写死 honeycomb：同一台机器在第二个
# 目录再装一份，会把第一份的 web / auth 重建成第二份的口令和端口、两份共用一份数据
# （Windows 验收实测）。第一次装时挑一个本机没人用的名字，写进 .env。
# 查询失败必须停下：Invoke-Native 把 stderr 也收成字符串，不查退出码的话报错文本会被当成
# 「有人用」，名字一路往后加个没完。
function Test-ProjectTaken([string]$Name) {
  $c = Invoke-Native { docker ps -aq --filter "label=com.docker.compose.project=$Name" }
  if ($LASTEXITCODE -ne 0) { Die '查不了 docker 容器列表。' }
  $v = Invoke-Native { docker volume ls -q --filter "label=com.docker.compose.project=$Name" }
  if ($LASTEXITCODE -ne 0) { Die '查不了 docker 数据卷列表。' }
  return [bool](($c | Where-Object { $_ }) -or ($v | Where-Object { $_ }))
}

$fresh = $false
if (-not (Test-Path '.env')) {
  $fresh = $true
  $project = $env:HONEYCOMB_PROJECT
  if (-not $project) {
    $project = 'honeycomb'; $n = 1
    while (Test-ProjectTaken $project) { $n++; $project = "honeycomb-$n" }
  }
  $pw = Rand
  # UTF-8 无 BOM：compose 读 .env 时 BOM 会粘在第一个变量名上
  $lines = @(
    '# HoneyComb 配置。改完 docker compose up -d 生效。',
    '# 登录口令（共享口令：一个口令、一份数据）。要多人各用各的，见 README「多个账号」。',
    "HONEYCOMB_PASSWORD=$pw",
    '# 签登录会话用，别外传；换掉它 = 所有人重新登录。',
    "AUTH_SECRET=$(Rand)",
    '# 只本机能访问。要放到局域网改成 0.0.0.0:8800，但先在前面加 TLS（见 README）。',
    "HONEYCOMB_BIND=$Bind",
    'HONEYCOMB_TZ=Asia/Shanghai',
    '# 内置 AI 聊天（可选，缺省关）：主路径是用你自己的 AI CLI（见 README「把你的 CLI 接到 HoneyComb」）。',
    '# 想要页面里自带的聊天：取消下面两行注释、填好下面的模型密钥（缺省 DeepSeek；换模型见 README），再 docker compose up -d。',
    '# COMPOSE_PROFILES=agent',
    '# AGENT_UPSTREAM=agent:8030',
    'AGENT_API_KEY=',
    '# compose 项目名（容器、数据卷的前缀）。别改：改了等于换成一份新的空数据。',
    "HONEYCOMB_PROJECT=$project"
  )
  [System.IO.File]::WriteAllText((Join-Path (Get-Location) '.env'), ($lines -join "`n") + "`n", (New-Object System.Text.UTF8Encoding($false)))
  # 里面是口令和会话密钥：只给当前用户（同 Linux 版的 umask 077）。装在共享目录时
  # 别人读不到。非 Windows 上跑 pwsh 时没有 icacls，用 chmod。
  if ($IsWindows -or $env:OS -eq 'Windows_NT') {
    icacls .env /inheritance:r /grant:r "${env:USERNAME}:(F)" | Out-Null
  } else {
    chmod 600 .env
  }
} elseif (-not (Select-String -Path '.env' -Pattern '^HONEYCOMB_PROJECT=' -Quiet)) {
  # v0.2.6 之前装的 .env 没有项目名，compose 一直用的是缺省值（或当时环境变量里的）。
  # 升级时补写进去，以后不再靠缺省值，免得本机再来一份旧安装时撞名（Windows 验收）。
  $project = if ($env:HONEYCOMB_PROJECT) { $env:HONEYCOMB_PROJECT } else { 'honeycomb' }
  $old = [System.IO.File]::ReadAllText((Join-Path (Get-Location) '.env'))
  $add = "# compose 项目名（容器、数据卷的前缀）。别改：改了等于换成一份新的空数据。`nHONEYCOMB_PROJECT=$project`n"
  if ($old -and -not $old.EndsWith("`n")) { $add = "`n" + $add }
  [System.IO.File]::AppendAllText((Join-Path (Get-Location) '.env'), $add, (New-Object System.Text.UTF8Encoding($false)))
}
# 管理端口（gateway.v1 第十三节）：.env 里没有就定一个写进去——第一次装，或从没有管理端口的版本升级。
# 没指定时从 8831 起找一个本机容器还没占的：同一台机器的另一份 HoneyComb 多半占着 8831，撞了网关起不来，整站打不开。
if (-not (Select-String -Path '.env' -Pattern '^HONEYCOMB_ADMIN_BIND=' -Quiet)) {
  $adminBind = $env:HONEYCOMB_ADMIN_BIND
  if (-not $adminBind) {
    $used = (Invoke-Native { docker ps --format '{{.Ports}}' }) -join "`n"
    if ($LASTEXITCODE -ne 0) { Die '查不了 docker 容器列表。' }
    $p = 8831
    while ($used -match ":${p}->") { $p++ }
    $adminBind = "127.0.0.1:$p"
  }
  $old = [System.IO.File]::ReadAllText((Join-Path (Get-Location) '.env'))
  $add = "# 管理端口（管理员的 /admin/ 页）。只本机能访问。`nHONEYCOMB_ADMIN_BIND=$adminBind`n"
  if ($old -and -not $old.EndsWith("`n")) { $add = "`n" + $add }
  [System.IO.File]::AppendAllText((Join-Path (Get-Location) '.env'), $add, (New-Object System.Text.UTF8Encoding($false)))
}
# v0.4 起内置聊天缺省关（compose profile agent + AGENT_UPSTREAM）。升级时：
#  1. .env 里一行提到 COMPOSE_PROFILES 的都没有（注释掉的、写空的也算提到——那是用户的决定），
#     而且填过模型密钥 / 端点：补上开关两行，聊天照旧；
#  2. 聊天没开着：停掉并删掉这个项目里旧版留下的 agent 容器（compose 对不在 profile 里的服务不管，留着它会一直跑）。
if (-not $fresh) {
  function Test-EnvSet([string]$Name) {   # .env 里是否有非空值（去掉回车、引号、空白后）
    $m = Select-String -Path '.env' -Pattern "^$Name=(.*)$" | Select-Object -Last 1
    return [bool]($m -and (($m.Matches[0].Groups[1].Value -replace "[\s`"']", '') -ne ''))
  }
  # 已经把 AGENT_UPSTREAM 指到自己的聊天后端的：不替他起内置的那个
  if (-not (Select-String -Path '.env' -Pattern 'COMPOSE_PROFILES' -Quiet) -and -not (Test-EnvSet 'AGENT_UPSTREAM') -and
      ((Test-EnvSet 'AGENT_API_KEY') -or (Test-EnvSet 'AGENT_BASE_URL'))) {
    $old = [System.IO.File]::ReadAllText((Join-Path (Get-Location) '.env'))
    $add = "# 内置 AI 聊天（v0.4 起缺省关）：你之前填过模型密钥，所以升级时给你开着。`n# 要关掉：把下面两行都注释掉（行首加 #），再 docker compose up -d；脚本以后不会再动它们。`nCOMPOSE_PROFILES=agent`nAGENT_UPSTREAM=agent:8030`n"
    if ($old -and -not $old.EndsWith("`n")) { $add = "`n" + $add }
    [System.IO.File]::AppendAllText((Join-Path (Get-Location) '.env'), $add, (New-Object System.Text.UTF8Encoding($false)))
  }
  $pm = Select-String -Path '.env' -Pattern '^COMPOSE_PROFILES=(.*)$' | Select-Object -Last 1
  $profiles = if ($pm) { ($pm.Matches[0].Groups[1].Value -replace "[\s`"']", '').Split(',') } else { @() }
  if ($profiles -notcontains 'agent') { $null = Invoke-Native { docker compose --profile agent rm -sf agent } }
}

if ($fresh) { Write-Host '拉镜像（第一次要几分钟）……' } else { Write-Host '拉新版镜像……' }
# compose 的 -q 压不住逐层进度（走 stderr），整段收起来，出错才打印
if (-not $env:HONEYCOMB_NO_PULL) {
  $pull = Invoke-Native { docker compose pull -q }
  if ($LASTEXITCODE -ne 0) { $pull | Write-Host; Die '拉镜像失败，检查网络。' }
}
$log = Invoke-Native { docker compose up -d --wait --wait-timeout 300 }
if ($LASTEXITCODE -ne 0) { $log | Write-Host; Invoke-Native { docker compose ps } | Write-Host; Die "没起来。看日志：cd $Dir; docker compose logs" }

# 宠物素材：主栈起好后单独起（不等、失败不算安装失败）。HONEYCOMB_ASSETS（CI）下不起，免得 CI 真去下素材。
if (-not $env:HONEYCOMB_ASSETS) {
  $null = Invoke-Native { docker compose --profile pets up -d pets-download }
  if ($LASTEXITCODE -ne 0) { Write-Host "宠物素材没能开始下载（不影响使用），之后可手动：cd $Dir; docker compose --profile pets up -d pets-download" }
}

# 升级时以 .env 里的为准（可能改过端口）
$m = Select-String -Path '.env' -Pattern '^HONEYCOMB_BIND=(.+)$' | Select-Object -Last 1
if ($m) { $Bind = $m.Matches[0].Groups[1].Value }
$port = $Bind.Split(':')[-1]
Write-Host ''
Write-Host "[完成] HoneyComb $Tag 已经跑起来了：http://127.0.0.1:$port/"
if ($fresh) {
  Write-Host "   登录口令：$pw"
  Write-Host "   （也存在 $Dir\.env 里。演示数据、多个账号、升级与卸载见 README。）"
} else {
  Write-Host '   沿用原来的 .env 和数据（这次是升级）。'
}
Write-Host "   停：cd $Dir; docker compose down"
} finally { Pop-Location }
