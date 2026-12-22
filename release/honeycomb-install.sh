#!/usr/bin/env sh
# HoneyComb 一键安装（Linux / macOS）。只需要 Docker，不需要源码、不需要 Python。
#
#   curl -fsSL https://github.com/dblsc1/AImergentWorkSpace/releases/download/__TAG__/honeycomb-install.sh | sh
#
# 做的事：
#   1. 检查 docker 与 docker compose；
#   2. 在 ./honeycomb（或 $HONEYCOMB_DIR）放下本版的 docker-compose.yml；
#   3. 第一次装：生成 .env，随机登录口令与会话密钥（口令打印一次，也存在 .env 里）；
#      再次运行：保留 .env 与数据，只换成本版镜像——也就是升级；
#   4. 拉镜像、起服务、等它健康，告诉你打开哪个地址。
#
# 环境变量（都可不设）：
#   HONEYCOMB_DIR     安装目录，缺省 ./honeycomb
#   HONEYCOMB_BIND    监听地址，缺省 127.0.0.1:8800（只本机能访问，这是故意的）
#   HONEYCOMB_ADMIN_BIND 管理端口的监听地址。缺省 127.0.0.1:8831；本机已有容器占着就依次 8832、8833……
#                     （第一次装或从没有管理端口的版本升级时定下，写进 .env，以后沿用）
#   HONEYCOMB_PROJECT compose 项目名。缺省：第一份叫 honeycomb，本机已有同名的就依次
#                     honeycomb-2、honeycomb-3……（第一次装时定下，写进 .env，升级沿用）
set -eu

# 整个脚本包在 main 里、最后一行才调用：`curl | sh` 半路断网时，没下载完的脚本
# 连 main 都没定义完，什么也不会执行，不会留下半装的状态。
main() {

  TAG=__TAG__
  REPO=https://github.com/dblsc1/AImergentWorkSpace
  DIR=${HONEYCOMB_DIR:-./honeycomb}
  BIND=${HONEYCOMB_BIND:-127.0.0.1:8800}

  say() { printf '%s\n' "$*"; }
  die() { printf '❌ %s\n' "$*" >&2; exit 1; }

  command -v docker >/dev/null 2>&1 || die "没找到 docker。先装 Docker：https://docs.docker.com/get-docker/"
  docker compose version >/dev/null 2>&1 || die "没找到 docker compose（v2）。装新版 Docker Desktop 或 docker-compose-plugin。"
  docker info >/dev/null 2>&1 || die "docker 在，但连不上（没启动？当前用户没权限？试试 sudo，或把自己加进 docker 组）。"

  mkdir -p "$DIR/extra"
  cd "$DIR"

  # 取本版的 compose。HONEYCOMB_ASSETS 指向本地目录时从那里拷（CI 用，发布前验证）。
  if [ -n "${HONEYCOMB_ASSETS:-}" ]; then
    cp "$HONEYCOMB_ASSETS/docker-compose.yml" docker-compose.yml
  elif command -v curl >/dev/null 2>&1; then
    curl -fsSL "$REPO/releases/download/$TAG/docker-compose.yml" -o docker-compose.yml
  else
    wget -qO docker-compose.yml "$REPO/releases/download/$TAG/docker-compose.yml"
  fi

  # 宠物素材下载器（pets-download 服务挂 ./pets-download；素材本身不在 Release 里，由它起来后下）。
  mkdir -p pets-download
  for f in assets-download.js download-server.js manifest-stills.json manifest.json mood-map.json; do
    if [ -n "${HONEYCOMB_ASSETS:-}" ]; then cp "$HONEYCOMB_ASSETS/pets-$f" "pets-download/$f"
    elif command -v curl >/dev/null 2>&1; then curl -fsSL "$REPO/releases/download/$TAG/pets-$f" -o "pets-download/$f"
    else wget -qO "pets-download/$f" "$REPO/releases/download/$TAG/pets-$f"; fi
  done

  rand() {  # 32 位十六进制，不依赖 openssl
    od -An -N16 -tx1 /dev/urandom | tr -d ' \n'
  }

  # compose 项目名 = 容器、网络、数据卷的前缀。以前写死 honeycomb：同一台机器在第二个
  # 目录再装一份，会把第一份的 web / auth 重建成第二份的口令和端口、两份共用一份数据
  # （Windows 验收实测）。第一次装时挑一个本机没人用的名字，写进 .env。
  # 查询失败必须停下，不能当成「没人用」：那样会把别人的项目名写进 .env，等于又接管一次。
  taken() {
    c=$(docker ps -aq --filter "label=com.docker.compose.project=$1") || die "查不了 docker 容器列表。"
    v=$(docker volume ls -q --filter "label=com.docker.compose.project=$1") || die "查不了 docker 数据卷列表。"
    [ -n "$c$v" ]
  }

  fresh=0
  if [ ! -f .env ]; then
    fresh=1
    project=${HONEYCOMB_PROJECT:-}
    if [ -z "$project" ]; then
      project=honeycomb; n=1
      while taken "$project"; do n=$((n + 1)); project="honeycomb-$n"; done
    fi
    pw=$(rand)
    umask 077
    cat > .env <<EOF
# HoneyComb 配置。改完 docker compose up -d 生效。
# 登录口令（共享口令：一个口令、一份数据）。要多人各用各的，见 README「多个账号」。
HONEYCOMB_PASSWORD=$pw
# 签登录会话用，别外传；换掉它 = 所有人重新登录。
AUTH_SECRET=$(rand)
# 只本机能访问。要放到局域网改成 0.0.0.0:8800，但先在前面加 TLS（见 README）。
HONEYCOMB_BIND=$BIND
HONEYCOMB_TZ=Asia/Shanghai
# 内置 AI 聊天（可选，缺省关）：主路径是用你自己的 AI CLI（见 README「把你的 CLI 接到 HoneyComb」）。
# 想要页面里自带的聊天：取消下面两行注释、填好下面的模型密钥（缺省 DeepSeek；换模型见 README），再 docker compose up -d。
# COMPOSE_PROFILES=agent
# AGENT_UPSTREAM=agent:8030
AGENT_API_KEY=
# compose 项目名（容器、数据卷的前缀）。别改：改了等于换成一份新的空数据。
HONEYCOMB_PROJECT=$project
EOF
  elif ! grep -q '^HONEYCOMB_PROJECT=' .env; then
    # v0.2.6 之前装的 .env 没有项目名，compose 一直用的是缺省值（或当时环境变量里的）。
    # 升级时补写进去，以后不再靠缺省值，免得本机再来一份旧安装时撞名（Windows 验收）。
    [ -z "$(tail -c1 .env)" ] || echo >> .env
    printf '%s\n' '# compose 项目名（容器、数据卷的前缀）。别改：改了等于换成一份新的空数据。' \
      "HONEYCOMB_PROJECT=${HONEYCOMB_PROJECT:-honeycomb}" >> .env
  fi
  # 管理端口（gateway.v1 第十三节）：.env 里没有就定一个写进去——第一次装，或从没有管理端口的版本升级。
  # 没指定时从 8831 起找一个本机容器还没占的：同一台机器的另一份 HoneyComb 多半占着 8831，撞了网关起不来，整站打不开。
  if ! grep -q '^HONEYCOMB_ADMIN_BIND=' .env; then
    admin_bind=${HONEYCOMB_ADMIN_BIND:-}
    if [ -z "$admin_bind" ]; then
      used=$(docker ps --format '{{.Ports}}') || die "查不了 docker 容器列表。"
      p=8831
      while printf '%s\n' "$used" | grep -q ":$p->"; do p=$((p + 1)); done
      admin_bind=127.0.0.1:$p
    fi
    [ -z "$(tail -c1 .env)" ] || echo >> .env
    printf '%s\n' '# 管理端口（管理员的 /admin/ 页）。只本机能访问。' "HONEYCOMB_ADMIN_BIND=$admin_bind" >> .env
  fi
  # v0.4 起内置聊天缺省关（compose profile agent + AGENT_UPSTREAM）。升级时：
  #  1. .env 里一行提到 COMPOSE_PROFILES 的都没有（注释掉的、写空的也算提到——那是用户的决定），
  #     而且填过模型密钥 / 端点：补上开关两行，聊天照旧；
  #  2. 聊天没开着：停掉并删掉这个项目里旧版留下的 agent 容器（compose 对不在 profile 里的服务不管，留着它会一直跑）。
  if [ "$fresh" = 0 ]; then
    set_in_env() {  # 变量名：.env 里是否有非空值（去掉回车、引号、空白后）
      [ -n "$(sed -n "s/^$1=//p" .env | tail -1 | tr -d "\r\"' \t")" ]
    }
    # 已经把 AGENT_UPSTREAM 指到自己的聊天后端的：不替他起内置的那个
    if ! grep -q 'COMPOSE_PROFILES' .env && ! set_in_env AGENT_UPSTREAM \
       && { set_in_env AGENT_API_KEY || set_in_env AGENT_BASE_URL; }; then
      [ -z "$(tail -c1 .env)" ] || echo >> .env
      printf '%s\n' '# 内置 AI 聊天（v0.4 起缺省关）：你之前填过模型密钥，所以升级时给你开着。' \
        '# 要关掉：把下面两行都注释掉（行首加 #），再 docker compose up -d；脚本以后不会再动它们。' \
        'COMPOSE_PROFILES=agent' 'AGENT_UPSTREAM=agent:8030' >> .env
    fi
    case ",$(sed -n 's/^COMPOSE_PROFILES=//p' .env | tail -1 | tr -d '\r \t'|tr -d "\"'")," in
      *,agent,*) ;;
      *) docker compose --profile agent rm -sf agent >/dev/null 2>&1 || true ;;
    esac
  fi

  if [ "$fresh" = 1 ]; then say "拉镜像（第一次要几分钟）……"; else say "拉新版镜像……"; fi
  # compose 的 -q 压不住逐层进度（走 stderr），整段收进日志，出错才打印
  if [ -z "${HONEYCOMB_NO_PULL:-}" ]; then
    docker compose pull -q >.pull.log 2>&1 || { cat .pull.log; die "拉镜像失败，检查网络。"; }
  fi
  docker compose up -d --wait --wait-timeout 300 >.up.log 2>&1 || {
    cat .up.log; docker compose ps
    die "没起来。看日志：cd $DIR && docker compose logs"
  }

  # 宠物素材：主栈起好后单独起（不等、失败不算安装失败）。HONEYCOMB_ASSETS（CI）下不起，免得 CI 真去下素材。
  if [ -z "${HONEYCOMB_ASSETS:-}" ]; then
    docker compose --profile pets up -d pets-download >.pets.log 2>&1 || say "宠物素材没能开始下载（不影响使用），之后可手动：cd $DIR && docker compose --profile pets up -d pets-download"
  fi

  # 升级时以 .env 里的为准（可能改过端口）
  BIND=$(sed -n 's/^HONEYCOMB_BIND=//p' .env | tail -1); BIND=${BIND:-127.0.0.1:8800}
  port=${BIND##*:}
  say ""
  say "✅ HoneyComb $TAG 已经跑起来了：http://127.0.0.1:$port/"
  if [ "$fresh" = 1 ]; then
    say "   登录口令：$pw"
    say "   （也存在 $DIR/.env 里。演示数据、多个账号、升级与卸载见 README。）"
  else
    say "   沿用原来的 .env 和数据（这次是升级）。"
  fi
  say "   停：cd $DIR && docker compose down"
}

main "$@"
