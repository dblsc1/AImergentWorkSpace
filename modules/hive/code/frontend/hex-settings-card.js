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
  // 账号设置的一个权限开关改动 → 要 PUT 的整份文档（服务端字段 version / tiersSince 不带；其余键原样带回）
  function permissionDoc(acct, patch) {
    var doc = JSON.parse(JSON.stringify(acct));
    delete doc.version; delete doc.tiersSince;
    doc.agentDirect = Object.assign({}, doc.agentDirect, patch);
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
  var S = { SCOPE_NAME: SCOPE_NAME, snippets: snippets, day: day, describe: describe, permissionDoc: permissionDoc, why: why };
  if (typeof module !== "undefined" && module.exports) { module.exports = S; return; }
  window.HexSettingsCard = S;

  // ── DOM ──
  function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; }

  // o: {base}（站点前缀，缺省 self.HONEYCOMB_BASE）
  S.create = function (o) {
    var BASE = (o && o.base) || (typeof self !== "undefined" && self.HONEYCOMB_BASE) || "/";
    var AUTH = BASE + "api/auth/", CORE = BASE + "api/core/";
    var dead = false, secret = "", acct = null, rulesDoc = null, busy = false;
    var root = el("section", "hp-card hs-card"); root.dataset.card = "settings"; root.appendChild(el("h3", "", "设置"));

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
    var tok = el("div", "hs-block"); tok.dataset.block = "tokens"; tok.hidden = true;
    tok.appendChild(el("h4", "", "Agent 令牌"));
    var form = el("form", "hs-form"), scopes = el("div", "hs-scopes");
    ["report", "read", "write"].forEach(function (k) {
      var lab = el("label", "hs-opt"), r = el("input"); r.type = "radio"; r.name = "hs-scope"; r.value = k; r.checked = k === "read";
      lab.appendChild(r); lab.appendChild(el("span", "", SCOPE_NAME[k])); scopes.appendChild(lab);
    });
    var name = el("input", "hs-name"); name.type = "text"; name.maxLength = 60; name.placeholder = "备注"; name.setAttribute("aria-label", "备注");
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
      var scope = (form.querySelector('input[name="hs-scope"]:checked') || {}).value || "read";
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

    // ── 活动检测的权限 ──
    var perm = el("div", "hs-block"); perm.dataset.block = "permissions"; perm.hidden = true;
    perm.appendChild(el("h4", "", "活动检测的权限"));
    var permMsg = el("p", "hs-msg"); permMsg.hidden = true; permMsg.setAttribute("role", "status");
    function sw(key, label, sub) {
      var lab = el("label", "hs-opt" + (sub ? " hs-sub" : "")), c = el("input"); c.type = "checkbox"; c.dataset.key = key;
      lab.appendChild(c); lab.appendChild(el("span", "", label)); perm.appendChild(lab);
      return c;
    }
    var swDirect = sw("agentDirect.enabled", "允许 agent 直接施加");
    var swWindows = sw("agentDirect.windowsClassify", "可以直接施加窗口分类", true);
    var swRecords = sw("agentDirect.honeycombRecords", "可以直接增删改我的项目记录", true);
    var swRules = sw("aiDirectRules", "允许 AI 直接改分类规则");
    perm.appendChild(permMsg); root.appendChild(perm);

    function paint() {
      var d = (acct && acct.agentDirect) || {};
      [swDirect, swWindows, swRecords].forEach(function (c) { c.parentNode.hidden = !acct; });
      swDirect.checked = d.enabled === true; swWindows.checked = d.windowsClassify === true; swRecords.checked = d.honeycombRecords === true;
      swRules.parentNode.hidden = !rulesDoc; swRules.checked = !!rulesDoc && rulesDoc.aiDirectRules === true;
      lock();
      perm.hidden = !acct && !rulesDoc;
    }
    function lock() {   // 请求在路上只锁、不重置勾选（结果回来再按服务端的画）
      [swDirect, swRules].forEach(function (c) { c.disabled = busy; });
      swWindows.disabled = swRecords.disabled = busy || !swDirect.checked;   // 总开关关着，分开关不可改
    }
    function loadPermissions() {
      return Promise.all([request(CORE + "activity/settings", "GET"), request(CORE + "detector/rules", "GET")]).then(function (r) {
        if (dead) return;
        acct = r[0].ok && r[0].body && typeof r[0].body.version === "number" ? r[0].body : null;
        rulesDoc = r[1].ok && r[1].body && typeof r[1].body.aiDirectRules === "boolean" ? r[1].body : null;
        paint();
      });
    }
    function put(call) {
      if (busy) return;
      busy = true; lock(); say(permMsg, "");
      call.then(function (r) {
        busy = false;
        if (r.status === 412) { loadPermissions().then(function () { say(permMsg, "账号设置刚被别处改过，已刷新到最新；请再操作一次。", true); }); return; }
        if (!r.ok) { paint(); say(permMsg, (r.status === 409 ? "没打开：" : "保存失败：") + (r.body && typeof r.body.detail === "string" ? r.body.detail : "HTTP " + r.status), true); return; }
        paint();
      });
    }
    function setDirect(patch) {
      put(request(CORE + "activity/settings", "PUT", permissionDoc(acct, patch), { "If-Match": '"' + acct.version + '"' }).then(function (r) {
        if (r.ok && r.body && typeof r.body.version === "number") acct = r.body;
        return r;
      }));
    }
    swDirect.addEventListener("change", function () { setDirect({ enabled: swDirect.checked }); });
    swWindows.addEventListener("change", function () { setDirect({ windowsClassify: swWindows.checked }); });
    swRecords.addEventListener("change", function () { setDirect({ honeycombRecords: swRecords.checked }); });
    swRules.addEventListener("change", function () {
      put(request(CORE + "detector/rules/ai-direct", "PUT", { enabled: swRules.checked }).then(function (r) {
        if (r.ok && r.body && typeof r.body.aiDirectRules === "boolean") rulesDoc = Object.assign({}, rulesDoc, { aiDirectRules: r.body.aiDirectRules });
        return r;
      }));
    });

    return {
      el: root,
      load: function () { loadTokens(); loadPermissions(); },
      destroy: function () { dead = true; forget(); window.removeEventListener("pagehide", forget); }
    };
  };
})();
