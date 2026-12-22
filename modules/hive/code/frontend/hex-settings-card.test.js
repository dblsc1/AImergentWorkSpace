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
console.log("hex-settings-card.test.js ok");
