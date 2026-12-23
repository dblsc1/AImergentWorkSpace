#!/usr/bin/env bash
# 占位认证的账号+密码登录（auth.gate v1.1）+ nexus-core 按租户分数据，从门外验。
# 前提：.env 里 HONEYCOMB_PASSWORD 留空、NEXUS_TENANT_STRICT=1，并已用
#   docker compose run --rm -T auth python /app/auth_stub.py adduser alice|bob|carol
# 建好三个账号（密码都是 $1），站点已起好。AUTH_TEAM_ADMINS=alice：alice 是管理员账号，bob、carol 是员工账号。
# 设了 HONEYCOMB_ADMIN_BASE（管理端口的基址，如 http://127.0.0.1:8831）才多跑「管理端口与员工端口」那一段。
#
# 用法：deploy/test/accounts.sh <密码> [基址，缺省 http://127.0.0.1:8800]
set -euo pipefail
PW=$1
BASE=${2:-http://127.0.0.1:8800}
A=$(mktemp); B=$(mktemp); AA=$(mktemp); BB=$(mktemp); NOJAR=$(mktemp); trap 'rm -f "$A" "$B" "$AA" "$BB" "$NOJAR"' EXIT
C=(curl -s --noproxy '*')
fail=0
check() {  # 名字 实际 期望
  if [ "$2" = "$3" ]; then echo "ok    $1"; else echo "FAIL  $1: 得到 [$2]，期望 [$3]"; fail=1; fi
}
login() {  # jar 账号 密码 → 状态码
  "${C[@]}" -c "$1" -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
    -d "{\"username\":\"$2\",\"password\":\"$3\"}" "$BASE/api/auth/login"
}

check "登录页知道开了账号登录" \
  "$("${C[@]}" "$BASE/api/auth/health")" '{"status":"ok","accounts":true,"sharedPassword":false,"anonymousReport":false}'
check "carol 登录" "$(login "$A" carol "$PW")" 204
check "bob 登录" "$(login "$B" bob "$PW")" 204
check "密码错 401" "$(login /dev/null carol wrong-password)" 401

check "/me 形状（auth.gate v1.1）" \
  "$("${C[@]}" -b "$A" "$BASE/api/auth/me" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["ok"], d["user"]["name"], d["user"]["id"].startswith("u_"))')" \
  "True carol True"
check "nexus-core 开着严格模式" \
  "$("${C[@]}" -b "$A" "$BASE/api/core/health" | python3 -c 'import json,sys; print(json.load(sys.stdin)["tenantGuard"])')" \
  "strict"

"${C[@]}" -b "$A" -o /dev/null -X POST -H 'Content-Type: application/json' \
  -d '{"name":"carol-only-zone"}' "$BASE/api/core/planner/zones"
check "carol 看得到自己建的分区" \
  "$("${C[@]}" -b "$A" "$BASE/api/core/planner/zones" | grep -c carol-only-zone)" 1
check "bob 看不到 carol 的分区" \
  "$("${C[@]}" -b "$B" "$BASE/api/core/planner/zones" | grep -c carol-only-zone || true)" 0

# ── 管理端口与员工端口（auth.gate v1.10）──────────────────────────────
if [ -n "${HONEYCOMB_ADMIN_BASE:-}" ]; then
  ADM=${HONEYCOMB_ADMIN_BASE%/}
  login_say() {  # 基址 jar 账号 密码 → 「体 状态码」（204 没有体，所以是「 204」）
    "${C[@]}" -c "$2" -w ' %{http_code}' -X POST -H 'Content-Type: application/json' \
      -d "{\"username\":\"$3\",\"password\":\"$4\"}" "$1/api/auth/login"
  }
  code() {  # curl 选项… → 状态码（不跟随跳转）
    "${C[@]}" -o /dev/null -w '%{http_code}' "$@"
  }
  check "alice（管理员账号）登不进员工端口" \
    "$(login_say "$BASE" "$NOJAR" alice "$PW")" "{\"ok\":false,\"error\":\"admin_account\",\"port\":${ADM##*:}} 403"
  check "登错端口不发 cookie" "$(grep -c cockpit "$NOJAR" || true)" 0
  check "bob（员工账号）登不进管理端口" \
    "$(login_say "$ADM" "$NOJAR" bob "$PW")" "{\"ok\":false,\"error\":\"employee_account\",\"port\":${BASE##*:}} 403"
  check "alice 登进管理端口" "$(login_say "$ADM" "$AA" alice "$PW")" " 204"
  check "bob 登进员工端口" "$(login_say "$BASE" "$BB" bob "$PW")" " 204"
  check "管理端口上密码错 401" "$(login_say "$ADM" /dev/null alice wrong-password)" " 401"

  check "管理页 admin/" "$(code -b "$AA" "$ADM/admin/")" 200
  check "管理端口上员工页 hive/ 不开（没在看成员）" "$(code -b "$AA" "$ADM/hive/")" 403
  check "管理端口的 /me 带 port" \
    "$("${C[@]}" -b "$AA" "$ADM/api/auth/me" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["user"]["name"], d["port"])')" "alice admin"
  check "api/auth/team 列出成员" \
    "$("${C[@]}" -b "$AA" "$ADM/api/auth/team" | python3 -c 'import json,sys; print(sorted(m["name"] for m in json.load(sys.stdin)["members"]))')" "['bob', 'carol']"
  BOB_ID=$("${C[@]}" -b "$AA" "$ADM/api/auth/team" | python3 -c 'import json,sys; print([m["id"] for m in json.load(sys.stdin)["members"] if m["name"]=="bob"][0])')
  check "alice 开始看 bob" "$(code -b "$AA" -c "$AA" -X POST -H 'Content-Type: application/json' -d "{\"user\":\"$BOB_ID\"}" "$ADM/api/auth/team/view")" 204
  check "管理端口上读 bob 的数据" "$(code -b "$AA" "$ADM/api/core/views/tree")" 200
  check "看着 bob 时写不进去" "$(code -b "$AA" -X POST -H 'Content-Type: application/json' -d '{"name":"admin-must-not-write"}' "$ADM/api/core/planner/zones")" 403

  check "员工端口上没有 api/auth/team（404）" "$(code -b "$AA" "$BASE/api/auth/team")" 404
  check "管理端口上没有 api/auth/tokens（404）" "$(code -b "$AA" "$ADM/api/auth/tokens")" 404
  check "alice 的管理端口会话开不了员工端口的数据" "$(code -b "$AA" "$BASE/api/core/views/tree")" 302

  BOB_TOKEN=$("${C[@]}" -b "$BB" -X POST -H 'Content-Type: application/json' -d '{"scope":"read","name":"ci-port"}' "$BASE/api/auth/tokens" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin).get("token",""))' 2>/dev/null || true)
  # 这个 job 设了 AUTH_SECRET，发不出令牌就是坏了：不跳过
  check "bob 发得出设备令牌" "$([ -n "$BOB_TOKEN" ] && echo yes || echo no)" yes
  check "bob 的设备令牌在员工端口能用" "$(code -H "Authorization: Bearer $BOB_TOKEN" "$BASE/api/core/views/tree")" 200
  check "bob 的设备令牌在管理端口被拒" "$(code -H "Authorization: Bearer $BOB_TOKEN" "$ADM/api/core/views/tree")" 302

  # ── 私人文件夹（nexus-core v2.66 + auth.gate v1.11）：开关与批准只能从管理端口来。alice 这时还在看 bob ──
  PF=api/core/agents/private-folders
  J=(-X POST -H 'Content-Type: application/json')
  ASK='{"path":"/home/bob/diary","clientKey":"ci-pc"}'
  USE="{\"date\":\"$(date -u +%F)\",\"clientKey\":\"ci-pc\",\"tokens\":{\"input\":7,\"cachedInput\":0,\"output\":3,\"reasoningOutput\":0}}"
  check "bob 自己开不了开关" "$(code -b "$BB" "${J[@]}" -X PUT -d '{"allowed":true}' "$BASE/$PF/allowed")" 403
  check "bob 自带 X-Nexus-Port: admin 也开不了开关" \
    "$(code -b "$BB" -H 'X-Nexus-Port: admin' "${J[@]}" -X PUT -d '{"allowed":true}' "$BASE/$PF/allowed")" 403
  check "开关没开：bob 申请不了" "$(code -b "$BB" "${J[@]}" -d "$ASK" "$BASE/$PF")" 403
  check "alice 在管理端口替 bob 打开开关" "$(code -b "$AA" "${J[@]}" -X PUT -d '{"allowed":true}' "$ADM/$PF/allowed")" 200
  check "管理端口上申请不了（申请只在员工一边）" "$(code -b "$AA" "${J[@]}" -d "$ASK" "$ADM/$PF")" 403
  FID=$("${C[@]}" -b "$BB" "${J[@]}" -d "$ASK" "$BASE/$PF" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("id",""))' 2>/dev/null || true)
  check "bob 申请出一项" "$([ -n "$FID" ] && echo yes || echo no)" yes
  DECIDE="{\"id\":\"$FID\",\"decision\":\"approved\"}"
  check "bob 自己批准不了" "$(code -b "$BB" "${J[@]}" -d "$DECIDE" "$BASE/$PF/decision")" 403
  check "bob 自带 X-Nexus-Port: admin 也批准不了" "$(code -b "$BB" -H 'X-Nexus-Port: admin' "${J[@]}" -d "$DECIDE" "$BASE/$PF/decision")" 403
  check "批准之前 bob 报不了私人用量" "$(code -b "$BB" "${J[@]}" -d "$USE" "$BASE/api/core/agents/private-usage")" 403
  check "alice 在管理端口批准" "$(code -b "$AA" "${J[@]}" -d "$DECIDE" "$ADM/$PF/decision")" 200
  check "bob 看到开关已开、这一项已批准" \
    "$("${C[@]}" -b "$BB" "$BASE/$PF" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["allowed"], [f["status"] for f in d["folders"]])')" "True ['approved']"
  check "批准之后 bob 报得了私人用量" "$(code -b "$BB" "${J[@]}" -d "$USE" "$BASE/api/core/agents/private-usage")" 200
  check "carol 看不到 bob 的清单" \
    "$("${C[@]}" -b "$A" "$BASE/$PF" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["allowed"], d["folders"])')" "False []"

  # ── 导入数据（nexus-core v2.67）：分了两个端口，只在管理端口上做。alice 还在看 bob ──
  check "bob 在员工端口导入不了（预演也不行）" "$(code -b "$BB" "${J[@]}" -d '{}' "$BASE/api/core/restore?dryRun=true")" 403
  check "bob 自带 X-Nexus-Port: admin 也导入不了" "$(code -b "$BB" -H 'X-Nexus-Port: admin' "${J[@]}" -d '{}' "$BASE/api/core/restore?dryRun=true")" 403
  check "alice 在管理端口过得了这两道关（空体被后面的字段校验拒：422）" "$(code -b "$AA" "${J[@]}" -d '{}' "$ADM/api/core/restore?dryRun=true")" 422

  # ── 员工删掉的留给管理员（nexus-core v2.68 + auth.gate v1.12）。alice 还在看 bob ──
  PL=api/core/planner
  jid() { python3 -c 'import json,sys; print(json.load(sys.stdin).get("id",""))' 2>/dev/null || true; }
  BZ=$("${C[@]}" -b "$BB" "${J[@]}" -d '{"name":"bob-删除演示"}' "$BASE/$PL/zones" | jid)
  BP=$("${C[@]}" -b "$BB" "${J[@]}" -d "{\"zoneId\":\"$BZ\",\"name\":\"bob-删除演示项目\"}" "$BASE/$PL/projects" | jid)
  BT=$("${C[@]}" -b "$BB" "${J[@]}" -d "{\"projectId\":\"$BP\",\"name\":\"bob-被删的任务\"}" "$BASE/$PL/tasks" | jid)
  check "bob 建出一个任务" "$([ -n "$BT" ] && echo yes || echo no)" yes
  check "bob 在员工端口删掉它" "$(code -b "$BB" -X DELETE "$BASE/$PL/tasks/$BT")" 204
  check "bob 自己的任务清单里没有它了" "$("${C[@]}" -b "$BB" "$BASE/$PL/tasks" | grep -c "$BT" || true)" 0
  check "bob 在员工端口看不到被删的清单（403）" "$(code -b "$BB" "$BASE/$PL/deleted")" 403
  check "bob 自带 X-Nexus-Port: admin 也看不到" "$(code -b "$BB" -H 'X-Nexus-Port: admin' "$BASE/$PL/deleted")" 403
  check "bob 自带 X-Nexus-Port: admin 也恢复不了" \
    "$(code -b "$BB" -H 'X-Nexus-Port: admin' "${J[@]}" -d "{\"objectType\":\"tasks\",\"objectId\":\"$BT\"}" "$BASE/$PL/deleted/restore")" 403
  check "bob 自带 X-Nexus-Port: admin 也清除不了" \
    "$(code -b "$BB" -H 'X-Nexus-Port: admin' "${J[@]}" -d "{\"objectType\":\"tasks\",\"objectId\":\"$BT\"}" "$BASE/$PL/deleted/purge")" 403
  check "alice 在管理端口看得到这个任务" \
    "$("${C[@]}" -b "$AA" "$ADM/$PL/deleted" | python3 -c 'import json,sys; print([i["name"] for i in json.load(sys.stdin)["items"] if i["objectId"]=="'"$BT"'"])')" "['bob-被删的任务']"
  check "alice 在管理端口恢复它" "$(code -b "$AA" "${J[@]}" -d "{\"objectType\":\"tasks\",\"objectId\":\"$BT\"}" "$ADM/$PL/deleted/restore")" 200
  check "bob 又看得到这个任务" "$("${C[@]}" -b "$BB" "$BASE/$PL/tasks" | grep -c "$BT" || true)" 1
  check "carol 的任务里没有 bob 的这个任务" "$("${C[@]}" -b "$A" "$BASE/$PL/tasks" | grep -c "$BT" || true)" 0

  # ── 管理员一处看全待批准的私人文件夹（nexus-core v2.72 + auth.gate v1.13）。alice 先不看 bob ──
  TF=api/core/team/private-folders
  check "alice 不看 bob 了" "$(code -b "$AA" -c "$AA" "${J[@]}" -d '{}' "$ADM/api/auth/team/view")" 204
  ASK2='{"path":"/home/bob/second diary","clientKey":"ci-pc"}'
  FID2=$("${C[@]}" -b "$BB" "${J[@]}" -d "$ASK2" "$BASE/$PF" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("id",""))' 2>/dev/null || true)
  check "bob 申请第二个文件夹" "$([ -n "$FID2" ] && echo yes || echo no)" yes
  check "alice 没在看谁，也读得到跨员工的待批准清单（含 bob 的 id 和完整路径）" \
    "$("${C[@]}" -b "$AA" "$ADM/$TF" | python3 -c 'import json,sys; print([(i["user"]=="'"$BOB_ID"'", i["path"]) for i in json.load(sys.stdin)["items"] if i["id"]=="'"$FID2"'"])')" \
    "[(True, '/home/bob/second diary')]"
  check "bob 在员工端口读不了跨员工清单" "$(code -b "$BB" "$BASE/$TF")" 403
  check "bob 自带 X-Nexus-Port: admin 也读不了" "$(code -b "$BB" -H 'X-Nexus-Port: admin' "$BASE/$TF")" 403
  TFD="{\"user\":\"$BOB_ID\",\"id\":\"$FID2\",\"decision\":\"approved\"}"
  check "bob 在员工端口批准不了" "$(code -b "$BB" "${J[@]}" -d "$TFD" "$BASE/$TF/decision")" 403
  check "bob 自带 X-Nexus-Port: admin 也批准不了" "$(code -b "$BB" -H 'X-Nexus-Port: admin' "${J[@]}" -d "$TFD" "$BASE/$TF/decision")" 403
  check "alice 在管理端口批准" "$(code -b "$AA" "${J[@]}" -d "$TFD" "$ADM/$TF/decision")" 200
  check "bob 自己的清单里它已批准" \
    "$("${C[@]}" -b "$BB" "$BASE/$PF" | python3 -c 'import json,sys; print([f["status"] for f in json.load(sys.stdin)["folders"] if f["id"]=="'"$FID2"'"])')" "['approved']"
  check "批准后待批准清单里没有它了" \
    "$("${C[@]}" -b "$AA" "$ADM/$TF" | python3 -c 'import json,sys; print(sum(1 for i in json.load(sys.stdin)["items"] if i["id"]=="'"$FID2"'"))')" 0
fi

[ "$fail" = 0 ] && echo "✅ 多账号全部通过" || { echo "❌ 有失败"; exit 1; }
