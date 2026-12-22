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

// 权限开关：整份文档带回、去掉服务端字段、只改一个键
const acct = { version: 7, tiersSince: "x", tiers: true, highConfidenceThresholdPercent: 85, agentDirect: { enabled: true, windowsClassify: true, honeycombRecords: false } };
const doc = S.permissionDoc(acct, { honeycombRecords: true });
assert.deepStrictEqual(doc, { tiers: true, highConfidenceThresholdPercent: 85, agentDirect: { enabled: true, windowsClassify: true, honeycombRecords: true } });
assert.strictEqual(acct.agentDirect.honeycombRecords, false, "不改入参");
assert.deepStrictEqual(S.permissionDoc({ version: 1 }, { enabled: true }).agentDirect, { enabled: true });

assert.ok(S.why(401, null).includes("登录已过期"));
assert.ok(S.why(409, "too_many_tokens").includes("100"));
assert.ok(S.why(503, null).includes("AUTH_SECRET"));
assert.strictEqual(S.why(500, "boom"), "没成功（HTTP 500，boom）。");
console.log("hex-settings-card.test.js ok");
