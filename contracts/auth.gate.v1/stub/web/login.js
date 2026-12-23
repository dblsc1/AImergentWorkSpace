"use strict";

/**
 * auth.gate.v1 登录页的提交逻辑。原生 fetch，无框架，配套 index.html。
 *
 * 状态码分支严格照抄 ../contract.md 「POST /api/auth/login」一节和
 * ../auth_stub.py 的 _login 的真实行为，不臆造契约里没出现过的分支：
 *   204  口令正确 —— 无 body，Set-Cookie 已由浏览器处理，前端只管跳转
 *   401  账号或口令不正确
 *   400  Content-Length 不是合法整数，
 *        或请求体不是合法 JSON 对象——两种情况
 *        都落在同一个 400，前端发的本来就是合法 JSON，走到这里通常是
 *        传输环节出了问题，不必也无法区分子原因
 *   413  请求体超过 4096 字节 / Content-Length 为负
 *   403  （v1.10）口令对、但账号属于另一个端口：body 的 error 是 admin_account / employee_account，
 *        port 是对方端口号或 null
 *   429  同一 IP 错太多次，限一段时间（v1.1）
 *   其它非 2xx，或 fetch 本身抛异常（断网等）—— 契约里没有这些分支，
 *        一律给兜底文案，不猜测原因、不把原始 Error 对象展示给用户
 *
 * 关于 cookie：本文件从头到尾不读、不写、不检查 cookie。会话 cookie 由服务端
 * 经 Set-Cookie 下发，并且带 HttpOnly 属性（contract.md「换实现要满足什么」、
 * auth_stub.py 的 _set_cookie）。HttpOnly 意味着浏览器从一开始就不把
 * 这个 cookie 交给任何页面脚本（document.cookie 读不到它）——这是特意的安全
 * 设计：即便页面被注入一段恶意脚本（XSS），那段脚本也偷不到会话凭证。所以
 * "前端不碰 cookie" 不是本文件漏写了什么，而是这条本来就不该、也没有能力去做。
 *
 * 关于口令：口令只出现在下面这一次 fetch 调用的请求体里。不写 localStorage、
 * 不写 sessionStorage、不拼进 URL、不 console.log —— 这几个地方要么会被
 * 持久化到磁盘，要么可能被浏览器历史/同源脚本/日志采集器读到，把明文口令
 * 留在任何一处都是白白多开一个泄漏口子。
 */
(function () {
  /**
   * 站点前缀（gateway.v1）：整站挂在子路径下时（如 /Cockpit/），登录页在
   * <前缀>login/。登录页不注入顶栏脚本，所以前缀从自己的地址推：去掉末尾的
   * login/... 就是。所有请求与跳转都从它拼。
   */
  var BASE = window.location.pathname.replace(/login\/[^/]*$/, "") || "/";

  var form = document.getElementById("login-form");
  var passwordInput = document.getElementById("password");
  var usernameRow = document.getElementById("username-row");
  var usernameInput = document.getElementById("username");
  var accountsOn = false;
  var sharedOn = true;
  var submitButton = document.getElementById("submit");
  var errorBox = document.getElementById("error");

  function showError(message) {
    errorBox.textContent = message;
    errorBox.hidden = false;
  }

  function clearError() {
    errorBox.textContent = "";
    errorBox.hidden = true;
  }

  /**
   * 开放重定向防护。
   *
   * 为什么必须校验：如果直接把 URL 里的 ?next= 原样拿去跳转，任何人都能
   * 构造出 /login/?next=https://坏站点 这样的链接发给受害者。受害者点开的
   * 域名、TLS 证书、地址栏显示的都是这个站点本身——看起来百分之百可信，
   * 只有登录成功那一刻会被悄悄带去 next 指向的任意外部地址。这比一条
   * 来源不明的钓鱼链接更有欺骗性，因为它是从"自己人"（本站域名）发出的。
   *
   * 防护策略：只接受"明显是本站内部路径"的值——必须以单个 "/" 开头，
   * 且不能以 "//" 或 "/\" 开头。后两种前缀是浏览器 URL 解析的怪癖：
   * "//evil.com/x" 和 "/\evil.com/x" 都会被当成协议相对 URL，实际跳到
   * evil.com，是绕过"看起来像相对路径"这条检查的经典手法。任何不满足
   * 条件的输入，一律退回站内根路径 "/"，不尝试"修复"或"猜测"用户的意图。
   */
  function safeNext(raw) {
    if (typeof raw !== "string" || raw === "") return BASE;
    if (raw.charAt(0) !== "/") return BASE;
    if (raw.indexOf("//") === 0 || raw.indexOf("/\\") === 0) return BASE;
    // 挂在子路径下时只回本站（前缀内）的地址，同域名下别的站点不算自己人
    if (raw.indexOf(BASE) !== 0) return BASE;
    return raw;
  }

  function targetAfterLogin() {
    var params = new URLSearchParams(window.location.search);
    return safeNext(params.get("next"));
  }

  /**
   * 开了账号登录（v1.1）才显示「账号」一栏。问不到（换了不带这两个字段的认证
   * 服务、或者网络抖）就保持 v1 的只有口令的样子——那个样子至少共享口令能用。
   */
  function detectMode() {
    fetch(BASE + "api/auth/health", { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (h) {
        if (!h || h.accounts !== true) return;
        accountsOn = true;
        sharedOn = h.sharedPassword === true;
        usernameRow.hidden = false;
        document.getElementById("password-label").textContent = "密码";
        usernameInput.placeholder = sharedOn ? "用共享口令登录就留空" : "";
        usernameInput.focus();
      })
      .catch(function () {});
  }

  /**
   * v1.9：登录成功后问 api/auth/me。账号带 mustChangePassword（管理员定的密码）就换成改密码表单，
   * 否则照旧跳去 next。问不到（网络、非 200）就当没有标记——跳转，门后面自会拦。
   * 口令只放在 pendingUser / pendingPassword 这两个闭包变量里：不写存储、不写属性。
   */
  var pendingUser = "";
  var pendingPassword = "";
  var changeForm = document.getElementById("change-form");
  var oldRow = document.getElementById("old-row");
  var oldInput = document.getElementById("old-password");
  var newInput = document.getElementById("new-password");
  var againInput = document.getElementById("again-password");
  var changeButton = document.getElementById("change-submit");
  var heading = document.getElementById("heading");

  function askMe() {
    return fetch(BASE + "api/auth/me", { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .catch(function () { return null; });
  }

  function showChangeForm(username, password) {
    pendingUser = username;
    pendingPassword = password;
    clearError();
    form.hidden = true;
    changeForm.hidden = false;
    heading.textContent = "第一次登录，请设一个新密码";
    oldRow.hidden = password !== "";
    (password !== "" ? newInput : oldInput).focus();
  }

  function continueAfterLogin(username, password) {
    return askMe().then(function (me) {
      if (me && me.mustChangePassword === true) {
        showChangeForm(username, password);
        return;
      }
      window.location.href = targetAfterLogin();
    });
  }

  function clearChangeInputs() {
    oldInput.value = "";
    newInput.value = "";
    againInput.value = "";
  }

  function changeErrorLine(status, code) {
    if (status === 429) return "错的次数太多，请过一刻钟再试。";
    if (code === "weak_password") return "密码至少 8 位";
    if (code === "same_password") return "新密码不能和原来的一样";
    if (code === "wrong_password") return "当前密码不对";
    return "修改失败，请稍后重试。";
  }

  changeForm.addEventListener("submit", function (event) {
    event.preventDefault();
    clearError();
    var oldPassword = pendingPassword !== "" ? pendingPassword : oldInput.value;
    var fresh = newInput.value;
    var again = againInput.value;
    clearChangeInputs();
    if (fresh !== again) {
      showError("两次输入的新密码不一样。");
      return;
    }
    changeButton.disabled = true;
    fetch(BASE + "api/auth/password", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ old: oldPassword, new: fresh }),
    }).then(
      function (response) {
        if (response.status === 204) {
          pendingPassword = "";
          // 回到登录表单再登录：这一步要是没成（断网、限次），人看到的是登录表单，不是已经没有当前密码可填的改密码表单。
          changeForm.hidden = true;
          form.hidden = false;
          heading.textContent = "登录";
          return submitLogin(pendingUser, fresh);
        }
        return response.json().catch(function () { return {}; }).then(function (body) {
          showError(changeErrorLine(response.status, body && body.error));
        });
      },
      function () { showError("网络异常，请检查连接后重试。"); }
    ).finally(function () {
      changeButton.disabled = false;
    });
  });

  /** v1.10：登错端口的一行字。端口号必须是整数才拼地址，地址只当文本放进去（showError 用 textContent）。 */
  function wrongPortLine(username, body) {
    var admin = body.error === "admin_account";
    if (!admin && body.error !== "employee_account") return "登录失败，请稍后重试。";
    var line = admin ? username + " 是管理员账号，请到管理端口登录"
      : username ? username + " 是员工账号，请到员工端口登录"
        : "共享口令不能登录管理端口，请到员工端口登录";
    var port = body.port;
    if (typeof port === "number" && Number.isInteger(port) && port >= 1 && port <= 65535) {
      line += "：" + window.location.protocol + "//" + window.location.hostname + ":" + port + BASE + (admin ? "admin/" : "");
    }
    return line;
  }

  function submitLogin(username, password) {
    return fetch(BASE + "api/auth/login", {
      method: "POST",
      // same-origin：把本站已有的 cookie 带上、并允许服务端这次的
      // Set-Cookie 被浏览器写入——不是前端去处理 cookie，是让浏览器
      // 按标准 HTTP 语义自己处理。
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(username ? { username: username, password: password } : { password: password }),
    }).then(
      function (response) {
        if (response.status === 204) {
          return continueAfterLogin(username, password);
        }
        if (response.status === 401) {
          showError(accountsOn ? "账号或密码不对，请重新输入。" : "口令不对，请重新输入。");
          return;
        }
        if (response.status === 400) {
          showError("请求格式有误，请刷新页面后重试。");
          return;
        }
        if (response.status === 429) {
          showError("错的次数太多，请过一刻钟再试。");
          return;
        }
        if (response.status === 413) {
          showError("输入内容过长，请检查后重试。");
          return;
        }
        if (response.status === 403) {
          // v1.10：口令对、但账号属于另一个端口
          return response.json().catch(function () { return {}; }).then(function (body) {
            showError(wrongPortLine(username, body || {}));
          });
        }
        // 契约四个状态码之外的任何响应：不猜测原因，只给兜底文案。
        showError("登录失败，请稍后重试。");
      },
      function () {
        // fetch 本身失败（断网、服务未起、CORS 之类）：不把原始 Error
        // 对象展示给用户——那对普通用户没有意义，还可能带出内部实现细节。
        showError("网络异常，请检查连接后重试。");
      }
    );
  }

  detectMode();

  // 带着管理员设的密码的会话还在（上次没改完就关了页面）：直接显示改密码表单，要自己再输当前密码
  askMe().then(function (me) {
    if (me && me.mustChangePassword === true && me.user) showChangeForm(me.user.name || "", "");
  });

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    clearError();

    var password = passwordInput.value;
    var username = accountsOn ? usernameInput.value.trim() : "";
    if (accountsOn && !sharedOn && !username) {
      showError("请填账号。");
      usernameInput.focus();
      return;
    }

    // 防连点：请求在途时禁用按钮，避免同一次提交被并发发出好几次请求
    // （对一个只认"对/不对"的共享口令门来说，连点没有任何好处，只会
    // 白白多打几次 401/204）。
    submitButton.disabled = true;
    submitLogin(username, password).finally(function () {
      submitButton.disabled = false;
    });
  });
})();
