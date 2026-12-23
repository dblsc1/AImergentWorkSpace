// hive · hex-settings-card.js —— 人的页面里的「设置」卡：Agent 令牌、活动检测的权限（hive.stage.v1「三十八」）。
// 令牌的纯函数与表单逻辑原在 modules/assistant 的 tokens.js（待批准页，已退役），行为不变；上半是纯函数（给 hex-settings-card.test.js 用），下半是 DOM（文字一律 textContent）。
(function () {
  "use strict";
  var SCOPE_NAME = { report: "只上报", read: "只读", write: "读写" };

  // ── 纯函数 ──
  /** 可以直接粘贴的配置片段：[{title, text}]。site = 站点地址（含前缀，以 / 结尾）。 */
  function snippets(scope, token, site) {
    var hooks = { title: "代理钩子（tools/agent-hooks）的配置文件 agent-hooks.json", text: JSON.stringify({ url: site, token: token }, null, 2) };
    var env = { title: "或者用环境变量", text: "export COCKPIT_URL=" + site + "\nexport COCKPIT_TOKEN=" + token };
    var mcp = { title: "MCP 客户端（Streamable HTTP）", text: JSON.stringify({ mcpServers: { honeycomb: {
      type: "http", url: site + "api/mcp/", headers: { Authorization: "Bearer " + token } } } }, null, 2) };
    var detector = { title: "桌面检测程序（ai-detector）的配置", text: JSON.stringify({ cockpitUrl: site, deviceToken: token }, null, 2) };
    if (scope === "report") return [hooks, env];
    if (scope === "read") return [mcp, hooks];
    return [detector, mcp];
  }
  function day(iso) { return String(iso || "").slice(0, 10); }
  function describe(t) { return SCOPE_NAME[t.scope] || t.scope; }
  // 账号设置（activity/settings）的一处改动 → 要 PUT 的整份文档：服务端字段 version / tiersSince 不带，其余键原样带回。patch：{tiers?, agentDirect?}
  function accountDoc(acct, patch) {
    var doc = JSON.parse(JSON.stringify(acct));
    delete doc.version; delete doc.tiersSince;
    if ("tiers" in patch) doc.tiers = patch.tiers;
    if (patch.agentDirect) doc.agentDirect = Object.assign({}, doc.agentDirect, patch.agentDirect);
    return doc;
  }
  // ── 活动检测（按设备；原 modules/assistant 的 settings.js） ──
  // 仓主 2026-12-22 定：离开判定 3 分钟、终端按标签页分段开；这两项页面上没有控件，只是没存过网页设置的设备的缺省，管理员以后可以改。
  // 已经存过网页设置的设备，这两项（和别的页面上没有的键）原样带回，不覆盖。
  var NEW_DEVICE_DEFAULTS = { afkThresholdMinutes: 3, segmentByTitle: true };
  var DEFAULTS = {
    schemaVersion: 1,
    privacy: { paths: "full", pathWhitelist: [], titles: "keep", appOnly: true, appOnlyApps: null, browser: "domain", queryStrings: true,
      emails: true, phones: true, addresses: true, ips: true, usernames: true, longNumbers: true },
    idle: { afkThresholdMinutes: NEW_DEVICE_DEFAULTS.afkThresholdMinutes, audibleAsPresent: false, focusAppsEnabled: false, focusApps: null, focusMaxMinutes: 60, idleSuggestions: false },
    segmentByTitle: NEW_DEVICE_DEFAULTS.segmentByTitle, segmentByTitleApps: null, autoTrack: false
  };
  var LIST_LIMITS = { "privacy.pathWhitelist": [20, 200], "privacy.appOnlyApps": [200, 64] };
  function getPath(obj, key) { return key.split(".").reduce(function (o, k) { return o == null ? undefined : o[k]; }, obj); }
  function setPath(obj, key, value) {
    var ks = key.split("."), o = obj;
    ks.slice(0, -1).forEach(function (k) { if (!o[k] || typeof o[k] !== "object") o[k] = {}; o = o[k]; });
    o[ks[ks.length - 1]] = value;
  }
  function chars(t) { return Array.from(t).length; }
  // 每行一条：程序名去掉首尾空白，正则逐字保留；只丢空行
  function lines(text, verbatim) {
    return String(text || "").split("\n").map(function (l) { return verbatim ? l.replace(/\r$/, "") : l.trim(); }).filter(function (l) { return l !== ""; });
  }
  // 与服务端 _NOT_RE2 逐字同一条：只拦肯定不行的，语法本身交给服务端
  var NOT_RE2 = /\(\?<?[=!]|\\[1-9]|\(\?P=|\(\?\(|\(\?>|(?<!\\)[*+?}]\+/;
  function checkPattern(p) {
    if (chars(p) > 200) return "太长（最多 200 个字符）";
    if (NOT_RE2.test(p.replace(/\\[pP](\{[^}]*\}|[A-Za-z])/g, "x"))) return "用了 RE2 不支持的写法（前后查找 / 反向引用 / 条件组 / 原子组 / 占有量词）";
    return "";
  }
  // 两个名单的本地校验 → {字段: 说明}
  function validate(doc) {
    var errs = {};
    Object.keys(LIST_LIMITS).forEach(function (key) {
      var v = getPath(doc, key), lim = LIST_LIMITS[key];
      if (v === null || v === undefined) return;
      if (v.length > lim[0]) { errs[key] = "最多 " + lim[0] + " 条（现在 " + v.length + " 条）"; return; }
      for (var k = 0; k < v.length; k++) {
        var msg = key === "privacy.pathWhitelist" ? checkPattern(v[k]) : (chars(v[k]) > lim[1] ? "每项最多 " + lim[1] + " 个字符" : "");
        if (msg) { errs[key] = "第 " + (k + 1) + " 条" + msg; return; }
      }
    });
    return errs;
  }
  // 自动跟踪要在场心跳：勾上时文档里还没有布尔 presence 就一并设成 true
  function withPresence(doc) {
    var spots = ["presence", "privacy.presence", "idle.presence"];
    var has = spots.some(function (k) { return typeof getPath(doc, k) === "boolean"; });
    if (doc.autoTrack === true && !has) doc.presence = true;
    return doc;
  }
  // 令牌请求失败的原因
  function why(status, code) {
    if (status === 401) return "登录已过期，重新登录后再来。";
    if (status === 409 || code === "too_many_tokens") return "名下的令牌太多了（上限 100 个）：先吊销用不着的（吊销后名额立刻回来）。";
    if (status === 503) return "这台服务器现在发不了令牌（没设 AUTH_SECRET，或令牌文件写不了）。";
    if (status === 404) return "没有这个令牌（可能已经到期）。";
    if (status === 0) return "网络请求失败。";
    return "没成功（HTTP " + status + (code ? "，" + code : "") + "）。";
  }
  // 改密码失败的一句话（auth.gate v1.8 POST api/auth/password）
  function passwordWhy(status, code) {
    if (status === 403 && code === "wrong_password") return "当前密码不对。";
    if (status === 422 || code === "weak_password") return "新密码至少 8 位。";
    if (status === 429) return "试得太多了，稍后再来。";
    if (status === 401) return "登录已过期，重新登录后再来。";
    if (status === 0) return "网络请求失败。";
    return "没成功（HTTP " + status + (code ? "，" + code : "") + "）。";
  }
  // me 的回答里有没有账号：共享口令身份回 {id: "u_local", name: "local"}；管理员看着成员时（viewing）也不出密码卡
  function hasOwnAccount(me) {
    return !!(me && me.user && !me.viewing && !(me.user.id === "u_local" && me.user.name === "local"));
  }
  // 私人文件夹（「三十八」11）：状态字与每行的按钮。viewing = 管理员正在看成员
  var FOLDER_STATUS = { pending: "待批准", approved: "已批准", rejected: "已拒绝", withdrawn: "已撤回" };
  function folderStatusWord(status) { return FOLDER_STATUS[status] || ""; }
  /** 一行上的按钮：[{label, kind: "withdraw" | "approved" | "rejected"}] */
  function folderButtons(status, viewing) {
    if (!viewing) return status === "pending" || status === "approved" ? [{ label: "撤回", kind: "withdraw" }] : [];
    if (status === "pending") return [{ label: "批准", kind: "approved" }, { label: "拒绝", kind: "rejected" }];
    if (status === "approved") return [{ label: "取消批准", kind: "rejected" }];
    if (status === "rejected") return [{ label: "批准", kind: "approved" }];
    return [];
  }
  /** GET private-folders 的回答 → 清单体或 null（读不到 = 老后端，不出卡） */
  function folderList(res) {
    return res && res.ok && res.body && typeof res.body.allowed === "boolean" && Array.isArray(res.body.folders) ? res.body : null;
  }
  /** 这张卡出不出：自己看自己时 allowed 为假且清单为空不出；管理员看成员总是出 */
  function folderCardShown(list, viewing) { return !!list && (viewing || list.allowed || list.folders.length > 0); }
  // 员工已删除 / 改动记录（「三十八」12、13）
  var DELETED_KIND = { zones: "分区", projects: "项目", tasks: "任务" };
  function deletedKindWord(type) { return DELETED_KIND[type] || ""; }
  /** GET planner/deleted 的回答 → 清单（数组）或 null（403 / 读不到 = 不出卡） */
  function deletedList(res) { return res && res.ok && res.body && Array.isArray(res.body.items) ? res.body.items : null; }
  /** ISO 时刻 → 本地 MM-DD HH:mm */
  function stampText(iso) {
    var d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    var two = function (n) { return (n < 10 ? "0" : "") + n; };
    return two(d.getMonth() + 1) + "-" + two(d.getDate()) + " " + two(d.getHours()) + ":" + two(d.getMinutes());
  }
  var CHANGE_KEY = { name: ["改名", null], zoneId: ["移动", "zones"], projectId: ["改归属", "projects"] };
  var CHANGE_OP = { delete: "删除", approve: "批准", reject: "不要", restore: "恢复", purge: "彻底清除" };
  var CHANGE_TYPES = ["zones", "projects", "tasks", "proposals", "reports"];
  var CHANGE_LIMIT = 100;
  /** GET planner/audit 的回答（新的在前）→ 要显示的行：[{time, who, what, values: [字]}]。nameOf(类型, id) → 名字或 null */
  function changeRows(items, nameOf) {
    var rows = [];
    (items || []).forEach(function (e) {
      if (!e || rows.length >= CHANGE_LIMIT || e.outcome !== "applied" || CHANGE_TYPES.indexOf(e.objectType) < 0) return;
      var changes = e.changes || {}, before = e.before || {}, what, values;
      if (e.op === "update") {
        var keys = Object.keys(CHANGE_KEY).filter(function (k) { return k in changes; });
        if (!keys.length) return;
        var show = function (k, v) { var kind = CHANGE_KEY[k][1]; return v === undefined || v === null || v === "" ? "—" : String(kind ? nameOf(kind, v) || v : v); };
        what = keys.map(function (k) { return CHANGE_KEY[k][0]; }).join("、");
        values = keys.map(function (k) { return (keys.length > 1 ? CHANGE_KEY[k][0] + "：" : "") + show(k, before[k]) + " → " + show(k, changes[k]); });
      } else if (CHANGE_OP[e.op]) {
        what = CHANGE_OP[e.op];
        var name = changes.name || before.name || nameOf(e.objectType, e.objectId) || e.objectId;
        values = [e.op === "restore" ? "→ " + name : name];
      } else return;
      rows.push({ time: stampText(e.at), who: e.actor === "ai" ? "AI" : "人", what: what, values: values });
    });
    return rows;
  }
  var S = { deletedKindWord: deletedKindWord, deletedList: deletedList, stampText: stampText, changeRows: changeRows, folderStatusWord: folderStatusWord, folderButtons: folderButtons, folderList: folderList, folderCardShown: folderCardShown, passwordWhy: passwordWhy, hasOwnAccount: hasOwnAccount, NEW_DEVICE_DEFAULTS: NEW_DEVICE_DEFAULTS, SCOPE_NAME: SCOPE_NAME, DEFAULTS: DEFAULTS, snippets: snippets, day: day, describe: describe, accountDoc: accountDoc, validate: validate, checkPattern: checkPattern, lines: lines, getPath: getPath, setPath: setPath, withPresence: withPresence, why: why };
  if (typeof module !== "undefined" && module.exports) { module.exports = S; return; }
  window.HexSettingsCard = S;

  // ── DOM ──
  function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; }

  // o: {base（站点前缀，缺省 self.HONEYCOMB_BASE）, nameOf(类型, id)（页面的树里的名字，没有回 null）, refreshTree()（恢复后重读页面的数据）}
  S.create = function (o) {
    o = o || {};
    var BASE = o.base || (typeof self !== "undefined" && self.HONEYCOMB_BASE) || "/";
    var AUTH = BASE + "api/auth/", CORE = BASE + "api/core/";
    var dead = false, secret = "", acct = null, rulesDoc = null, busy = false;
    var root = el("div", "hs-section"); root.dataset.card = "settings";  root.appendChild(el("h2", "hs-title", "设置"));

    function request(url, method, body, headers) {
      var init = { method: method, cache: "no-store", headers: Object.assign({}, headers || {}) };
      if (body !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(body); }
      return fetch(url, init).then(function (res) {
        return (res.status === 204 ? Promise.resolve(null) : res.json().catch(function () { return null; })).then(function (j) { return { status: res.status, ok: res.ok, body: j }; });
      }, function () { return { status: 0, ok: false, body: null }; });
    }
    function say(node, text, isError) { node.textContent = text || ""; node.hidden = !text; node.classList.toggle("is-error", !!isError); }
    function copy(text, button) {
      var done = function (ok) { var old = button.textContent; button.textContent = ok ? "已复制" : "复制不了，请手动选中"; setTimeout(function () { button.textContent = old; }, 1500); };
      var fallback = function () {   // 非安全来源（局域网 HTTP）没有 clipboard API：退回选中 + execCommand
        var ta = el("textarea"), ok = false;
        ta.value = text; ta.setAttribute("readonly", ""); ta.className = "hs-offscreen";
        document.body.appendChild(ta); ta.select();
        try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
        ta.remove(); done(ok);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(function () { done(true); }, fallback); else fallback();
    }
    function copyButton(getText, label) {
      var b = el("button", "hs-btn", label || "复制"); b.type = "button";
      b.addEventListener("click", function () { copy(getText(), b); });
      return b;
    }

    // ── Agent 令牌 ──
    var tok = el("section", "hp-card hs-card"); tok.dataset.card = "tokens"; tok.hidden = true;
    tok.appendChild(el("h3", "", "Agent 令牌"));
    var form = el("form", "hs-form"), scopes = el("div", "hs-scopes");
    ["report", "read", "write"].forEach(function (k) {
      var lab = el("label", "hs-opt"), r = el("input"); r.type = "radio"; r.name = "hs-scope"; r.value = k; r.checked = k === "write";   // 仓主 2026-12-22：缺省「读写」（接 agent 都要它，缺省只读时提议会被拒）
      lab.appendChild(r); lab.appendChild(el("span", "", SCOPE_NAME[k])); scopes.appendChild(lab);
    });
    var name = el("input", "hs-note"); name.type = "text"; name.maxLength = 60; name.placeholder = "备注"; name.setAttribute("aria-label", "备注");
    var mint = el("button", "hs-btn hs-primary", "生成令牌"); mint.type = "submit";
    form.appendChild(scopes); form.appendChild(name); form.appendChild(mint);
    var tokMsg = el("p", "hs-msg"); tokMsg.hidden = true; tokMsg.setAttribute("role", "status");
    var fresh = el("div", "hs-fresh"); fresh.hidden = true;
    var freshHead = el("div", "hs-fresh-head"), freshWhat = el("span", "hs-label"), secretEl = el("code", "hs-secret"), done = el("button", "hs-btn", "我已保存好");
    done.type = "button";
    var secretCopy = copyButton(function () { return secret; });
    secretCopy.classList.add("hs-secret-copy");
    freshHead.appendChild(freshWhat); freshHead.appendChild(secretEl); freshHead.appendChild(secretCopy); freshHead.appendChild(done);
    var snipBox = el("div", "hs-snips");
    fresh.appendChild(freshHead); fresh.appendChild(snipBox);
    var list = el("ul", "hs-list");
    tok.appendChild(form); tok.appendChild(tokMsg); tok.appendChild(fresh); tok.appendChild(list);
    root.appendChild(tok);

    function forget() { secret = ""; secretEl.textContent = ""; snipBox.textContent = ""; fresh.hidden = true; }
    function reveal(t) {
      secret = t.token; secretEl.textContent = secret; snipBox.textContent = "";
      var site = location.origin + BASE;
      snippets(t.scope, secret, site).forEach(function (s) {
        var box = el("div", "hs-snip"), head = el("div", "hs-snip-head");
        head.appendChild(el("span", "hs-label", s.title)); head.appendChild(copyButton(function () { return s.text; }));
        box.appendChild(head); box.appendChild(el("pre", "hs-pre", s.text)); snipBox.appendChild(box);
      });
      freshWhat.textContent = "「" + describe(t) + "」令牌" + (t.name ? "（" + t.name + "）" : "");
      fresh.hidden = false;
    }
    function render(tokens) {
      list.textContent = "";
      tokens.slice().reverse().forEach(function (t) {
        var li = el("li", "hs-item"); li.dataset.id = t.id;
        li.appendChild(el("span", "hs-scope hs-scope-" + t.scope, describe(t)));
        li.appendChild(el("span", "hs-item-name", t.name || "（没写备注）"));
        li.appendChild(el("span", "hs-item-meta", t.id + " · " + day(t.createdAt) + " 发 · " + day(t.expiresAt) + " 到期"));
        var b = el("button", "hs-btn hs-danger", "吊销"); b.type = "button"; b.setAttribute("aria-label", "吊销令牌 " + (t.name || t.id));
        b.addEventListener("click", function () { revoke(t, b); });
        li.appendChild(b); list.appendChild(li);
      });
    }
    function loadTokens() {
      return request(AUTH + "tokens", "GET").then(function (r) {
        if (dead) return;
        if (r.status === 503) { tok.hidden = false; form.hidden = true; list.hidden = true; say(tokMsg, "这台服务器还发不了令牌：没设 AUTH_SECRET。", true); return; }
        if (r.status !== 200 || !r.body || !Array.isArray(r.body.tokens)) return;   // 401 / 404：老的或换掉的认证服务，这一块不出现
        tok.hidden = false; form.hidden = false; list.hidden = false;
        render(r.body.tokens);
      });
    }
    function revoke(t, button) {
      if (!window.confirm("吊销「" + (t.name || t.id) + "」这个" + describe(t) + "令牌？\n用着它的代理会立刻被拒绝，吊销不能撤回。")) return;
      button.disabled = true;
      request(AUTH + "tokens/revoke", "POST", { tokenId: t.id }).then(function (r) {
        if (r.status !== 204) {
          button.disabled = false; say(tokMsg, why(r.status, r.body && r.body.error), true);
          if (r.status === 404) loadTokens();   // 已经不在了（别处吊销的 / 到期清掉的）：刷新列表
          return;
        }
        say(tokMsg, "已吊销。", false);
        loadTokens();
      });
    }
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var scope = (form.querySelector('input[name="hs-scope"]:checked') || {}).value || "write";
      mint.disabled = true; forget(); say(tokMsg, "");
      request(AUTH + "tokens", "POST", { scope: scope, name: name.value.trim() }).then(function (r) {
        mint.disabled = false;
        if (r.status !== 201 || !r.body || typeof r.body.token !== "string") { say(tokMsg, why(r.status, r.body && r.body.error), true); return; }
        name.value = "";
        reveal(r.body);
        loadTokens();
      });
    });
    done.addEventListener("click", forget);
    window.addEventListener("pagehide", forget);   // 离开这页就忘掉

    // ── 三张账号 / 设备卡共用的读写 ──
    function card(key, title) {
      var c = el("section", "hp-card hs-card"); c.dataset.card = key; c.hidden = true; c.appendChild(el("h3", "", title)); root.appendChild(c);
      return c;
    }
    function msgLine(parent) { var p = el("p", "hs-msg"); p.hidden = true; p.setAttribute("role", "status"); parent.appendChild(p); return p; }
    function option(parent, type, label, extra) {
      var lab = el("label", "hs-opt"), c = el("input"); c.type = type; if (extra) Object.keys(extra).forEach(function (k) { c[k] = extra[k]; });
      lab.appendChild(c); lab.appendChild(el("span", "", label)); parent.appendChild(lab);
      return c;
    }
    var repainters = [];
    function repaint() { repainters.forEach(function (f) { f(); }); }
    function loadAccount() {
      return request(CORE + "activity/settings", "GET").then(function (r) {
        if (dead) return;
        acct = r.ok && r.body && typeof r.body.version === "number" ? r.body : null;
        repaint();
      });
    }
    // 账号设置写回：整份带回 + If-Match "<version>"；412 重读并提示；409 与其余失败把 detail 原样写出来
    function putAccount(patch, msg) {
      if (busy || !acct) return;
      busy = true; repaint(); say(msg, "");
      request(CORE + "activity/settings", "PUT", accountDoc(acct, patch), { "If-Match": '"' + acct.version + '"' }).then(function (r) {
        busy = false;
        if (r.ok && r.body && typeof r.body.version === "number") { acct = r.body; repaint(); return; }
        if (r.status === 412) { loadAccount().then(function () { say(msg, "账号设置刚被别处改过，已刷新到最新；请再操作一次。", true); }); return; }
        repaint(); say(msg, (r.status === 409 ? "没打开：" : "保存失败：") + (r.body && typeof r.body.detail === "string" ? r.body.detail : "HTTP " + r.status), true);
      });
    }

    // ── AI 权限 ──
    var perm = card("permissions", "AI 权限"), permMsg = msgLine(perm);
    var swDirect = option(perm, "checkbox", "允许 agent 直接施加", { "data-key": "agentDirect.enabled" }), swWindows = option(perm, "checkbox", "可以直接施加窗口分类"), swRecords = option(perm, "checkbox", "可以直接增删改我的项目记录");
    swWindows.dataset.key = "agentDirect.windowsClassify"; swRecords.dataset.key = "agentDirect.honeycombRecords"; swDirect.dataset.key = "agentDirect.enabled";
    swWindows.parentNode.classList.add("hs-sub"); swRecords.parentNode.classList.add("hs-sub");
    var swRules = option(perm, "checkbox", "允许 AI 直接改分类规则"); swRules.dataset.key = "aiDirectRules";
    perm.appendChild(permMsg);
    repainters.push(function () {
      var d = (acct && acct.agentDirect) || {};
      [swDirect, swWindows, swRecords].forEach(function (c) { c.parentNode.hidden = !acct; });
      if (!busy) { swDirect.checked = d.enabled === true; swWindows.checked = d.windowsClassify === true; swRecords.checked = d.honeycombRecords === true; }
      swRules.parentNode.hidden = !rulesDoc; if (!busy) swRules.checked = !!rulesDoc && rulesDoc.aiDirectRules === true;
      [swDirect, swRules].forEach(function (c) { c.disabled = busy; });
      swWindows.disabled = swRecords.disabled = busy || !swDirect.checked;   // 总开关关着，分开关不可改
      perm.hidden = !acct && !rulesDoc;
    });
    swDirect.addEventListener("change", function () { putAccount({ agentDirect: { enabled: swDirect.checked } }, permMsg); });
    swWindows.addEventListener("change", function () { putAccount({ agentDirect: { windowsClassify: swWindows.checked } }, permMsg); });
    swRecords.addEventListener("change", function () { putAccount({ agentDirect: { honeycombRecords: swRecords.checked } }, permMsg); });
    swRules.addEventListener("change", function () {
      if (busy) return;
      busy = true; repaint(); say(permMsg, "");
      request(CORE + "detector/rules/ai-direct", "PUT", { enabled: swRules.checked }).then(function (r) {
        busy = false;
        if (r.ok && r.body && typeof r.body.aiDirectRules === "boolean") rulesDoc = Object.assign({}, rulesDoc, { aiDirectRules: r.body.aiDirectRules });
        else say(permMsg, "没改成：" + (r.body && typeof r.body.detail === "string" ? r.body.detail : "HTTP " + r.status), true);
        busy = false; swRules.checked = rulesDoc.aiDirectRules === true; repaint();
      });
    });

    // ── 分类（三级分类开关） ──
    var tier = card("tiers", "分类"), tierMsg = msgLine(tier);
    var swTier = option(tier, "checkbox", "三级分类");
    var TIER_NOTICE = "打开三级分类后，检测程序会多上传每段 ≥ 1 秒的窗口记录（程序名与脱敏标题，脱敏同段）。旧的自动记录会停止，旧规则会自动拆成两级。\n\n打开吗？";
    tier.appendChild(tierMsg);
    repainters.push(function () { tier.hidden = !acct; if (acct && !busy) swTier.checked = acct.tiers === true; swTier.disabled = busy; });
    swTier.addEventListener("change", function () {
      var want = swTier.checked;
      if (want && !window.confirm(TIER_NOTICE)) { swTier.checked = false; return; }
      putAccount({ tiers: want }, tierMsg);
    });

    // ── 活动检测（按设备） ──
    var det = card("detector", "活动检测"), detNote = el("p", "hs-msg"), detMsg = msgLine(det);
    var picker = el("select", "hs-picker"); picker.setAttribute("aria-label", "设备");
    var detForm = el("form", "hs-detform"); detForm.noValidate = true;
    det.appendChild(picker); det.appendChild(detNote); det.appendChild(detForm); det.appendChild(detMsg);
    var inputRow = el("div", "hs-group"), autoRow = el("div", "hs-group");
    var swInput = option(inputRow, "checkbox", "记录键盘和鼠标活动时间"), swAuto = option(autoRow, "checkbox", "允许 AI 管理进行中的任务");
    var INPUT_NOTICE = "打开前请看清楚：\n记什么：每 10 秒里有没有碰键盘或鼠标（鼠标在动也算）。\n不记什么：按了哪个键、打了什么字，一概不记。\n存在哪：只在本机的检测程序和你自己的蜂巢里。\n怎么关：随时关掉这个开关。\n\n打开吗？";
    swInput.addEventListener("change", function () { if (swInput.checked && !window.confirm(INPUT_NOTICE)) swInput.checked = false; });
    var privacy = el("fieldset", "hs-group"); privacy.appendChild(el("legend", "", "隐私清洗"));
    var radios = {}, checks = {}, lists = {}, listNull = {}, errs = {};
    function radioGroup(key, legend, opts) {
      var fs = el("fieldset", "hs-group"); fs.appendChild(el("legend", "", legend)); radios[key] = [];
      opts.forEach(function (o) { radios[key].push(option(fs, "radio", o[1], { name: "hs-" + key, value: o[0] })); });
      errs[key] = el("p", "hs-msg is-error"); errs[key].hidden = true; fs.appendChild(errs[key]); privacy.appendChild(fs);
    }
    function listBox(key, label, nullLabel) {
      var box = el("div", "hs-group");
      if (nullLabel) listNull[key] = option(box, "checkbox", nullLabel);
      box.appendChild(el("label", "hs-label", label));
      var t = el("textarea", "hs-list-area"); t.rows = 3; t.spellcheck = false; t.setAttribute("aria-label", label); lists[key] = t; box.appendChild(t);
      errs[key] = el("p", "hs-msg is-error"); errs[key].hidden = true; box.appendChild(errs[key]); privacy.appendChild(box);
      if (listNull[key]) listNull[key].addEventListener("change", function () { t.disabled = listNull[key].checked; });
    }
    function checkRow(key, label) { checks[key] = option(privacy, "checkbox", label); }
    radioGroup("privacy.paths", "标题里的文件路径", [["full", "只留文件名"], ["half", "留最后两级"], ["off", "原样（用户名仍按下面「用户名」处理）"]]);
    listBox("privacy.pathWhitelist", "路径白名单（正则，每行一条，最多 20 条）");
    radioGroup("privacy.titles", "窗口标题", [["keep", "保留（经上面各项处理后）"], ["pseudonymize", "换成代号，对照表只在本机"], ["drop", "不要标题，只留程序名"]]);
    checkRow("privacy.appOnly", "聊天、邮件、密码管理器只留程序名");
    listBox("privacy.appOnlyApps", "或者自己列（每行一个程序名）", "用这台电脑本机的名单（微信、QQ、钉钉、飞书、Slack、1Password……）");
    radioGroup("privacy.browser", "浏览器标签页", [["domain", "域名 + 页面标题"], ["full", "完整网址 + 页面标题"], ["off", "只留程序名"]]);
    [["queryStrings", "去掉网址的 ?查询串 和 #片段（只在「完整网址」时有用）"], ["emails", "邮箱"], ["phones", "电话"], ["addresses", "中文街道地址"], ["ips", "IP 地址"],
      ["usernames", "用户名、主机名"], ["longNumbers", "6 位以上的数字"]].forEach(function (p) { checkRow("privacy." + p[0], p[1]); });
    var forced = el("fieldset", "hs-group"); forced.appendChild(el("legend", "", "强制清洗"));
    ["密码", "密钥 / 令牌", "私钥", "银行卡号", "身份证号"].forEach(function (t) { option(forced, "checkbox", t, { checked: true, disabled: true }); });
    privacy.appendChild(forced);
    var actions = el("div", "hs-actions"), dirtyEl = el("span", "hs-label", "有没保存的改动"), resetBtn = el("button", "hs-btn", "恢复默认"), saveBtn = el("button", "hs-btn hs-primary", "保存");
    resetBtn.type = "button"; saveBtn.type = "submit"; dirtyEl.hidden = true;
    actions.appendChild(dirtyEl); actions.appendChild(resetBtn); actions.appendChild(saveBtn);
    detForm.appendChild(inputRow); detForm.appendChild(autoRow); detForm.appendChild(privacy); detForm.appendChild(actions);

    var devices = [], device = null, loaded = null, base = null, baseline = "", detBusy = false;
    function readForm() {
      var doc = JSON.parse(JSON.stringify(base || DEFAULTS));
      Object.keys(checks).forEach(function (k) { setPath(doc, k, checks[k].checked); });
      Object.keys(radios).forEach(function (k) { radios[k].forEach(function (r) { if (r.checked) setPath(doc, k, r.value); }); });
      Object.keys(lists).forEach(function (k) { setPath(doc, k, listNull[k] && listNull[k].checked ? null : lines(lists[k].value, k === "privacy.pathWhitelist")); });
      doc.autoTrack = swAuto.checked;
      if (doc.inputActivity !== undefined || swInput.checked) doc.inputActivity = swInput.checked;   // 文档里没有这个键、又没勾：不发
      return withPresence(doc);
    }
    function writeForm(doc) {
      Object.keys(checks).forEach(function (k) { checks[k].checked = getPath(doc, k) === true; });
      Object.keys(radios).forEach(function (k) { radios[k].forEach(function (r) { r.checked = getPath(doc, k) === r.value; }); });
      Object.keys(lists).forEach(function (k) { var v = getPath(doc, k); if (listNull[k]) { listNull[k].checked = v === null; lists[k].disabled = v === null; } lists[k].value = (v || []).join("\n"); });
      swAuto.checked = doc.autoTrack === true; swInput.checked = doc.inputActivity === true;
    }
    function detSync() {
      var dirty = !!base && JSON.stringify(readForm()) !== baseline;
      dirtyEl.hidden = !dirty;
      var has = !!(loaded && loaded.settings);
      saveBtn.disabled = detBusy || !base || !(dirty || !has);
      resetBtn.disabled = detBusy || !has; picker.disabled = detBusy;
    }
    function fillForm(body) {
      loaded = body; base = body.settings ? JSON.parse(JSON.stringify(body.settings)) : JSON.parse(JSON.stringify(DEFAULTS));
      ["segmentByTitle", "segmentByTitleApps", "autoTrack"].forEach(function (k) { if (base[k] === undefined) base[k] = DEFAULTS[k]; });
      writeForm(base); baseline = JSON.stringify(readForm());
      Object.keys(errs).forEach(function (k) { errs[k].hidden = true; });
      detForm.hidden = false; say(detNote, "");
      detRepaint(); detSync();
    }
    function detRepaint() {   // 三级分类打开：显示「键盘和鼠标」、藏起 autoTrack（旧路径）；关着反之
      var on = !!acct && acct.tiers === true;
      inputRow.hidden = !on; autoRow.hidden = on;
    }
    repainters.push(detRepaint);
    function detWhy(r) {   // 403 来自网关时体不是 JSON：r.body 可能是 null
      var detail = r && r.body && typeof r.body.detail === "string" ? r.body.detail : "";
      if (r && r.status === 403) return "服务器不让改（403）" + (detail ? "：" + detail : "") + "。设置只能在登录后的网页上改，设备令牌只能读。";
      return detail || "请求失败（HTTP " + (r ? r.status : 0) + "）";
    }
    function loadDevice(id) {
      device = id; detBusy = true; detSync(); say(detMsg, "");
      return request(CORE + "detector/settings?deviceId=" + encodeURIComponent(id), "GET").then(function (r) {
        detBusy = false;
        if (dead || id !== device) return;
        if (!r.ok) { detForm.hidden = true; base = null; say(detMsg, "读取设置失败：" + detWhy(r), true); detSync(); return; }
        fillForm(r.body);
      });
    }
    function loadDevices() {
      return request(CORE + "detector/devices", "GET").then(function (r) {
        if (dead) return;
        det.hidden = false;
        if (r.status === 404) { picker.hidden = true; detForm.hidden = true; say(detNote, "这个版本的后端还不支持在网页上改检测设置（需要 nexus-core v2.5）。"); return; }
        if (!r.ok) { picker.hidden = true; detForm.hidden = true; say(detMsg, "设备列表加载失败：" + detWhy(r), true); return; }
        devices = (r.body && r.body.devices) || [];
        picker.textContent = "";
        devices.forEach(function (d) { var seen = [d.lastUploadAt, d.lastFetchAt].filter(Boolean).sort().pop(); picker.appendChild(new Option(d.deviceId + " · " + (seen ? "最近活动 " + new Date(seen).toLocaleString() : "还没见过活动"), d.deviceId)); });
        picker.hidden = !devices.length;
        if (!devices.length) { detForm.hidden = true; say(detNote, "还没有设备。在电脑上装好 ai-detector、打开同步之后，它会出现在这里。"); return; }
        picker.value = devices[0].deviceId;
        return loadDevice(devices[0].deviceId);
      });
    }
    picker.addEventListener("change", function () {
      if (!dirtyEl.hidden && !window.confirm("这台设备的改动还没保存，换设备就丢了。继续？")) { picker.value = device; return; }
      loadDevice(picker.value);
    });
    detForm.addEventListener("input", detSync); detForm.addEventListener("change", detSync);
    detForm.addEventListener("submit", function (ev) {
      ev.preventDefault();
      if (detBusy || !base) return;
      say(detMsg, ""); var doc = readForm(), bad = validate(doc);
      Object.keys(errs).forEach(function (k) { errs[k].hidden = !bad[k]; errs[k].textContent = bad[k] || ""; });
      if (Object.keys(bad).length) { say(detMsg, "有几项要先改一下。", true); return; }
      detBusy = true; detSync();
      var id = device;
      request(CORE + "detector/settings?deviceId=" + encodeURIComponent(id), "PUT", doc).then(function (r) {
        detBusy = false;
        if (id !== device) return;
        if (r.ok) { fillForm(r.body); say(detMsg, "已保存。检测程序下一轮（最多 5 分钟）起按这份设置处理，已经上传的不会改。", false); return; }
        say(detMsg, "保存失败：" + detWhy(r), true); detSync();
      });
    });
    resetBtn.addEventListener("click", function () {
      if (detBusy || !window.confirm("删掉网页上给这台设备的设置？它会改回用本机的配置文件。")) return;
      detBusy = true; detSync(); say(detMsg, "");
      var id = device;
      request(CORE + "detector/settings?deviceId=" + encodeURIComponent(id), "DELETE").then(function (r) {
        detBusy = false;
        if (id !== device) return;
        if (!r.ok) { say(detMsg, "恢复默认失败：" + detWhy(r), true); detSync(); return; }
        fillForm({ deviceId: id, settings: null, updatedAt: null });
        say(detMsg, "已删掉网页上的设置，这台设备下一轮起用它本机的配置文件。", false);
      });
    });

    function loadRules() {
      return request(CORE + "detector/rules", "GET").then(function (r) {
        if (dead) return;
        rulesDoc = r.ok && r.body && typeof r.body.aiDirectRules === "boolean" ? r.body : null; repaint();
      });
    }

    root.appendChild(tier);   // 卡的顺序：令牌、AI 权限、活动检测、分类、私人文件夹、密码

    // ── 私人文件夹（路径来自员工的电脑：只 textContent，不进 title / href / class / id；id 只进请求体） ──
    var pf = el("section", "hp-card hs-card"); pf.dataset.card = "private-folders"; pf.hidden = true;
    pf.appendChild(el("h3", "", "私人文件夹"));
    var pfSwitchBox = el("div"), pfNotice = el("p", "hs-msg", "管理员没有开放私人文件夹"), pfList = el("ul", "hs-folders"), pfMsg = msgLine(pf);
    var pfAllowed = option(pfSwitchBox, "checkbox", "允许私人文件夹");
    pf.appendChild(pfSwitchBox); pf.appendChild(pfNotice); pf.appendChild(pfList); pf.appendChild(pfMsg);
    root.appendChild(pf);
    var pfBody = null, pfViewing = false, pfBusy = false;
    function pfPaint() {
      pf.hidden = !folderCardShown(pfBody, pfViewing);
      if (pf.hidden) return;
      pfSwitchBox.hidden = !pfViewing; if (!pfBusy) pfAllowed.checked = pfBody.allowed;   // 在途时留着人点的样子，读回来再以服务端为准
      pfAllowed.disabled = pfBusy;
      pfNotice.hidden = pfBody.allowed;
      pfList.textContent = "";
      pfBody.folders.forEach(function (f) {
        var li = el("li", "hs-item");
        li.appendChild(el("span", "hs-folder-path", String(f.path)));
        li.appendChild(el("span", "hs-label", folderStatusWord(f.status)));
        folderButtons(f.status, pfViewing).forEach(function (b) {
          var btn = el("button", "hs-btn", b.label); btn.type = "button"; btn.disabled = pfBusy;
          btn.addEventListener("click", function () {
            if (b.kind === "withdraw") pfSend("/withdraw", "POST", { id: f.id });
            else pfSend("/decision", "POST", { id: f.id, decision: b.kind });
          });
          li.appendChild(btn);
        });
        pfList.appendChild(li);
      });
    }
    function loadFolders() {
      return request(CORE + "agents/private-folders", "GET").then(function (r) {
        if (dead) return;
        var next = folderList(r);
        if (!next && pfBody) { pfPaint(); say(pfMsg, "清单没读到（HTTP " + (r ? r.status : 0) + "）", true); return; }   // 留着上一份，卡不凭空消失
        pfBody = next; pfPaint();
      });
    }
    function pfSend(suffix, method, body) {
      if (pfBusy) return;
      pfBusy = true; pfPaint(); say(pfMsg, "");
      request(CORE + "agents/private-folders" + suffix, method, body).then(function (r) {
        pfBusy = false;
        var failed = !r.ok ? (r.body && typeof r.body.detail === "string" ? r.body.detail : "HTTP " + r.status) : "";
        return loadFolders().then(function () { if (failed) say(pfMsg, failed, true); });
      });
    }
    pfAllowed.addEventListener("change", function () { pfSend("/allowed", "PUT", { allowed: pfAllowed.checked }); });

    // ── 员工已删除 / 改动记录（只在管理员看成员时；名字来自员工的数据：只 textContent，id 只进请求体） ──
    // 两张卡不在管理员看成员时连 DOM 里都没有：显示时才接进 root（排在「私人文件夹」后、「密码」前），藏起来就摘掉
    function lazyCard(key, title) { var c = el("section", "hp-card hs-card"); c.dataset.card = key; c.appendChild(el("h3", "", title)); return c; }
    function showCard(c, shown, before) { if (shown && !c.parentNode) root.insertBefore(c, before); else if (!shown && c.parentNode) root.removeChild(c); }
    var dl = lazyCard("deleted", "员工已删除"), dlList = el("ul", "hs-folders"), dlMsg = msgLine(dl);
    dl.insertBefore(dlList, dlMsg);
    var ch = lazyCard("changes", "改动记录"), chList = el("ul", "hs-folders");
    ch.appendChild(chList);
    var dlBody = null, dlBusy = false;
    function nameOf(type, id) {
      var kept = (dlBody || []).filter(function (x) { return x.objectType === type && x.objectId === id; })[0];
      return (o.nameOf && o.nameOf(type, id)) || (kept && kept.name) || null;   // 页面的树里有的用树里的，已删除的从清单里找
    }
    function emptyLine(list) { var li = el("li", "hs-item"); li.appendChild(el("span", "", "没有")); list.appendChild(li); }
    function dlPaint() {
      var shown = !!(pfViewing && dlBody);
      showCard(dl, shown, ch.parentNode || pw);
      if (!shown) return;
      dlList.textContent = "";
      if (!dlBody.length) emptyLine(dlList);
      dlBody.forEach(function (x) {
        var li = el("li", "hs-item");
        li.appendChild(el("span", "hs-scope", deletedKindWord(x.objectType)));
        var name = String(x.name || x.objectId);
        li.appendChild(el("span", "hs-item-name", name));
        if (x.parentName) li.appendChild(el("span", "hs-item-meta", String(x.parentName)));
        li.appendChild(el("span", "hs-item-meta", stampText(x.deletedAt)));
        [["恢复", "restore"], ["彻底清除", "purge"]].forEach(function (b) {
          var btn = el("button", b[1] === "purge" ? "hs-btn hs-danger" : "hs-btn", b[0]); btn.type = "button"; btn.disabled = dlBusy;
          btn.addEventListener("click", function () {
            if (b[1] === "purge" && !window.confirm("彻底清除「" + name + "」？\n清除后不能再恢复。")) return;
            dlSend(b[1], { objectType: x.objectType, objectId: x.objectId });
          });
          li.appendChild(btn);
        });
        dlList.appendChild(li);
      });
    }
    function chPaint(items) {
      var shown = !!(pfViewing && items);
      showCard(ch, shown, pw);
      if (!shown) return;
      chList.textContent = "";
      var rows = changeRows(items, nameOf);
      if (!rows.length) emptyLine(chList);
      rows.forEach(function (r) {
        var li = el("li", "hs-item");
        li.appendChild(el("span", "hs-item-meta", r.time)); li.appendChild(el("span", "hs-scope", r.who)); li.appendChild(el("span", "hs-label", r.what));
        r.values.forEach(function (v) { li.appendChild(el("span", "hs-item-name", v)); });
        chList.appendChild(li);
      });
    }
    function loadDeleted() {
      return request(CORE + "planner/deleted", "GET").then(function (r) {
        if (dead) return;
        dlBody = deletedList(r); dlPaint();
      });
    }
    function loadChanges() {
      return request(CORE + "planner/audit?limit=500", "GET").then(function (r) {
        if (dead) return;
        chPaint(r.ok && r.body && Array.isArray(r.body.items) ? r.body.items : null);
      });
    }
    function loadDeletedAndChanges() {
      if (pfViewing) return loadDeleted().then(loadChanges);
      dlBody = null; dlPaint(); chPaint(null);   // 不再看成员：两张卡收掉，不留上一个成员的清单
      return Promise.resolve();
    }
    function dlSend(action, body) {
      if (dlBusy) return;
      dlBusy = true; dlPaint(); say(dlMsg, "");
      request(CORE + "planner/deleted/" + action, "POST", body).then(function (r) {
        dlBusy = false;
        var failed = !r.ok ? (r.body && typeof r.body.detail === "string" ? r.body.detail : "HTTP " + r.status) : "";
        if (r.ok && action === "restore" && o.refreshTree) o.refreshTree();   // 恢复的东西（和连带恢复的父级）回到页面自己的数据里
        return loadDeletedAndChanges().then(function () { if (failed) say(dlMsg, failed, true); });
      });
    }

    // ── 密码（自己改；密码不存任何地方，每次尝试后清空） ──
    var pw = el("section", "hp-card hs-card"); pw.dataset.card = "password"; pw.hidden = true;
    pw.appendChild(el("h3", "", "密码"));
    var pwForm = el("form", "hs-pwform");
    function pwInput(label, autocomplete) {
      var i = el("input", "hs-pwfield"); i.type = "password"; i.autocomplete = autocomplete; i.placeholder = label; i.setAttribute("aria-label", label); i.required = true;
      pwForm.appendChild(i); return i;
    }
    var pwOld = pwInput("当前密码", "current-password"), pwNew = pwInput("新密码", "new-password");
    var pwGo = el("button", "hs-btn hs-primary", "修改密码"); pwGo.type = "submit"; pwForm.appendChild(pwGo);
    var pwMsg = msgLine(pw); pw.insertBefore(pwForm, pwMsg);
    root.appendChild(pw);
    pwForm.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var body = { old: pwOld.value, "new": pwNew.value };
      pwOld.value = ""; pwNew.value = ""; pwGo.disabled = true; say(pwMsg, "");
      request(AUTH + "password", "POST", body).then(function (r) {
        body = null; pwGo.disabled = false;
        if (r.status === 204) { location.href = BASE + "login/"; return; }   // 会话盐换了：重新登录
        say(pwMsg, passwordWhy(r.status, r.body && r.body.error), true);
      });
    });
    return {
      el: root,
      load: function () {
        request(AUTH + "me", "GET").then(function (r) {
          if (dead) return;
          // 管理员在看成员时令牌接口按管理员自己的会话答：只藏「Agent 令牌」、不请求它；me 读不到或没有 viewing：照常
          pfViewing = !!(r.ok && r.body && r.body.viewing);
          if (!pfViewing) loadTokens();
          loadFolders(); loadDeletedAndChanges();
          pw.hidden = !(r.ok && hasOwnAccount(r.body));
          loadAccount(); loadRules(); loadDevices();
        });
      },
      destroy: function () { dead = true; forget(); window.removeEventListener("pagehide", forget); }
    };
  };
})();
