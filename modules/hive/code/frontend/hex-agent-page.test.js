// hex-agent-page.js 纯逻辑：滚动窗口、按 agent 分组、段的项目归属、红条区间、排序。node hex-agent-page.test.js
"use strict";
process.env.TZ = "Asia/Shanghai";
const assert = require("assert");
const A = require("./hex-agent-page.js"), Pr = require("./hex-project-ruler.js");
const t = (s) => Date.parse("2026-11-12T" + s + "+08:00"), iso = (s) => "2026-11-12T" + s + "+08:00";
const now = t("12:00:00");
const seg = (a, b, p) => ({ start: iso(a), end: iso(b), projectId: p || null, taskId: null });
const run = (id, key, name, segments, o) => Object.assign({ runId: id, laneKey: key, name, agent: "cc", tool: "claude-code", projectId: null, running: false, lost: false, phase: "working", attend: [], segments }, o || {});

// 滚动窗口：往前倒推
let w = A.windowOf("day", 3, now); assert.strictEqual(w.from, now - 24 * 3600000); assert.strictEqual(w.label, "今天");
w = A.windowOf("week", 3, now); assert.strictEqual(w.from, now - 7 * 24 * 3600000); assert.strictEqual(w.label, "最近 7 天");
w = A.windowOf("hours", 3, now); assert.strictEqual(w.from, now - 3 * 3600000); assert.strictEqual(w.label, "最近 3 小时");
assert.strictEqual(A.windowOf("hours", 99, now).hours, 24); assert.strictEqual(A.windowOf("hours", 0, now).hours, 3);

// 同一个 laneKey 并成一组；名字取最近干活的那条
const r1 = run("r1", "k1", "旧名", [seg("09:00:00", "10:00:00", "p_a")]), r2 = run("r2", "k1", "新名", [seg("10:30:00", "11:00:00", "p_b")], { running: true, projectId: "p_b" });
const r3 = run("r3", "k2", "other", [seg("11:00:00", "11:30:00")], { running: true, phase: "waiting_input" });
const groups = A.groupRuns([r2, r1, r3]);
assert.strictEqual(groups.length, 2); assert.deepStrictEqual(groups[0].runs.map((r) => r.runId), ["r1", "r2"]); assert.strictEqual(groups[0].name, "新名");

// 段的颜色归属：每段带自己的项目；没项目 = null
assert.deepStrictEqual(A.segmentsOf(groups[0]).map((s) => s.projectId), ["p_a", "p_b"]);
assert.strictEqual(A.segmentsOf(groups[1])[0].projectId, null);

// 卡片颜色 = 现在所属项目（在跑的最近那条）；没有在跑的取最近开始的
assert.strictEqual(A.currentProject(groups[0]), "p_b");
assert.strictEqual(A.currentProject(A.groupRuns([run("x", "k", "n", [seg("09:00:00", "10:00:00")], { projectId: "p_z" })])[0]), "p_z");

// 红条：并集、裁到窗口、相连的并成一段
const att = (a, b) => ({ start: iso(a), end: iso(b) });
const g = A.groupRuns([run("a", "k", "n", [seg("09:00:00", "11:00:00")], { attend: [att("09:00:00", "09:30:00"), att("11:00:00", "11:30:00")] }),
  run("b", "k", "n", [seg("09:10:00", "10:00:00")], { attend: [att("09:20:00", "09:40:00"), att("08:00:00", "08:30:00")] })])[0];
const spans = A.focusSpans(g, { from: t("08:15:00"), to: t("11:15:00") });
assert.deepStrictEqual(spans, [{ start: t("08:15:00"), end: t("08:30:00") }, { start: t("09:00:00"), end: t("09:40:00") }, { start: t("11:00:00"), end: t("11:15:00") }]);
assert.deepStrictEqual(A.focusSpans(g, { from: t("12:00:00"), to: t("13:00:00") }), []);

// 排序：在等人 → 干活 → 空闲 → 已结束；同档近 3 小时干活多的在前
const mk = (id, o, segs) => run(id, id, id, segs || [seg("11:00:00", "11:10:00")], o);
const order = A.rankGroups(A.groupRuns([mk("ended", {}), mk("idle", { running: true, phase: "idle" }), mk("work_less", { running: true }, [seg("11:50:00", "11:55:00")]),
  mk("work_more", { running: true }, [seg("10:00:00", "11:30:00")]), mk("wait", { running: true, phase: "waiting_permission" }), mk("lost", { running: true, lost: true })]), now);
assert.deepStrictEqual(order.map((x) => x.key), ["wait", "work_more", "work_less", "idle", "lost", "ended"]);

// 刻度：3 小时窗口每小时一格；24 小时每 3 小时；一周每天零点
assert.deepStrictEqual(A.ticks(t("09:30:00"), t("12:30:00")).map((x) => x.label), ["10", "11", "12"]);
assert.deepStrictEqual(A.ticks(now - 24 * 3600000, now).map((x) => x.label), ["15", "18", "21", "00", "03", "06", "09", "12"]);
const wk = A.ticks(now - 7 * 24 * 3600000, now); assert.strictEqual(wk.length, 7); assert.ok(wk.every((x) => /^周[日一二三四五六]$/.test(x.label)));

// 页头小字：并行峰值、现在在工作的卡数
const all = [r1, r2, r3, run("r4", "k3", "p", [seg("10:40:00", "10:50:00")])];
const sm = A.summary(A.groupRuns(all), all);
assert.deepStrictEqual(sm, { sec: 3600 + 1800 + 1800 + 600, peak: 2, working: 1, tokens: 0 });
assert.strictEqual(A.subtitle(A.windowOf("hours", 3, now), sm), "agent 最近 3 小时工作了 2 小时 10 分钟，并行峰值 2，现在有 1 个正在工作");
assert.strictEqual(A.subtitle(A.windowOf("day", 3, now), { sec: 3900, peak: 0, working: 0 }), "agent 今天工作了 1 小时 5 分钟，并行峰值 0，现在有 0 个正在工作");

// 最常用的 tool = 干活最久的
assert.strictEqual(A.topTool([run("a", "k", "n", [seg("09:00:00", "10:00:00")], { tool: "codex" }), run("b", "k2", "n", [seg("09:00:00", "09:30:00")], { tool: "claude-code" })]), "codex");
assert.strictEqual(A.topTool([]), null);
// 默认范围（「十七」2）：7 天不等宽标尺，今天一格最宽；日 / 周 / 小时都不选中（mode 是 default）
const dw = A.windowOf("default", 3, now), DL = A.scaleOf(dw);
assert.strictEqual(dw.mode, "default"); assert.strictEqual(DL.days.length, 7); assert.strictEqual(dw.from, DL.from); assert.strictEqual(dw.label, "最近 7 天");
assert.ok(dw.hours > 24);   // 悬停提示带日期
const wid = DL.days.map((d) => d.w), today = DL.days[6];
assert.ok(today.today && today.w === Math.max(...wid) && wid.slice(0, 6).every((w) => w < today.w));
assert.ok(Math.abs(wid.reduce((a, b) => a + b, 0) - 1) < 1e-9);
assert.strictEqual(A.dayTicks(DL)[6].label, "今天"); assert.ok(A.dayTicks(DL).slice(0, 6).every((x) => /^周[日一二三四五六]$/.test(x.label)));
assert.deepStrictEqual(A.dayTicks(DL).map((x) => x.x), DL.days.map((d) => d.x0));
// 切换：点日 / 周 / 小时 = 等宽滚动窗口（一整格）；已选中的再点 = 回默认
const sw = A.scaleOf(A.windowOf("day", 3, now)); assert.strictEqual(sw.days.length, 1); assert.strictEqual(sw.days[0].w, 1);
assert.strictEqual(A.pickRange("default", "day"), "day"); assert.strictEqual(A.pickRange("hours", "week"), "week");
assert.strictEqual(A.pickRange("day", "day"), "default"); assert.strictEqual(A.pickRange("week", "week"), "default");
// 现在线：默认标尺（「二十八」起今天 = 往前 24 小时）和滚动窗口里都在最右
assert.strictEqual(Pr.xOf(DL, now), 1);
assert.strictEqual(Pr.xOf(A.scaleOf(A.windowOf("hours", 3, now)), now), 1);

// 正在工作的数：只要一个 agent 有一条运行在跑、没失联、相位 working 就算 1 个；窗口里没有干活区间（segments 为空）的在跑运行照算
const pr = (id, key, o) => run(id, key, key, [], Object.assign({ running: true }, o));
const cnt = (runs) => A.summary(A.groupRuns(runs), runs).working;
assert.strictEqual(cnt([pr("a", "k1"), pr("b", "k2")]), 2);                                   // 两个 agent 各一条在跑 working，窗口里都没有区间
assert.strictEqual(cnt([pr("a", "k1"), pr("b", "k1")]), 1);                                   // 同一个 agent 两条运行只算 1 个
assert.strictEqual(cnt([pr("a", "k1"), pr("b", "k1", { running: false }), pr("c", "k1", { lost: true, phase: "idle" })]), 1);
assert.strictEqual(cnt([pr("a", "k1", { lost: true }), pr("b", "k2", { phase: "idle" }), pr("c", "k3", { phase: "waiting_input" }), pr("d", "k4", { running: false })]), 0);
assert.strictEqual(cnt([pr("a", "k1", { running: false }), pr("b", "k1")]), 1);                // 老的已结束、新的在跑
assert.strictEqual(A.summary(A.groupRuns([pr("a", "k1")]), [pr("a", "k1")]).sec, 0);
// 混合页小字：你 / 代理各自总用时、效率、峰值、正在工作
assert.strictEqual(A.mixedSubtitle(3600, { sec: 3.2 * 3600, peak: 2, working: 2 }), "你 1 小时 · 代理 3.2 小时 · 你 1 小时，带出代理 3.2 小时的活 · 代理并行峰值 2 · 现在有 2 个正在工作");
assert.strictEqual(A.mixedSubtitle(0, { sec: 0, peak: 0, working: 0 }), "你 0 分钟 · 代理 0 分钟 · 代理并行峰值 0 · 现在有 0 个正在工作");

// 卡片详情（「二十」）：状态中文叫法
const st = (o) => A.statusText(Object.assign({ running: true, lost: false, phase: "working" }, o));
assert.strictEqual(st({}), "正在工作"); assert.strictEqual(st({ phase: "waiting_input" }), "等输入"); assert.strictEqual(st({ phase: "waiting_permission" }), "等授权");
assert.strictEqual(st({ phase: "idle" }), "空闲"); assert.strictEqual(st({ phase: "error" }), "出错"); assert.strictEqual(st({ lost: true }), "失联"); assert.strictEqual(st({ running: false, lost: true }), "已结束");
// 来源：恒有钩子上报；未验证、心跳标签、窗口识别按有无追加
assert.strictEqual(A.sourceText({}), "agent 钩子上报");
assert.strictEqual(A.sourceText({ unverified: true, beatSource: "wrapper", attend: [att("09:00:00", "09:10:00")] }), "agent 钩子上报（未验证） · 命令包装器心跳 · 窗口识别");
assert.strictEqual(A.sourceText({ beatSource: "companion" }), "agent 钩子上报 · 伴随进程心跳"); assert.strictEqual(A.sourceText({ beatSource: "x1" }), "agent 钩子上报 · 心跳 x1");
assert.strictEqual(A.durText(59), "0 分钟"); assert.strictEqual(A.durText(45 * 60), "45 分钟"); assert.strictEqual(A.durText(3600 + 5 * 60), "1 小时 5 分钟");
// 活跃历史：新的在上；在跑的算到此刻；失联的算到最后一段干活终点；已结束取 endedAt，缺了取最后一段终点；项目缺了取最后一段的项目
const hg = A.groupRuns([run("h1", "k", "n", [seg("09:00:00", "09:30:00", "p_a")], { startedAt: iso("08:50:00"), endedAt: iso("09:40:00"), running: false, taskId: "t1", projectId: "p_a" }),
  run("h2", "k", "n", [seg("10:00:00", "10:30:00", "p_b")], { startedAt: iso("10:00:00"), running: true, lost: true }),
  run("h3", "k", "n", [seg("11:00:00", "11:20:00", "p_c")], { startedAt: iso("11:00:00"), running: true }),
  run("h0", "k", "n", [seg("07:00:00", "07:15:00", "p_z")], { running: false })])[0];
const hist = A.historyOf(hg, now);
assert.deepStrictEqual(hist.map((x) => x.runId), ["h3", "h2", "h1", "h0"]);
assert.deepStrictEqual(hist.map((x) => x.sec), [3600, 1800, 3000, 900]);
assert.deepStrictEqual(hist.map((x) => x.end), [null, null, t("09:40:00"), t("07:15:00")]);
assert.deepStrictEqual(hist.map((x) => x.status), ["正在工作", "失联", "已结束", "已结束"]);
assert.deepStrictEqual(hist.map((x) => x.projectId), ["p_c", "p_b", "p_a", "p_z"]); assert.deepStrictEqual(hist.map((x) => x.taskId), [null, null, "t1", null]);
// token 用量（「三十七」）：没报过的运行不带；页头只在有人报过时才多一段；合计 = 输入 + 输出
assert.deepStrictEqual(hist.map((x) => x.tokens), [null, null, null, null]);
assert.deepStrictEqual(["0", "999", "1.0k", "9.1k", "182k", "1.23M", "12.3M"], [0, 999, 1000, 9120, 182340, 1234567, 12345678].map(A.fmtTokens));
assert.deepStrictEqual(["99.9k", "100k", "999k", "1.00M", "9.99M", "10.0M"], [99949, 99950, 999499, 999500, 9994999, 9995000].map(A.fmtTokens));   // 进位处不出 100.0k / 1000k / 10.00M
assert.strictEqual(A.tokensText({ input: 182340, cachedInput: 150112, output: 9120, reasoningOutput: 3004 }, "gpt-x"), "输入 182k（缓存 150k）· 输出 9.1k（推理 3.0k）· gpt-x");
assert.strictEqual(A.tokensText({ input: 500, cachedInput: 0, output: 20, reasoningOutput: 0 }, null), "输入 500 · 输出 20");
const tk = [run("u1", "k", "n", [seg("09:00:00", "09:30:00", "p_a")], { tokens: { input: 1000, cachedInput: 400, output: 200, reasoningOutput: 50 }, model: "gpt-x" }), run("u2", "k", "n", [seg("10:00:00", "10:30:00", "p_a")])];
assert.strictEqual(A.summary(A.groupRuns(tk), tk).tokens, 1200);
assert.strictEqual(A.subtitle(A.windowOf("day", 3, now), { sec: 3900, peak: 0, working: 0, tokens: 1200 }), "agent 今天工作了 1 小时 5 分钟，并行峰值 0，现在有 0 个正在工作，token 1.2k");
assert.ok(A.mixedSubtitle(0, { sec: 0, peak: 0, working: 0, tokens: 2500000 }).endsWith("现在有 0 个正在工作 · token 2.50M"));
assert.deepStrictEqual(A.historyOf(A.groupRuns(tk)[0], now).map((x) => [x.runId, x.tokens && x.tokens.input, x.model]), [["u2", null, null], ["u1", 1000, "gpt-x"]]);
// 私人 token（「三十七」6）：申报了或有用量才多一段；读不到 / 形状不对 / 没申报且是 0 = 句子逐字不变
const day = A.windowOf("day", 3, now);
assert.deepStrictEqual(A.privateOf({ declared: true, tokens: { input: 250000, cachedInput: 9, output: 50000, reasoningOutput: 0 }, days: [] }), { tokens: 300000 });
assert.deepStrictEqual(A.privateOf({ declared: true, tokens: { input: 0, cachedInput: 0, output: 0, reasoningOutput: 0 } }), { tokens: 0 });
assert.deepStrictEqual(A.privateOf({ declared: false, tokens: { input: 5, cachedInput: 0, output: 0, reasoningOutput: 0 } }), { tokens: 5 });
assert.strictEqual(A.privateOf({ declared: false, tokens: { input: 0, cachedInput: 0, output: 0, reasoningOutput: 0 } }), null);
assert.strictEqual(A.privateOf(null), null); assert.strictEqual(A.privateOf({ total: 0, items: [] }), null);
const base = A.subtitle(day, { sec: 3900, peak: 0, working: 0, tokens: 1200 });
assert.strictEqual(A.subtitle(day, { sec: 3900, peak: 0, working: 0, tokens: 1200, priv: { tokens: 300000 } }), base + "，私人 token 300k");
assert.strictEqual(A.subtitle(day, { sec: 3900, peak: 0, working: 0, priv: { tokens: 0 } }), A.subtitle(day, { sec: 3900, peak: 0, working: 0 }) + "，私人 token 0");
assert.strictEqual(A.subtitle(day, { sec: 3900, peak: 0, working: 0, tokens: 1200, priv: null }), base);
assert.ok(A.mixedSubtitle(0, { sec: 0, peak: 0, working: 0, tokens: 2500000, priv: { tokens: 300000 } }).endsWith("现在有 0 个正在工作 · token 2.50M · 私人 token 300k"));
assert.ok(A.mixedSubtitle(0, { sec: 0, peak: 0, working: 0, priv: { tokens: 0 } }).endsWith("现在有 0 个正在工作 · 私人 token 0"));
assert.strictEqual(A.privateUsageUrl(A.windowOf("day", 3, now)), "agents/private-usage?from=2026-11-11&to=2026-11-12");   // 窗口 = 11-11 12:00 – 11-12 12:00（本地日）
// 归属下拉：项目全列；任务不含未分类桶与已完成的，第一项「不挂任务」；当前任务已完成仍列出
const pjs = [{ id: "p1", name: "数学", unclassifiedTaskId: "u1", tasks: [{ id: "u1", name: "未分类" }, { id: "a", name: "作业" }, { id: "b", name: "旧的", done: true }] }, { id: "p2", name: "钢琴", tasks: [] }];
let po = A.placeOptions(pjs, "p1", "a");
assert.deepStrictEqual(po.projects.map((x) => x.id), ["p1", "p2"]); assert.strictEqual(po.project, "p1");
assert.deepStrictEqual(po.tasks, [{ id: "", name: "不挂任务" }, { id: "a", name: "作业" }]); assert.strictEqual(po.task, "a");
po = A.placeOptions(pjs, "p1", "b"); assert.deepStrictEqual(po.tasks.map((x) => x.id), ["", "a", "b"]); assert.strictEqual(po.task, "b");
po = A.placeOptions(pjs, "p2", null); assert.deepStrictEqual(po.tasks.map((x) => x.id), [""]); assert.strictEqual(po.task, "");
po = A.placeOptions(pjs, "gone", "zz"); assert.strictEqual(po.projects[0].id, "gone"); assert.strictEqual(po.task, "");
// 只列活跃的（「二十」5）：卡里有一条运行 retained（没写 = 留存）就列出；一条都不留存的进 rest；顺序不变
const sr = A.splitRetained(A.groupRuns([run("a", "ka", "a", [], { retained: false }), run("b", "kb", "b", [], { retained: true }), run("c", "kc", "c", [], {}),
  run("d1", "kd", "d", [], { retained: false }), run("d2", "kd", "d", [], { retained: true }), run("e", "ke", "e", [], { retained: false })]));
assert.deepStrictEqual(sr.shown.map((g) => g.key), ["kb", "kc", "kd"]); assert.deepStrictEqual(sr.rest.map((g) => g.key), ["ka", "ke"]);
assert.deepStrictEqual(A.splitRetained([]), { shown: [], rest: [] });
console.log("hex-agent-page.test.js ok");
