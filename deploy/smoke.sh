#!/usr/bin/env bash
# 组装层冒烟：对一个已经起好的站点，从门外走一遍。
#
#   未登录：/ 跳 /hive/，/hive/ 与 /api/ 跳 /login/，登录页本身能打开，
#           顶栏计时芯片回降级 JSON（不跳、不泄露）
#   登录后：API 通；/hive/、/ring/ 两个页面（/assistant/、/auto/ 已退役，302 到 /hive/），以及页面里引用的**每一个**资源都是 200；
#           MCP（/api/mcp/）经网关列得出工具；聊天后端（/api/agent/）按开 / 关核对（见下）
#
# 用法：deploy/smoke.sh <口令> [基址，缺省 http://127.0.0.1:8800]
# HONEYCOMB_SMOKE_ADMIN_BASE：管理端口的基址（如 http://127.0.0.1:8831，gateway.v1 第十三节）。设了才核对两个端口的分工；
#                       缺省不设 = 跳过（install.sh 生成的那份只有一个端口）。
# HONEYCOMB_SMOKE_AGENT：缺省 0 = 内置聊天关（v0.4 起的缺省安装）：/api/agent/* 回 502、页面据此藏起聊天；
#                       1 = 聊天开（COMPOSE_PROFILES=agent + AGENT_UPSTREAM=agent:8030）：health 经网关、configured=false。
# 整站挂子路径时先 export HONEYCOMB_BASE_PATH=/Cockpit/（与 .env 一致），基址不带前缀。
# 默认 .env（cookie 带 Secure）即可：curl 与浏览器一样，在 127.0.0.1 上回传 Secure cookie。
# CI 用它核对手写与生成的两份组装（见 .github/workflows/ci.yml 的 compose-smoke）。
set -uo pipefail

pw=${1:?用法: deploy/smoke.sh <口令> [基址]}
base=${2:-http://127.0.0.1:8800}
bp=${HONEYCOMB_BASE_PATH:-/}
root=$(cd "$(dirname "$0")/.." && pwd)
jar=$(mktemp)
trap 'rm -f "$jar"' EXIT
fail=0

check() {  # 期望 实际 说明
  if [ "$1" = "$2" ]; then echo "ok    $3"; else echo "FAIL  $3：期望 $1，实际 ${2:-<空>}"; fail=1; fi
}
code() { curl -s -o /dev/null -w '%{http_code}' "$@"; }
location() { curl -s -o /dev/null -D - "$@" | tr -d '\r' | awk 'tolower($1)=="location:"{print $2}'; }

# web 容器没有 healthcheck 时 `compose up --wait` 只等到「在跑」，nginx 可能还没监听。
for _ in $(seq 30); do curl -fs "$base/healthz" >/dev/null && break; sleep 1; done

check "${bp}hive/"  "$(location "$base$bp")"                "$bp 跳主界面"
check "${bp}login/" "$(location "$base${bp}hive/")"           "未登录 hive/ 跳登录页"
check "${bp}login/" "$(location "$base${bp}api/core/health")" "未登录 api/ 跳登录页"
check 200     "$(code "$base${bp}login/")"              "登录页不设门"
check '{"degraded":true,"running":false}' "$(curl -s "$base${bp}__cockpit/current")" "顶栏芯片未登录回降级 JSON"

check 204 "$(code -c "$jar" -H 'Content-Type: application/json' \
  -d "{\"password\":\"$pw\"}" "$base${bp}api/auth/login")" "登录"
check 200 "$(code -b "$jar" "$base${bp}api/core/health")" "登录后 API"
# 看响应头，不看 cookie 罐：curl 存罐时会把 Path 末尾的 / 去掉
check 1 "$(curl -s -D - -o /dev/null -H 'Content-Type: application/json' -d "{\"password\":\"$pw\"}" \
  "$base${bp}api/auth/login" | grep -ci "^set-cookie:.*; Path=$bp;")" "cookie 的 Path 跟着前缀"

page() {  # 前缀 页面文件：页面 + 它引用的每个资源都得 200
  check 200 "$(code -b "$jar" "$base$1")" "$1"
  for a in $(grep -oE '(src|href)="[^":#]+"' "$root/$2" | sed -E 's/^[a-z]+="//; s/"$//'); do
    case $a in /*) url=$base$a ;; *) url=$base$1$a ;; esac
    check 200 "$(code -b "$jar" "$url")" "  $url"
  done
}
page "${bp}hive/" modules/hive/code/frontend/index.html
page "${bp}ring/" modules/ring/code/frontend/project-task-contribution-ring.html
# 两个端口（gateway.v1 第十三节）：员工端口上没有管理页；管理端口只有管理页、登录与蜂巢 / 核心接口
if [ -n "${HONEYCOMB_SMOKE_ADMIN_BASE:-}" ]; then
  ab=$HONEYCOMB_SMOKE_ADMIN_BASE
  for p in admin/ admin team/ team; do
    check 404 "$(code -b "$jar" "$base$bp$p")" "员工端口 $bp$p 404"
  done
  check 404 "$(code -b "$jar" -H 'X-Nexus-Port: admin' "$base${bp}admin/")" "员工端口上自带 X-Nexus-Port: admin 也进不了 admin/"
  check "${bp}admin/"  "$(location "$ab$bp")"        "管理端口 $bp 跳管理页"
  check "${bp}login/"  "$(location "$ab${bp}admin/")" "管理端口未登录 admin/ 跳本端口的登录页"
  check "${bp}admin/"  "$(location "$ab${bp}team/")"  "管理端口 team/ 跳管理页"
  check "${bp}admin/"  "$(location "$ab${bp}team")"   "管理端口 team 跳管理页"
  check 200 "$(code "$ab${bp}login/")"                "管理端口登录页"
  for p in api/mcp/ ring/ api/agent/health timer assistant/ auto/ index.html nothing-here; do
    check 404 "$(code "$ab$bp$p")" "管理端口 $bp$p 404"
  done
  check "${bp}login/"  "$(location "$ab${bp}hive/")"  "管理端口未登录 hive/ 跳登录页"
  check "${bp}login/"  "$(location "$ab${bp}api/core/health")" "管理端口未登录 api/core/ 跳登录页"
fi
# 退役的两页：任何路径都 302 到蜂巢页
for old in assistant/ auto/ assistant/index.html auto/auto.html; do
  check 302 "$(code -b "$jar" "$base${bp}$old")" "${bp}$old 跳到蜂巢页"
done
# 网关注入给页面的前缀、页签与顶栏资源都在前缀下
hive=$(curl -s -b "$jar" "$base${bp}hive/")
check 1 "$(grep -c "window.HONEYCOMB_BASE=\"$bp\"" <<<"$hive")" "页面拿到站点前缀"
for a in $(grep -oE '(src|href)="[^"]*__cockpit/[^"]*"' <<<"$hive" | sed -E 's/^[a-z]+="//; s/"$//'); do
  case $a in /*) url=$base$a ;; *) url=$base${bp}hive/$a ;; esac   # 页面自己写的相对地址（../__cockpit/clockface.js）按页面地址解
  check 200 "$(code -b "$jar" "$url")" "  注入的 $a"
done

# AI 桥（mcp.tools.v1 传输 + mcp.tools.v2 工具，gateway.v1 第八节）：MCP 过门；登录态经网关（cookie、没有范围头）调得到 20 个工具（18 + 自动跟踪的两个），不是只读的只有 6 个写工具与自动跟踪的两个。
# 部署方把 mcp 关掉的组装（CI 的网关契约 job）设 HONEYCOMB_SMOKE_MCP=0 跳过这一段。
if [ "${HONEYCOMB_SMOKE_MCP:-1}" = 1 ]; then
  rpc='{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
  check "${bp}login/" "$(location -H 'Content-Type: application/json' -d "$rpc" "$base${bp}api/mcp/")" "未登录 MCP 跳登录页"
  check "20 ['CRUD_Windows_Classify_Rules', 'CRUD_Windowsblock_Classify_Rules', 'CRUD_Windowsblock', 'CRUD_Honeycomb', 'Submit_Report', 'Submit_Questions_To_Human', 'get_window_awaiting_target', 'suggest_window_target']" "$(curl -s -b "$jar" -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
    -d "$rpc" "$base${bp}api/mcp/" | python3 -c 'import json,sys; t=json.load(sys.stdin)["result"]["tools"]
print(len(t), [x["name"] for x in t if not x["annotations"]["readOnlyHint"]])')" "MCP tools/list 经网关"
  # 聊天后端（agent.chat.v1）：过门；不管开不开，未登录都跳登录页
  check "${bp}login/" "$(location "$base${bp}api/agent/health")" "未登录聊天后端跳登录页"
  if [ "${HONEYCOMB_SMOKE_AGENT:-0}" = 1 ]; then
    # 开：没填 AGENT_API_KEY 的组装 configured=false（页面提示去填）
    check '{"status":"ok","configured":false,"debug":false}' "$(curl -s -b "$jar" "$base${bp}api/agent/health")" "聊天后端 health 经网关"
  else
    # 关（缺省）：网关照常起，路由回 502；页面（chat.js 的 health 不是 200）据此把聊天面板和「让 AI 匹配」整块藏起来
    check 502 "$(code -b "$jar" "$base${bp}api/agent/health")" "聊天后端没起：/api/agent/health 回 502（页面藏起聊天）"
  fi
fi

[ "$fail" = 0 ] && echo "✅ 全部通过" || echo "❌ 有失败项"
exit "$fail"
