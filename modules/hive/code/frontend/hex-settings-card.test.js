// 「设置」卡的纯函数（hive.stage.v1「三十八」）—— node 内置 assert，无依赖。入口：run_tests.sh。
"use strict";
const assert = require("node:assert");
const S = require("./hex-settings-card.js");

// 三种权限各给自己的配置片段（同原待批准页）
assert.deepStrictEqual(S.snippets("report", "T", "http://h/").map((s) => s.title.slice(0, 4)), ["代理钩子", "或者用环"]);
assert.deepStrictEqual(S.snippets("read", "T", "http://h/").map((s) => s.title.slice(0, 3)), ["MCP", "代理钩"]);
assert.deepStrictEqual(S.snippets("write", "T", "http://h/").map((s) => s.title.slice(0, 4)), ["桌面检测", "MCP "]);
const mcp = JSON.parse(S.snippets("read", "T", "http://h/")[0].text);
assert.strictEqual(mcp.mcpServers.honeycomb.url, "http://h/api/mcp/");
assert.strictEqual(mcp.mcpServers.honeycomb.headers.Authorization, "Bearer T");
assert.strictEqual(S.snippets("report", "T", "http://h/")[1].text, "export COCKPIT_URL=http://h/\nexport COCKPIT_TOKEN=T");

assert.strictEqual(S.describe({ scope: "report" }), "只上报");
assert.strictEqual(S.describe({ scope: "read" }), "只读");
assert.strictEqual(S.describe({ scope: "write" }), "读写");
assert.strictEqual(S.day("2026-12-22T08:00:00Z"), "2026-12-22");
assert.strictEqual(S.day(null), "");

// 账号设置：整份文档带回、去掉服务端字段、只改要改的键
const acct = { version: 7, tiersSince: "x", tiers: true, highConfidenceThresholdPercent: 85, agentDirect: { enabled: true, windowsClassify: true, honeycombRecords: false } };
assert.deepStrictEqual(S.accountDoc(acct, { agentDirect: { honeycombRecords: true } }), { tiers: true, highConfidenceThresholdPercent: 85, agentDirect: { enabled: true, windowsClassify: true, honeycombRecords: true } });
assert.strictEqual(S.accountDoc(acct, { tiers: false }).tiers, false);
assert.deepStrictEqual(S.accountDoc(acct, { tiers: false }).agentDirect, acct.agentDirect);
assert.strictEqual(acct.agentDirect.honeycombRecords, false, "不改入参");
assert.deepStrictEqual(S.accountDoc({ version: 1 }, { agentDirect: { enabled: true } }).agentDirect, { enabled: true });

// 活动检测：名单、校验、在场心跳
assert.deepStrictEqual(S.lines(" a \n\n b\r\n"), ["a", "b"]);
assert.deepStrictEqual(S.lines(" a \r\n", true), [" a "]);
assert.deepStrictEqual(S.validate(S.DEFAULTS), {});
const bad = JSON.parse(JSON.stringify(S.DEFAULTS));
bad.privacy.pathWhitelist = ["ok", "(?=x)"];
assert.ok(S.validate(bad)["privacy.pathWhitelist"].startsWith("第 2 条"));
bad.privacy.pathWhitelist = new Array(21).fill("a");
assert.ok(S.validate(bad)["privacy.pathWhitelist"].includes("最多 20 条"));
bad.privacy.pathWhitelist = []; bad.privacy.appOnlyApps = ["x".repeat(65)];
assert.ok(S.validate(bad)["privacy.appOnlyApps"].includes("64"));
assert.deepStrictEqual(S.NEW_DEVICE_DEFAULTS, { afkThresholdMinutes: 3, segmentByTitle: true });
assert.strictEqual(S.DEFAULTS.idle.afkThresholdMinutes, 3);
assert.strictEqual(S.checkPattern("\\p{Han}+"), "");
assert.strictEqual(S.withPresence({ autoTrack: true }).presence, true);
assert.strictEqual(S.withPresence({ autoTrack: true, presence: false }).presence, false);
assert.strictEqual(S.withPresence({ autoTrack: false }).presence, undefined);
const d = {}; S.setPath(d, "privacy.paths", "half"); assert.strictEqual(S.getPath(d, "privacy.paths"), "half");
assert.deepStrictEqual(Object.keys(S.DEFAULTS.idle).length, 6, "离开判定留在缺省文档里原样带回，页面不再有控件");

assert.ok(S.why(401, null).includes("登录已过期"));
assert.ok(S.why(409, "too_many_tokens").includes("100"));
assert.ok(S.why(503, null).includes("AUTH_SECRET"));
assert.strictEqual(S.why(500, "boom"), "没成功（HTTP 500，boom）。");

assert.ok(S.passwordWhy(403, "wrong_password").includes("当前密码"));
assert.ok(S.passwordWhy(422, "weak_password").includes("8"));
assert.ok(S.passwordWhy(429, null).includes("稍后"));
assert.strictEqual(S.passwordWhy(500, "boom"), "没成功（HTTP 500，boom）。");
const meAccount = { ok: true, user: { id: "u_ab12", name: "alice" } };
assert.strictEqual(S.hasOwnAccount(meAccount), true);
assert.strictEqual(S.hasOwnAccount({ ok: true, user: { id: "u_local", name: "local" } }), false, "共享口令身份");
assert.strictEqual(S.hasOwnAccount({ ...meAccount, viewing: { id: "u2", name: "bob" } }), false, "管理员看着成员");
assert.strictEqual(S.hasOwnAccount(null), false);
// 私人文件夹（「三十八」11）
assert.deepStrictEqual(["pending", "approved", "rejected", "withdrawn"].map(S.folderStatusWord), ["待批准", "已批准", "已拒绝", "已撤回"]);
const labels = (status, viewing) => S.folderButtons(status, viewing).map((b) => b.label + ":" + b.kind);
assert.deepStrictEqual(labels("pending", false), ["撤回:withdraw"]);
assert.deepStrictEqual(labels("approved", false), ["撤回:withdraw"]);
assert.deepStrictEqual(labels("rejected", false), []);
assert.deepStrictEqual(labels("withdrawn", false), []);
assert.deepStrictEqual(labels("pending", true), ["批准:approved", "拒绝:rejected"]);
assert.deepStrictEqual(labels("approved", true), ["取消批准:rejected"]);
assert.deepStrictEqual(labels("rejected", true), ["批准:approved"]);
assert.deepStrictEqual(labels("withdrawn", true), []);
assert.strictEqual(S.folderList({ ok: false, body: { detail: "x" } }), null);
assert.strictEqual(S.folderList({ ok: true, body: { allowed: "yes", folders: [] } }), null);
assert.strictEqual(S.folderList({ ok: true, body: { allowed: true } }), null);
const listed = { allowed: false, folders: [{ id: "a", path: "/x", status: "pending" }] };
assert.strictEqual(S.folderList({ ok: true, body: listed }), listed);
assert.strictEqual(S.folderCardShown(null, true), false);
assert.strictEqual(S.folderCardShown({ allowed: false, folders: [] }, false), false);
assert.strictEqual(S.folderCardShown({ allowed: true, folders: [] }, false), true);
assert.strictEqual(S.folderCardShown(listed, false), true);
assert.strictEqual(S.folderCardShown({ allowed: false, folders: [] }, true), true);
// 改动记录（「三十八」13）
const nameOf = (type, id) => ({ "zones:z1": "学习", "zones:z2": "制作", "projects:p1": "数学" })[type + ":" + id] || null;
const at = "2026-12-23T06:32:00Z";
const row = (e) => ({ outcome: "applied", actor: "human", at, ...e });
const audit = [
  row({ op: "update", objectType: "tasks", objectId: "t1", changes: { name: "新名" }, before: { name: "旧名" } }),
  row({ op: "update", objectType: "projects", objectId: "p1", actor: "ai", changes: { zoneId: "z2" }, before: { zoneId: "z1", name: "数学" } }),
  row({ op: "update", objectType: "tasks", objectId: "t1", changes: { projectId: "p_gone" }, before: { projectId: "p1", name: "任务甲" } }),
  row({ op: "update", objectType: "projects", objectId: "p1", changes: { name: "B", zoneId: "z2", status: "done" }, before: { name: "A", zoneId: "z1", status: "active" } }),
  row({ op: "update", objectType: "tasks", objectId: "t1", changes: { done: true }, before: { done: false } }),   // 不是要的键
  row({ op: "update", objectType: "tasks", objectId: "t1", outcome: "denied", changes: { name: "x" }, before: {} }),
  row({ op: "update", objectType: "tasks", objectId: "t1", changes: { name: "旧行" }, before: {} }),            // 老行：before 为空
  row({ op: "delete", objectType: "tasks", objectId: "t9", before: { name: "被删的", projectId: "p1" }, changes: {} }),
  row({ op: "approve", objectType: "proposals", objectId: "x", changes: { kind: "task", name: "提案名" }, before: {} }),
  row({ op: "reject", objectType: "reports", objectId: "y", actor: "ai", changes: { kind: "daily", name: "报告名" }, before: {} }),
  row({ op: "restore", objectType: "zones", objectId: "z1", changes: {}, before: {} }),
  row({ op: "purge", objectType: "projects", objectId: "p_x", changes: {}, before: { name: "x项目", zoneId: "z1" } }),
  row({ op: "purge", objectType: "tasks", objectId: "t_old", changes: {}, before: {} }),   // 老行：没有 before.name，也查不到名字：写 id
  row({ op: "create", objectType: "tasks", objectId: "t2", changes: { name: "n" }, before: {} }),
  row({ op: "delete", objectType: "snapshot", objectId: "s", changes: {}, before: {} }),
];
const shown = S.changeRows(audit, nameOf).map((r) => [r.time, r.who, r.what, r.object, ...r.values]);
assert.deepStrictEqual(shown, [
  ["12-23 14:32", "人", "改名", "任务", "旧名 → 新名"],                    // 改名行不重复名字，只留种类字
  ["12-23 14:32", "AI", "移动", "项目 数学", "学习 → 制作"],
  ["12-23 14:32", "人", "改归属", "任务 任务甲", "数学 → p_gone"],
  ["12-23 14:32", "人", "改名、移动", "项目", "改名：A → B", "移动：学习 → 制作"],
  ["12-23 14:32", "人", "改名", "任务", "— → 旧行"],
  ["12-23 14:32", "人", "删除", "任务 被删的"],
  ["12-23 14:32", "人", "批准", "提案名"],                                 // 提案 / 报告没有种类字
  ["12-23 14:32", "AI", "不要", "报告名"],
  ["12-23 14:32", "人", "恢复", "分区 学习"],                              // 没有 before.name：查已知名字
  ["12-23 14:32", "人", "彻底清除", "项目 x项目"],
  ["12-23 14:32", "人", "彻底清除", "任务 t_old"],
]);
const many = Array.from({ length: 130 }, (_, i) => row({ op: "delete", objectType: "tasks", objectId: "t" + i, before: { name: "n" + i }, changes: {} }));
const limited = S.changeRows(many, nameOf);
assert.strictEqual(limited.length, 100);
assert.strictEqual(limited[0].object, "任务 n0", "新的在前：保留服务端给的顺序，取前 100");
// 「四十二」3：开关行、管理员
const sw = S.changeRows([
  { at: "2026-12-23T06:32:00Z", op: "update", objectType: "settings", objectId: "agentDirect", actor: "human", port: "admin", outcome: "applied", changes: { honeycombCreate: true }, before: { honeycombCreate: false } },
  { at: "2026-12-23T06:32:00Z", op: "update", objectType: "settings", objectId: "agentDirect", actor: "human", port: "employee", outcome: "applied", changes: { enabled: true, windowsClassify: false }, before: { enabled: false, windowsClassify: true } },
  { at: "2026-12-23T06:32:00Z", op: "update", objectType: "settings", objectId: "agentDirect", actor: "human", outcome: "applied", changes: { other: 1 }, before: {} },
  { at: "2026-12-23T06:32:00Z", op: "delete", objectType: "tasks", objectId: "t1", actor: "human", port: "admin", outcome: "applied", before: { name: "x" } }], nameOf).map((r) => [r.who, r.what, r.object, ...r.values]);
assert.deepStrictEqual(sw, [
  ["管理员", "可以直接新建项目和任务", "AI 权限", "关 → 开"],
  ["人", "允许 agent 直接施加、可以直接施加窗口分类", "AI 权限", "允许 agent 直接施加：关 → 开", "可以直接施加窗口分类：开 → 关"],
  ["管理员", "删除", "任务 x"]]);
// 「四十二」3：AI 直接施加带出来的改名（via: ai-direct，actor 仍是 human）写「AI」，在管理端口上也一样
assert.deepStrictEqual(S.changeRows([
  { at: "2026-12-23T06:32:00Z", op: "update", objectType: "tasks", objectId: "t1", actor: "human", via: "ai-direct", port: "employee", outcome: "applied", changes: { name: "新" }, before: { name: "旧" } },
  { at: "2026-12-23T06:32:00Z", op: "update", objectType: "tasks", objectId: "t1", actor: "human", via: null, port: "employee", outcome: "applied", changes: { name: "新" }, before: { name: "旧" } }], nameOf).map((r) => r.who), ["AI", "人"]);
// 「四十二」3：AI 直接施加的新建、排期、标完成也列；人自己做的这几种不列
const ai = (o) => ({ at: "2026-12-23T06:32:00Z", objectType: "tasks", objectId: "t9", actor: "human", via: "ai-direct", outcome: "applied", before: {}, ...o });
assert.deepStrictEqual(S.changeRows([
  ai({ op: "create", changes: { projectId: "p1", name: "<b>新任务</b>" } }),
  ai({ op: "update", changes: { plan: { start: "2026-12-25", end: "2026-12-28" } }, before: { name: "写报告", plan: null } }),
  ai({ op: "update", changes: { plan: null }, before: { name: "写报告", plan: { start: "2026-12-25", end: "2026-12-25" } } }),
  ai({ op: "update", changes: { done: true }, before: { name: "写报告", done: false } }),
  ai({ op: "update", changes: { done: false }, before: { name: "写报告", done: true } }),
  ai({ op: "update", changes: { plannedWeight: 2 }, before: { name: "写报告" } }),
  ai({ op: "create", via: null, changes: { name: "人建的" } }),
  ai({ op: "update", via: null, changes: { done: true }, before: { name: "人勾的" } })], nameOf).map((r) => [r.who, r.what, r.object, ...r.values]), [
  ["AI", "新建", "任务 <b>新任务</b>"],
  ["AI", "排期", "任务 写报告", "— → 12-25 至 12-28"],
  ["AI", "排期", "任务 写报告", "12-25 → —"],
  ["AI", "标完成", "任务 写报告"],
  ["AI", "改回未完成", "任务 写报告"]]);
// AI 直接施加的新建 / 排期 / 标完成最多 30 行；人的改动不受它挤占；changes 不是对象不炸
const flood = [];
for (let i = 0; i < 80; i++) flood.push(ai({ op: "create", objectId: "t" + i, changes: { name: "n" + i } }));
flood.push({ at: "2026-12-23T06:32:00Z", op: "delete", objectType: "tasks", objectId: "tz", actor: "human", outcome: "applied", before: { name: "人删的" } });
const floodRows = S.changeRows(flood, nameOf);
assert.strictEqual(floodRows.length, 31); assert.strictEqual(floodRows[30].object, "任务 人删的");
assert.deepStrictEqual(S.changeRows([ai({ op: "update", changes: "oops", before: 7 })], nameOf), []);
assert.deepStrictEqual(S.changeRows(null, nameOf), []);
assert.deepStrictEqual(S.changeRows([null, undefined], nameOf), []);   // 清单里混进空项不炸
console.log("hex-settings-card.test.js ok");
