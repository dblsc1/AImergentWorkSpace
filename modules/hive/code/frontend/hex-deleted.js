// hive · hex-deleted.js —— 管理员看着一个员工的蜂巢时，员工删掉的分区 / 项目 / 任务按原位画出来（hive.stage.v1「四十」）。
// 上半是纯函数（给 hex-deleted.test.js 用）；下半读 api/core/planner/deleted、接「恢复」「彻底清除」。
// 这些东西只是画的时候多出来的：蜂巢布局的输入（hex-data.js::buildHoneycomb 的 opts.deleted）和任务列表的渲染各自来这里取，
// 不并进 hex-app 的 state.tree，所以计数、待办、计时、拖放、回顾……都当它们不存在。
(function () {
  "use strict";
  function esc(s) {
    return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  // ── 纯函数 ──
  /** GET planner/deleted 的回答 → 清单（数组）或 null（403 / 读不到） */
  function deletedList(res) { return res && res.ok && res.body && Array.isArray(res.body.items) ? res.body.items : null; }
  /** ISO 时刻 → 本地 MM-DD HH:mm */
  function stampText(iso) {
    var d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    var two = function (n) { return (n < 10 ? "0" : "") + n; };
    return two(d.getMonth() + 1) + "-" + two(d.getDate()) + " " + two(d.getHours()) + ":" + two(d.getMinutes());
  }
  /** 挂在某个项目名下、被删掉的任务 */
  function tasksOf(items, projectId) {
    return (items || []).filter(function (x) { return x.objectType === "tasks" && x.parentId === projectId; });
  }
  /** 一条的两个按钮（和删除时刻）；错误行写在按钮后面 */
  function opsHtml(x) {
    var at = ' data-deleted-type="' + esc(x.objectType) + '" data-deleted-id="' + esc(x.objectId) + '"';
    return '<span class="hd-gone-ops"><span class="hd-gone-time">' + esc(stampText(x.deletedAt)) + "</span>" +
      '<button type="button" class="hex-mini" data-deleted-act="restore"' + at + ">恢复</button>" +
      '<button type="button" class="hex-mini is-danger" data-deleted-act="purge"' + at + ">彻底清除</button>" +
      '<span class="hd-gone-err" role="status" hidden></span></span>';
  }
  /** 任务列表里被删的任务：一行名字 + 标记，点名字展开按钮（openId = 展开着的那条） */
  function taskRowsHtml(items, projectId, openId) {
    return tasksOf(items, projectId).map(function (x) {
      return '<li class="hd-gone hd-gone-task' + (x.objectId === openId ? " is-open" : "") + '"><span class="hd-gone-name">' + esc(x.name) + "</span>" +
        '<span class="hd-gone-mark">员工已删除</span>' + opsHtml(x) + "</li>";
    }).join("");
  }
  /** 打开一个被删的项目：所在分区、标记与按钮、它名下被删的任务 */
  function projectPanelHtml(x, zoneName, items, openId) {
    return '<div class="hex-detail hd-gone-panel"><div class="hex-sub">' + esc(zoneName) + "</div>" +
      '<div class="hd-gone-head"><span class="hd-gone-mark">员工已删除</span>' + opsHtml(x) + "</div>" +
      '<ul class="hex-list hd-gone-list">' + taskRowsHtml(items, x.objectId, openId) + "</ul></div>";
  }
  /** 管理员看着员工的蜂巢时页面顶上固定的那一行；不是在看别人 = 空串 */
  function viewingLineText(me) { return me && me.viewing ? "正在看 " + (me.viewing.name || me.viewing.id || "") + " 的蜂巢，只能看" : ""; }
  var P = { viewingLineText: viewingLineText, deletedList: deletedList, stampText: stampText, tasksOf: tasksOf, opsHtml: opsHtml, taskRowsHtml: taskRowsHtml, projectPanelHtml: projectPanelHtml };
  if (typeof module !== "undefined" && module.exports) { module.exports = P; return; }

  // ── 读与写 ──
  var BASE = (typeof self !== "undefined" && self.HONEYCOMB_BASE) || "/";
  var CORE = BASE + "api/core/", items = [], viewing = false, openId = null, busy = false;
  function fire(restored) { window.dispatchEvent(new CustomEvent("hive:deleted-changed", { detail: { restored: !!restored } })); }
  function load() {
    return fetch(CORE + "planner/deleted", { cache: "no-store" }).then(function (r) {
      return r.ok ? r.json().catch(function () { return null; }) : null;
    }, function () { return null; }).then(function (body) {
      items = body && Array.isArray(body.items) ? body.items : [];
    });
  }
  // 只有管理员看着成员时才读（别的情形一个请求也不发，员工端口上它本来就回 403）
  var ready = fetch(BASE + "api/auth/me", { cache: "no-store" }).then(function (r) { return r.ok ? r.json() : null; }, function () { return null; }).then(function (me) {
    viewing = !!(me && me.viewing && me.port !== "employee");
    if (viewing) {   // 只看：body.is-viewing 让 CSS 藏起会被拒的入口（hex-deleted.css），data.js 的失败字也看它
      document.body.classList.add("is-viewing");
      var line = document.getElementById("viewingLine");
      if (line) { line.textContent = viewingLineText(me); line.hidden = false; }
    }
    return viewing ? load().then(function () { if (items.length) fire(false); }) : null;
  }).catch(function () {});
  function nameOfItem(type, id) { var x = items.filter(function (y) { return y.objectType === type && y.objectId === id; })[0]; return x ? x.name : null; }
  function send(button) {
    var d = button.dataset, x = items.filter(function (y) { return y.objectType === d.deletedType && y.objectId === d.deletedId; })[0];
    if (!x || busy) return;
    if (d.deletedAct === "purge" && !window.confirm("彻底清除「" + x.name + "」？\n清除后不能再恢复。")) return;
    var err = button.parentNode.querySelector(".hd-gone-err");
    busy = true; err.hidden = true;
    [].forEach.call(button.parentNode.querySelectorAll("button"), function (b) { b.disabled = true; });
    fetch(CORE + "planner/deleted/" + d.deletedAct, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ objectType: d.deletedType, objectId: d.deletedId }) }).then(function (r) {
      return (r.status === 204 ? Promise.resolve(null) : r.json().catch(function () { return null; })).then(function (b) { return { ok: r.ok, status: r.status, body: b }; });
    }, function () { return { ok: false, status: 0, body: null }; }).then(function (r) {
      busy = false;
      if (r.ok) { openId = null; return load().then(function () { fire(d.deletedAct === "restore"); }); }
      [].forEach.call(button.parentNode.querySelectorAll("button"), function (b) { b.disabled = false; });
      err.textContent = r.body && typeof r.body.detail === "string" ? r.body.detail : "HTTP " + r.status; err.hidden = false;
    });
  }
  document.addEventListener("click", function (ev) {
    var t = ev.target, b = t.closest && t.closest("[data-deleted-act]");
    if (b) { ev.stopPropagation(); send(b); return; }
    var row = t.closest && t.closest(".hd-gone-name");
    if (row) { var li = row.parentNode; openId = li.classList.toggle("is-open") ? li.querySelector("[data-deleted-id]").dataset.deletedId : null; }
  });
  window.HexDeleted = Object.assign({ list: function () { return items; }, ready: ready, viewing: function () { return viewing; }, nameOf: nameOfItem,
    openId: function () { return openId; }, toggleOpen: function (id) { openId = openId === id ? null : id; return openId; } }, P);
})();
