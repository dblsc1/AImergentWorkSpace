// hive · 渲染层（DOM 编排）
//
// 派生自上游 NEXUS 控制台原型。本文件只负责**只读渲染**。
//
// 2026-09-14 起只剩三件事：离线状态条、顶部概览统计（计时档案 2026-11-12 起去掉，见 contracts/hive.stage.v1「十四」）。分区/项目/任务的
// 展示整块搬去了蜂巢（hex-app.js 自己拉、自己渲染、自己订 onTreeChange），旧的
// 「经典列表」#zoneGrid 连同分页、项目卡双轨一起删掉（人类判：「经典列表问题
// 有点多，直接去掉，以后搁置不开发了，只要这个蜂巢视图」）。数据来自 data.js
// 的 fetchTree()/fetchArchive()。增删改的弹窗/表单交互在同目录 crud.js
// （2026-07-31 定：hive 恢复编辑能力，四前端里唯一例外，见
// module_docs/contract.md v0.2）
// ——拆成两个文件是为了单文件不超 500 行，也让"读"与"写+表单
// 状态机"的关注点不混在一起。本文件只做两件事让 crud.js 能接得上：渲染时
// 打上 data-action/data-*-id 属性（供 crud.js 做事件委托），以及在 load()
// 之后通过 notifyTreeListeners() 把最新 tree 广播出去（供 crud.js 填充下拉框
// /做改前改后对比，见 C6）。
//
// 计时档案（2026-08-01 起）：只读展示 GET /api/core/events 返回的
// session.completed 事实，**不加计时按钮**（那是 ring 模块的活）。
// 双轨（F-TABLE-1）现在只在分区规划面板里（hex-zone-plan.js 打开时自己拉一次
// views/gantt，拿不到就那一栏写"读取失败"），本文件不再拉 gantt。
(function () {
  "use strict";

  var D = window.NexusTableData;

  var state = { tree: null, source: "none", error: null };

  var $ = function (selector) { return document.querySelector(selector); };

  function escapeHtml(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (char) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[char];
    });
  }

  function renderStatusBanner() {
    var el = $("#statusBanner");
    if (state.source === "cache") {
      el.textContent = "⚠ 离线/缓存数据 — 网络请求失败，正在展示上次成功获取的数据（" +
        (D.readCacheTimestamp(window.localStorage) || "时间未知") + "）";
      el.classList.add("show");
    } else if (state.source === "none" && state.error) {
      el.textContent = "⚠ 无法连接服务，且没有可用的缓存数据";
      el.classList.add("show");
    } else {
      el.classList.remove("show");
      el.textContent = "";
    }
  }

  function render() {
    renderStatusBanner();
    var tree = state.tree || { zones: [], projects: [] };

    // 2026-09-14：分区/项目/任务的渲染整块删掉 —— 旧的「经典列表」(#zoneGrid)
    // 连同它的分页一起去掉了，这一屏的分区展示只剩蜂巢（hex-app.js 自己渲染，
    // 自己订 onTreeChange）。本文件现在只留三件事：离线状态条、顶部概览统计、
    // （计时档案已去掉）。写路径见 crud.js（弹窗）和 hex-crud.js / hex-zone-plan.js（蜂巢）。
    var summary = D.computeSummary(tree);
    // v0.1 发布版的首页没有那一排指标卡（人类：「这一栏去掉」），
    // 所以这里按"元素不在就跳过"写 —— 开发版有卡片时照旧更新，两边共用同一段代码。
    var mProj = $("#projectCount"), mRatio = $("#taskRatio"), mProg = $("#averageProgress");
    if (mProj) mProj.innerHTML = summary.projectCount + " <small>项</small>";
    if (mRatio) mRatio.textContent = summary.taskDone + "/" + summary.taskTotal;
    if (mProg) mProg.textContent = summary.avgProgress + "%";

  }

  // ── 导出数据（顶栏「导出数据」按钮，只读，contract.md v1.3）─────────
  // 惰性：点了才拉，不在 load() 里跟着首屏一起请求——导出是偶发动作，不该
  // 让每次刷新都多打一条全量请求。404/未上线统一归一成「导出端点未就绪」文案，
  // 不 throw、不 console：D.fetchExport 走跟写操作同款的 request()，从不 reject。
  function downloadExport(payload) {
    var blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    var url = URL.createObjectURL(blob);
    var link = document.createElement("a");
    link.href = url;
    link.download = D.exportFileName(payload && payload.exportedAt);
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  function loadExport() {
    var shell = $("#exportShell");
    var status = $("#exportStatus");
    var pre = $("#exportPre");
    var downloadBtn = $("#exportDownload");
    if (!shell || !status || !pre || !downloadBtn) return; // 防御：DOM 未就绪

    shell.hidden = false;
    status.textContent = "正在导出…";
    pre.hidden = true;
    downloadBtn.hidden = true;

    return D.fetchExport().then(function (result) {
      if (!result.ok) {
        // 404（端点不存在）与 0（连不上，同样视为"未就绪"）给统一提示；
        // 其余状态码（如 500）如实展示后端消息，不伪装成"未就绪"。
        status.textContent = (result.status === 404 || result.status === 0)
          ? "⚠ 导出端点未就绪"
          : "⚠ 导出失败：" + result.message;
        return;
      }
      var payload = result.data || {};
      var at = payload.exportedAt ? new Date(payload.exportedAt) : null;
      status.textContent = "导出于 " + (at && !isNaN(at) ? at.toLocaleString("zh-CN", { hour12: false }) : "未知时间");
      pre.hidden = false;
      pre.textContent = JSON.stringify(payload, null, 2);
      downloadBtn.hidden = false;
      downloadBtn.onclick = function () { downloadExport(payload); };
    });
  }

  // ── 导入数据（快照恢复）：选文件 → 预演报条数 → 确认才写 ─────────────
  // 只对空实例开放：服务端 409 时如实转述，并说清楚为什么（恢复通道不是合并通道）。
  // 每选一次文件编一个号：前一个文件的预演晚到时不许覆盖当前这一个——否则人以为
  // 确认的是后选的文件，提交的却是先选的（Codex 审核）。
  var importSeq = 0;
  // 409 说清楚剩了什么：计时记录是只追加的台账，网页上删不掉——删光分区 / 项目 / 任务后
  // 仍然「不是空的」，人会以为导入坏了（仓主实测）。数目取自服务端的 detail，取不到就不列。
  function notEmptyText(detail) {
    var m = /zones (\d+), projects (\d+), tasks (\d+), events (\d+)/.exec(detail || "");
    var left = m ? [[m[1], " 个分区"], [m[2], " 个项目"], [m[3], " 个任务"], [m[4], " 条计时记录"]]
      .filter(function (x) { return x[0] !== "0"; })
      .map(function (x) { return x[0] + x[1]; }).join("、") : "";
    return "⚠ 这里已经有数据了" + (left ? "（还有 " + left + "）" : "") +
      "。导入只能进全新的实例，不会和现有数据合并。" +
      (m && m[4] !== "0" ? "计时记录只能追加、网页上删不掉，所以删光分区、项目、任务也不算空。" : "") +
      "请在新目录另装一份再导入。";
  }
  function importFileChosen(file) {
    var seq = ++importSeq;
    var shell = $("#importShell");
    var status = $("#importStatus");
    var confirmBtn = $("#importConfirm");
    if (!shell || !status || !confirmBtn || !file) return;
    // 面板在页面最底下，数据多时点了按钮看不见它出来；每次改字都重新对齐——
    // 预演结果回来时文字变长、面板长高，只在开头滚一次底部会露不全（手机实测）。
    function say(text) {
      if (seq !== importSeq) return;   // 已经换了文件：旧流程闭嘴
      status.textContent = text;
      if (shell.scrollIntoView) shell.scrollIntoView({ block: "nearest" });
    }
    shell.hidden = false;
    confirmBtn.hidden = true;
    say("正在读取 " + file.name + "…");
    return file.text().then(function (text) {
      var snapshot;
      try { snapshot = JSON.parse(text); } catch (e) {
        say("⚠ 这不是合法的 JSON 文件：" + file.name);
        return;
      }
      say("正在预演（不会写入任何东西）…");
      return D.restoreSnapshot(snapshot, null).then(function (dry) {
        if (!dry.ok) {
          say(dry.status === 409 ? notEmptyText(dry.message) : "⚠ 导入不了：" + dry.message);
          return;
        }
        if (seq !== importSeq) return;
        var n = (dry.data && dry.data.summary) || {};
        say("预演通过，将导入：" + (n.zones || 0) + " 个分区、" + (n.projects || 0) +
          " 个项目、" + (n.tasks || 0) + " 个任务、" + (n.events || 0) + " 条记录。确认无误点「确认导入」。");
        confirmBtn.hidden = false;
        confirmBtn.onclick = function () {
          if (seq !== importSeq) return;
          confirmBtn.hidden = true;
          $("#importData").disabled = true;   // 写入途中不许再选文件
          say("正在导入…");
          D.restoreSnapshot(snapshot, dry.data.checksum).then(function (res) {
            if (!res.ok) { $("#importData").disabled = false; say("⚠ 导入失败：" + res.message); return; }
            say("✅ 已导入，正在刷新页面…");
            window.setTimeout(function () { window.location.reload(); }, 800);
          });
        };
      });
    }).catch(function (err) {
      say("⚠ 读不了这个文件：" + ((err && err.message) || err) + "。换一个文件再试。");
    });
  }

  // crud.js 监听最新 tree（填下拉框、算改前改后 diff，见 C6），不重复发请求。
  var treeListeners = [];
  function notifyTreeListeners() {
    treeListeners.forEach(function (fn) { fn(state.tree); });
  }

  function load() {
    // R6：includeEphemeral 默认 false，上游没有对应开关，本任务不补（升级条款允许跳过）
    // C2：写操作完成后 crud.js 调用本函数重新拉取 views/tree，不做本地乐观更新。
    return D.fetchTree({ includeEphemeral: false }).then(function (result) {
      state.tree = result.tree;
      state.source = result.source;
      state.error = result.error || null;
      render();
      notifyTreeListeners();
    });
  }

  function updateClock() {
    var now = new Date();
    var clockEl = $("#clock");
    var todayEl = $("#today");
    if (clockEl) clockEl.textContent = now.toLocaleTimeString("zh-CN", { hour12: false });
    if (todayEl) {
      todayEl.textContent = now.toLocaleDateString("zh-CN", {
        year: "numeric", month: "2-digit", day: "2-digit", weekday: "short"
      });
    }
  }

  // 员工端口顶上那一行：已同步到管理员，最近一次 …；读不到 = 不出
  function showSyncLine() {
    D.fetchLastReport().then(function (r) {
      var line = $("#syncLine"), text = r ? D.syncLineText(r.at) : "";
      line.textContent = text; line.hidden = !text;
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    $("#refreshTree").addEventListener("click", function () { load(); });
    $("#exportData").addEventListener("click", function () { loadExport(); });
    $("#importData").addEventListener("click", function () { $("#importFile").click(); });
    // 分了管理端口和员工端口的部署里，导入数据只在管理端口上做（nexus-core v2.67）：员工端口上不出这个按钮。
    // me 读不到、没有 port（单端口的部署）：照常出；服务端那道 403 才是规矩，这里只是不摆一个点了没用的按钮。
    D.fetchGatewayPort().then(function (port) {
      if (port !== "employee") return;
      $("#importData").hidden = true;
      showSyncLine();
      setInterval(function () { if (!document.hidden) showSyncLine(); }, 60000);   // 页面可见时每分钟重读（hive.stage.v1「三十九」）
    });
    $("#importFile").addEventListener("change", function (ev) {
      var file = ev.target.files && ev.target.files[0];
      ev.target.value = "";   // 同一个文件再选一次也要触发 change
      importFileChosen(file);
    });

    updateClock();
    window.setInterval(updateClock, 1000);
    // 双轨/gantt 不在这儿拉了：只有旧列表的项目卡用它，现在要看排期是在分区
    // 规划面板里（hex-zone-plan.js 打开时自己拉一次 views/gantt）。
    load();
  });

  // crud.js 通过这个小接口接入：refresh() 供写操作成功后调用（C2），
  // onTreeChange() 订阅最新 tree（立即补发一次当前值，晚注册也不丢）。
  // rerender()：不重新拉网络，只用当前已有的 state 重画一次——
  // 供调用方在本地缓存刷新后触发一次纯本地重渲染（同 loadGantt
  // 拿到数据后调 render() 补一次渲染同一个模式，只是搬到跨文件接口上）。
  window.NexusTableApp = {
    refresh: load,
    rerender: render,
    onTreeChange: function (fn) {
      treeListeners.push(fn);
      if (state.tree) fn(state.tree);
    }
  };
}());
