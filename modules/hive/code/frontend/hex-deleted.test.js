// hex-deleted.js 的纯函数 + hex-data.js::buildHoneycomb 带上 opts.deleted 时的画法（hive.stage.v1「四十」）
const assert = require("assert");
const X = require("./hex-deleted.js");
const H = require("./hex-data.js");

assert.deepStrictEqual(X.deletedList({ ok: true, body: { total: 0, items: [] } }), []);
assert.strictEqual(X.deletedList({ ok: false, status: 403, body: { detail: "x" } }), null);
assert.strictEqual(X.deletedList({ ok: true, body: { total: 0 } }), null);
assert.strictEqual(X.stampText("2026-12-23T06:32:00Z"), "12-23 14:32", "本地时间（TZ=Asia/Shanghai）");
assert.strictEqual(X.stampText("not a date"), "");

const evil = "<img src=x onerror=alert(1)>";
const items = [
  { objectType: "tasks", objectId: "t1", name: evil, parentId: "p1", deletedAt: "2026-12-23T06:32:00Z" },
  { objectType: "tasks", objectId: "t2", name: "别的项目的", parentId: "p2", deletedAt: "2026-12-23T06:32:00Z" },
  { objectType: "projects", objectId: "p1", name: "项目一", parentId: "z1", deletedAt: "2026-12-23T06:32:00Z" },
];
assert.deepStrictEqual(X.tasksOf(items, "p1").map((x) => x.objectId), ["t1"]);
const rows = X.taskRowsHtml(items, "p1", "t1");
assert.ok(!rows.includes("<img"), "名字进 HTML 前转义");
assert.ok(rows.includes("&lt;img src=x onerror=alert(1)&gt;") && rows.includes("员工已删除") && rows.includes("is-open"));
assert.ok(!X.taskRowsHtml(items, "p1", null).includes("is-open"));
assert.strictEqual(X.taskRowsHtml(items, "p9", null), "");
const panel = X.projectPanelHtml(items[2], "分区<b>", items, null);
assert.ok(panel.includes("分区&lt;b&gt;") && panel.includes(">恢复<") && panel.includes(">彻底清除<") && panel.includes("12-23 14:32") && panel.includes("t1"));

// 蜂巢：已删除的占格子、排在活的后面，但不动 projectCount / 配色序号 / 项目格的身份
const tree = { zones: [{ id: "z_a", name: "学习", color: "#35c9eb", order: 0 }, { id: "z_b", name: "制作", color: "#ff9d45", order: 1 }],
  projects: [{ id: "p_a", zoneId: "z_a", name: "数学" }, { id: "p_b", zoneId: "z_b", name: "录音棚" }] };
const gone = [
  { objectType: "projects", objectId: "p_old", name: "旧项目", parentId: "z_a", deletedAt: "2026-12-23T06:32:00Z", document: { id: "p_old", zoneId: "z_a", name: "旧项目" } },
  { objectType: "zones", objectId: "z_gone", name: "没了的分区", parentId: null, deletedAt: "2026-12-21T09:00:00Z", document: { id: "z_gone", name: "没了的分区", color: "#999999", order: 7 } },
  { objectType: "projects", objectId: "p_in_gone", name: "没了的项目", parentId: "z_gone", deletedAt: "2026-12-21T09:00:00Z", document: { id: "p_in_gone", zoneId: "z_gone", name: "没了的项目" } },
  { objectType: "projects", objectId: "p_orphan", name: "找不到分区", parentId: "z_nowhere", deletedAt: "2026-12-21T09:00:00Z", document: { zoneId: "z_nowhere" } },
];
const plain = H.buildHoneycomb(tree), drawn = H.buildHoneycomb(tree, { deleted: gone });
assert.deepStrictEqual(plain.cells.filter((c) => c.deleted || c.zoneDeleted), [], "没给 opts.deleted：和以前一样");
assert.strictEqual(plain.zones.length, 2);
assert.deepStrictEqual(drawn.zones.map((z) => z.id), ["z_a", "z_b", "z_gone"], "已删除的分区排在最后");
assert.deepStrictEqual(drawn.zones.map((z) => z.projectCount), [1, 1, 0], "projectCount 只数活的");
assert.deepStrictEqual(drawn.zones.map((z) => z.colorSlot).slice(0, 2), plain.zones.map((z) => z.colorSlot), "活的分区的配色序号不动");
assert.deepStrictEqual(drawn.cells.filter((c) => c.project).map((c) => c.project.id).sort(), ["p_a", "p_b"]);
assert.ok(drawn.cells.every((c) => !(c.deleted && c.project)), "已删除的格子不带 project");
const goneCells = drawn.cells.filter((c) => c.deleted);
assert.deepStrictEqual(goneCells.map((c) => [c.deleted.objectId, c.zoneId]).sort(), [["p_in_gone", "z_gone"], ["p_old", "z_a"]]);
assert.ok(goneCells.every((c) => !c.placeholder && !c.zoneDeleted));
assert.strictEqual(drawn.zones[0].cells.length, 2, "z_a：活的一格 + 已删除的一格");
assert.deepStrictEqual(drawn.zones[2].deleted && drawn.zones[2].deleted.objectId, "z_gone");
assert.strictEqual(drawn.zones[0].deleted, null);
const empty = H.buildHoneycomb(tree, { deleted: [gone[1]] });
assert.deepStrictEqual(empty.cells.filter((c) => c.zoneDeleted).length, 1, "只有分区被删、名下没有被删的项目：一个空格");
assert.strictEqual(X.viewingLineText({ viewing: { id: "u2", name: "小王" } }), "正在看 小王 的蜂巢，只能看");
assert.strictEqual(X.viewingLineText({ viewing: { id: "u2" } }), "正在看 u2 的蜂巢，只能看");
assert.strictEqual(X.viewingLineText({ user: { id: "u1" } }), "");
assert.strictEqual(X.viewingLineText(null), "");
console.log("hex-deleted.test.js ok");
