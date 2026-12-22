#!/usr/bin/env python3
"""从 module.yaml / stub.yaml 生成 compose 与 nginx 配置。

只被 install.py 的 add 命令延迟导入 —— list/plan/doctor 不该为 pyyaml 付账。

## 设计约束

**生成物是给人读的。** 不是中间产物，用户会打开它、改它、拿它排障。
所以生成的 YAML 带中文注释，说明每段是从哪个清单来的、为什么长这样。
一个没法读的生成物等于一个黑盒，排障时会逼人去读生成器。

## 两种清单

    modules/<名>/module.yaml        模块怎么跑
    contracts/<id>/stub/stub.yaml   占位实现怎么跑

后者缺失时**硬失败**并说明要写什么字段，不猜。
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml


class BadManifest(Exception):
    pass


def _load(p: Path) -> dict:
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise BadManifest(f"{p} 不是合法 YAML：{e}") from e
    if not isinstance(data, dict):
        raise BadManifest(f"{p} 顶层必须是映射")
    return data


def _req(d: dict, key: str, where: Path):
    if key not in d:
        raise BadManifest(f"{where} 缺字段 `{key}`")
    return d[key]


PETS_VOLUME = "honeycomb_pets_data"


def _statics(manifest: dict, base: str, where: Path) -> list[dict]:
    """清单里的 `static:` 列表 → 挂载与 location 需要的全部信息。

    每项：prefix（URL 前缀，/ 开头 / 结尾）、root（相对清单所在目录）、
    index（缺省 index.html）、gated、home（`/` 跳到这里，全站至多一个）、
    nav（顶栏页签的文字；缺省不出页签）、timer（顶栏计时芯片点过去的页面）。
    """
    out = []
    for st in manifest.get("static") or []:
        prefix = str(_req(st, "prefix", where))
        if not (prefix.startswith("/") and prefix.endswith("/")) or prefix == "/":
            raise BadManifest(f"{where} 的 static.prefix 必须形如 /名字/，收到 {prefix!r}")
        out.append({
            "prefix": prefix,
            "src": f"{base}/{_req(st, 'root', where)}",
            "dir": "/usr/share/nginx/html" + prefix.rstrip("/"),
            "index": st.get("index", "index.html"),
            "gated": bool(st.get("gated")),
            "home": bool(st.get("home")),
            "nav": st.get("nav"),
            "timer": bool(st.get("timer")),
        })
    return out


def _retired_pages(manifest: dict, where: Path) -> list[dict]:
    """清单里的 `retired_pages:`：退役的页面前缀 → 要 302 去的页面（gateway.v1 第十二节）。"""
    out = []
    for r in manifest.get("retired_pages") or []:
        for key in ("prefix", "to"):
            v = str(_req(r, key, where))
            if not (v.startswith("/") and v.endswith("/")) or v == "/":
                raise BadManifest(f"{where} 的 retired_pages.{key} 必须形如 /名字/，收到 {v!r}")
        out.append({"prefix": str(r["prefix"]), "to": str(r["to"])})
    return out


def emit(root: Path, plan: dict, out: Path) -> tuple[list[Path], dict]:
    """返回 (生成的文件, 额外元数据)。

    元数据里的 tabs / requires 要读 module.yaml，所以只在这条已经依赖 pyyaml 的
    路径上算。零依赖的 plan/list 不该为它们付账。

    tabs 是给前端用的：用户只勾了 ring，顶栏就不该出现点了跳 404 的死页签。
    所以「装了什么」这件事必须有一份机器可读的事实，就是 installed.json。
    """
    services: dict[str, dict] = {}
    req_set: set[str] = set()
    tabs: list[dict] = []
    routes: list[dict] = []
    statics: list[dict] = []     # 静态目录：挂进 web，由 nginx 直接 serve
    retired: list[dict] = []     # 退役的页面前缀：302 到别处，不挂目录
    needs_mongo = False
    sources: list[str] = []
    extra_nets: list[str] = []   # 模块声明的额外网络（如 honeycomb-agent-net，gateway.v1 第八节）
    lazy: set[str] = set()       # 网关运行期才解析的上游：网关不等它健康、缺了照常起
    named_volumes: list[str] = []

    # ── 模块 ───────────────────────────────────────────────────
    for name in plan["modules"]:
        mf = root / "modules" / name / "module.yaml"
        if not mf.is_file():
            raise BadManifest(
                f"模块 {name} 没有 module.yaml —— 它能被当依赖引用，但不能直接装。\n"
                f"要装它得先写 {mf.relative_to(root)}（照 modules/nexus-core/module.yaml 的形状）"
            )
        m = _load(mf)
        sources.append(str(mf.relative_to(root)))
        mine = _statics(m, f"modules/{name}", mf)
        statics += mine
        retired += _retired_pages(m, mf)
        if m.get("kind") == "static":
            # 纯前端：没有进程可起，只有一个目录要挂。顶栏据此出页签；没有声明 nav 的（页面已退役）不出页签、也不进 meta。
            if any(st.get("nav") for st in mine):
                tabs.append({"module": name, "label": str(m.get("summary", name)).split("。")[0]})
            continue
        svc = _req(m, "service", mf)
        sname = m.get("name", name)

        entry: dict = {}
        if "build" in svc:
            # 构建上下文相对 module.yaml 所在目录；compose 文件在 deploy/generated/，
            # 所以要往上退两级再进 modules/。**不复制代码**是这套结构的要点。
            entry["build"] = {"context": f"../../modules/{name}/{svc['build']}"}
            # 每次 up 都按源码构建：机器上已有同名镜像（旧版、另一套部署）时，
            # 不加它 compose 会不声不响地拿那个镜像跑。
            entry["pull_policy"] = "build"
        if "image" in svc:
            entry["image"] = svc["image"]
        if svc.get("env"):
            entry["environment"] = dict(svc["env"])
        hc = svc.get("healthcheck")
        port = svc.get("port")
        if hc and port:
            entry["healthcheck"] = {
                "test": ["CMD", "python", "-c",
                         "import urllib.request,sys; sys.exit(0 if urllib.request."
                         f"urlopen('http://127.0.0.1:{port}{hc}').status==200 else 1)"],
                "interval": "10s", "timeout": "5s", "retries": 5, "start_period": "15s",
            }
        entry["restart"] = "unless-stopped"
        # profiles: 可选服务（缺省不起；.env 设 COMPOSE_PROFILES=<名> 才起）。聊天后端 2026-10-14 起就是这样。
        if svc.get("profiles"):
            entry["profiles"] = list(svc["profiles"])
        # isolated: 不上 honeycomb-net（够不着 nexus-core / auth / mongo），只在自己声明的网络上。
        # 聊天后端就是这样：它读数据只能经 MCP（agent.chat.v1 第七节）。
        entry["networks"] = [] if svc.get("isolated") else ["honeycomb-net"]
        # 模块自己的数据放 named volume（同占位件的写法 "卷名:/容器内路径"），名字进顶层 volumes。
        for v in svc.get("volumes") or []:
            entry.setdefault("volumes", []).append(v)
            named_volumes.append(v.split(":", 1)[0])
        for net in svc.get("networks") or []:
            entry["networks"].append(net)
            if net not in extra_nets:
                extra_nets.append(net)

        reqs = svc.get("requires") or []
        req_set.update(reqs)
        if "mongo" in reqs:
            needs_mongo = True
            entry["depends_on"] = {"mongo": {"condition": "service_healthy"}}

        services[sname] = entry
        for r in m.get("routes") or []:
            routes.append({**r, "service": sname, "port": port})
            if r.get("bridge"):
                lazy.add(sname)

    module_services = set(services)

    # ── 登录门：声明了 gated 就必须真有门 ─────────────────────
    #
    # 2026-09-17 实测的 fail-open bug：nexus-core 的 module.yaml 声明
    # `gated: true`，但因为没有任何模块 consumes auth.gate.v1，生成的 nginx
    # 里一条 auth_request 都没有 —— /api/core/ 直接裸奔，而且**没有任何报错**。
    #
    # 修法是**往安全那一侧失败**：有 gated 路由就自动把门的占位件装上并响亮告知；
    # 连提供方都找不到就硬失败。绝不允许"声明了要门、生成出来没门、还一声不响"。
    stub_ids = list(plan["stubs"])
    needs_gate = any(r.get("gated") for r in routes + statics)
    auto_gate: str | None = None
    if needs_gate and not any(c.startswith("auth.gate") for c in stub_ids):
        found = sorted(
            d.name for d in (root / "contracts").glob("auth.gate.*")
            if (d / "stub" / "stub.yaml").is_file()
        )
        if not found:
            raise BadManifest(
                "有路由声明了 gated: true，但找不到任何 auth.gate.* 的提供方。\n"
                "  → 要么在 contracts/auth.gate.v1/stub/ 放一个占位实现（带 stub.yaml），\n"
                "     要么把那些路由的 gated 改成 false。\n"
                "**不会给你生成一个没有门的配置** —— 声明了要保护却没保护，"
                "比直接不保护更危险，因为你以为它保护了。"
            )
        auto_gate = found[0]
        stub_ids.append(auto_gate)

    # ── 占位实现 ───────────────────────────────────────────────
    for cid in stub_ids:
        sf = root / "contracts" / cid / "stub" / "stub.yaml"
        if not sf.is_file():
            raise BadManifest(
                f"契约 {cid} 有 stub/ 但没有 stub.yaml，不知道怎么把它跑起来。\n"
                f"写 {sf.relative_to(root)}，字段：\n"
                "    service: {name, image, command, port, healthcheck, env}\n"
                "    routes:  [{prefix, upstream, gated}]\n"
                "（照 contracts/auth.gate.v1/stub/stub.yaml）"
            )
        s = _load(sf)
        sources.append(str(sf.relative_to(root)))
        statics += _statics(s, f"contracts/{cid}/stub", sf)
        svc = _req(s, "service", sf)
        sname = svc.get("name") or cid.split(".")[0]
        port = svc.get("port")
        entry = {
            "image": _req(svc, "image", sf),
            "restart": "unless-stopped",
            "networks": ["honeycomb-net"],
            # 占位件是**源码挂载只读**跑的，不 build 镜像：
            # 它的全部意义是"改一行就生效、不需要构建步骤"。
            "volumes": [f"../../contracts/{cid}/stub:/app:ro"],
        }
        # 占位件自己的数据（如账号文件）放 named volume，名字进顶层 volumes 声明。
        for v in svc.get("volumes") or []:
            entry["volumes"].append(v)
            named_volumes.append(v.split(":", 1)[0])
        if "command" in svc:
            entry["command"] = svc["command"]
        if svc.get("env"):
            entry["environment"] = dict(svc["env"])
        if svc.get("healthcheck") and port:
            entry["healthcheck"] = {
                "test": ["CMD", "python", "-c",
                         "import urllib.request,sys; sys.exit(0 if urllib.request."
                         f"urlopen('http://127.0.0.1:{port}{svc['healthcheck']}').status==200 else 1)"],
                "interval": "10s", "timeout": "5s", "retries": 5, "start_period": "10s",
            }
        services[sname] = entry
        for r in s.get("routes") or []:
            routes.append({**r, "service": sname, "port": port})

    stub_names = set(services) - module_services

    # ── 基础设施 ───────────────────────────────────────────────
    if needs_mongo:
        services["mongo"] = {
            "image": "mongo:7",
            "restart": "unless-stopped",
            "networks": ["honeycomb-net"],
            "volumes": ["honeycomb_mongo_data:/data/db"],
            "healthcheck": {
                "test": ["CMD", "mongosh", "--quiet", "--eval",
                         "db.adminCommand('ping').ok"],
                "interval": "10s", "timeout": "5s", "retries": 5, "start_period": "20s",
            },
        }

    gate = needs_gate          # 到这里提供方一定存在（上面要么装上了要么已硬失败）

    def _mount(st: dict) -> str:
        # 登录页可被部署方整个换掉（contracts/gateway.v1 的 HONEYCOMB_LOGIN_DIR）。
        src = f"../../{st['src']}"
        if st["prefix"] == "/login/":
            src = "${HONEYCOMB_LOGIN_DIR:-" + src + "}"
        return f"{src}:{st['dir']}:ro"

    web_env = {
        "AUTH_UPSTREAM": "${AUTH_UPSTREAM:-auth:8010}",
        # 站点前缀（gateway.v1），以 / 开头、以 / 结尾，如 /Cockpit/。
        "HONEYCOMB_BASE_PATH": "${HONEYCOMB_BASE_PATH:-/}",
        # 本机请求标记（gateway.v1 第十节）；前面有同机反代时设 false。
        "HONEYCOMB_SAME_HOST_TRUSTED": "${HONEYCOMB_SAME_HOST_TRUSTED:-true}",
    }
    for r in routes:  # 可由 .env 换掉的上游（如 AGENT_UPSTREAM，gateway.v1 第八节）
        if r.get("upstreamEnv"):
            # 缺省空：可选服务（内置聊天）没开时不能让网关去 DNS 里找 <服务名>（gateway.v1 第八节，v0.4）
            web_env[r["upstreamEnv"]] = f"${{{r['upstreamEnv']}:-}}"
    web_env["NGINX_ENVSUBST_FILTER"] = "^(" + "|".join(
        [k for k in web_env if not k.startswith("HONEYCOMB_")] + ["HONEYCOMB_"]) + ")"

    services["web"] = {
        "image": "nginx:alpine",
        "restart": "unless-stopped",
        "networks": ["honeycomb-net", *extra_nets],
        # 只有 web 映射宿主端口。默认绑回环 —— 要暴露得自己显式改，
        # 而不是装完就已经在公网上了。
        "ports": ["${HONEYCOMB_BIND:-127.0.0.1:8800}:80"],
        # 网关对外冻结的接口见 contracts/gateway.v1/contract.md。
        "environment": web_env,
        # 静态目录只读挂载，不复制代码：改前端去模块目录改，刷新即生效。
        "volumes": [
            "./nginx/templates/default.conf.template:/etc/nginx/templates/default.conf.template:ro",
            "${HONEYCOMB_EXTRA_ROUTES_DIR:-../nginx/extra}:/etc/nginx/templates/extra:ro",
            "../../modules/nginx-docker/nginx:/etc/nginx/honeycomb:ro",
            "../../modules/nginx-docker/nginx/same-host.sh:/docker-entrypoint.d/15-honeycomb-same-host.sh:ro",
            "../../modules/nginx-docker/static:/usr/share/nginx/html/__cockpit:ro",
        ] + [_mount(st) for st in statics] + (
            # 蜂巢页的宠物素材卷（desktop.pet.v1「三」）：装了 hive 才有
            [f"{PETS_VOLUME}:/usr/share/nginx/html/hive-pets:ro"] if any(st["prefix"] == "/hive/" for st in statics) else []),
        # 占位件的依赖是可选的：部署方用 override 把它关掉（profiles），
        # 换成自己的认证服务时网关照常起（contracts/gateway.v1）。
        "depends_on": {
            s: {"condition": "service_healthy", **({"required": False} if s in stub_names else {})}
            for s, v in services.items() if "healthcheck" in v and s not in lazy
        },
    }

    if any(st["prefix"] == "/hive/" for st in statics):
        # 宠物素材一次性下载（desktop.pet.v1「三·2」）：下完退出，web 不等它，再 up 时重跑并跳过已下的
        services["pets-download"] = {
            "profiles": ["pets"],
            "image": "node:22-alpine",
            "restart": "no",
            "command": ["node", "/app/download-server.js"],
            "volumes": ["../../modules/desktop-pet:/app:ro", f"{PETS_VOLUME}:/pets"],
        }

    out.mkdir(parents=True, exist_ok=True)
    (out / "nginx" / "templates").mkdir(parents=True, exist_ok=True)

    header = (
        "# ⚠ 本文件由 install.sh 生成，改了会被下次 add 覆盖。\n"
        "# 要长期改就改上游清单：\n"
        + "".join(f"#   {s}\n" for s in sources)
        + "#\n# 起：docker compose up -d      停：docker compose down\n"
        "# 数据在 named volume honeycomb_mongo_data；down -v 会**连数据一起删**。\n\n"
    )
    compose = {
        # 项目名留 env 覆盖点。写死会堵掉 compose 原生的项目名覆盖，而同一台机器上
        # 如果已经跑着另一套同名 honeycomb，`up` **不报错**就把它的容器换掉了。
        "name": "${HONEYCOMB_PROJECT:-honeycomb}",
        # 额外网络按 compose 惯例解析成 <项目名>_<键>，同机两套部署互不相通（gateway.v1 第八节）。
        "networks": {n: {"driver": "bridge"} for n in ["honeycomb-net", *extra_nets]},
        "services": services,
    }
    if any(st["prefix"] == "/hive/" for st in statics):
        named_volumes.append(PETS_VOLUME)
    if needs_mongo:
        named_volumes.insert(0, "honeycomb_mongo_data")
    if named_volumes:
        compose["volumes"] = {v: None for v in named_volumes}

    cf = out / "docker-compose.yml"
    cf.write_text(
        header + yaml.safe_dump(compose, allow_unicode=True, sort_keys=False, default_flow_style=False),
        encoding="utf-8",
    )

    nf = out / "nginx" / "templates" / "default.conf.template"
    nf.write_text(_nginx(routes, statics, gate, sources, retired), encoding="utf-8")
    meta = {"requires": sorted(req_set), "tabs": tabs, "stubs": stub_ids}
    if auto_gate:
        meta["auto_included"] = [auto_gate]
    return [cf, nf], meta


def _nav_json(statics: list[dict], home: str | None) -> str:
    """顶栏页签配置（注入页面的 window.HONEYCOMB_NAV）：装了什么前端就有什么页签。"""
    tabs = [{"href": st["prefix"], "label": str(st["nav"])} for st in statics if st.get("nav")]
    timer = next((st["prefix"] for st in statics if st.get("timer")), None)
    nav = json.dumps({"home": home or "/", "timer": timer, "tabs": tabs},
                     ensure_ascii=False, separators=(",", ":"))
    if "'" in nav or "$" in nav:
        raise BadManifest(f"顶栏页签文字里不能有 ' 或 $：{nav}")
    # 路径挂到站点前缀下：模板渲染时 envsubst 把它换成字面量
    return nav.replace('"/', '"' + BASE)


#: 站点前缀在 nginx 模板里的写法（envsubst 渲染成字面量；location 路径不接受变量）。
BASE = "${HONEYCOMB_BASE_PATH}"


def _b(path: str) -> str:
    """站内绝对路径 → 挂在站点前缀下。"""
    return BASE + path.lstrip("/")


def _bridge_route(i: int, r: dict, gate: bool) -> list[str]:
    """AI 桥那种路由（gateway.v1 第八节，清单里 `bridge: true`）：过门、清掉转发的 Cookie 与
    Authorization、关缓冲（SSE）、上游运行期解析（server 级 resolver）——服务缺了网关照常起，
    这条回 502。改路径与 proxy_redirect 同普通路由。"""
    if not (gate and r.get("gated")):
        raise BadManifest(f"路由 {r['prefix']} 声明了 bridge: true，必须同时 gated: true（gateway.v1 第八节）")
    env = r.get("upstreamEnv")
    target = "${" + env + "}" if env else f"{r['service']}:{r['port']}"
    return [
        "",
        f"    # {r['prefix']}：AI 桥路由（gateway.v1 第八节），上游运行期解析。",
        f"    location {_b(r['prefix'])} {{",
        "        include /etc/nginx/honeycomb/gate.inc;",
        f'        set $honeycomb_up_{i} "{target}";',
        *([f'        if ($honeycomb_up_{i} = "") {{ set $honeycomb_up_{i} "127.0.0.1:1"; }}   # 缺省空 = 没开：不交给 DNS，门之后回 502'] if env else []),
        f"        rewrite (?s)^\\Q{_b(r['prefix'])}\\E(.*)$ {r.get('upstream', r['prefix'])}$1 break;",
        f"        proxy_pass http://$honeycomb_up_{i};",
        f"        proxy_redirect http://{target}{r.get('upstream', r['prefix'])} {_b(r['prefix'])};",
        "        proxy_set_header Host $host;",
        "        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
        '        proxy_set_header Cookie "";',
        '        proxy_set_header Authorization "";',
        "        proxy_http_version 1.1;",
        '        proxy_set_header Connection "";',
        "        proxy_buffering off;",
        f"        proxy_read_timeout {int(r.get('readTimeout', 60))}s;",
        "    }",
    ]


def _nginx(routes: list[dict], statics: list[dict], gate: bool, sources: list[str], retired: list[dict] | None = None) -> str:
    homes = [st["prefix"] for st in statics if st["home"]]
    if len(homes) > 1:
        raise BadManifest(f"多个静态目录都声明了 home: true：{homes}——`/` 只能跳一个地方")
    L: list[str] = [
        "# ⚠ 本文件由 install.sh 生成，改了会被下次 add 覆盖。",
        "# 要长期改就改上游清单：",
        *(f"#   {s}" for s in sources),
        "#",
        "# envsubst 模板：nginx 镜像启动时渲染成 conf.d/default.conf，只替换",
        "# NGINX_ENVSUBST_FILTER 放行的变量（AUTH_UPSTREAM、HONEYCOMB_* 与清单里的 upstreamEnv）。对外冻结接口见 contracts/gateway.v1/contract.md。",
        '# 匿名上报的限速（gateway.v1 第九节）：不带 Authorization 头、POST 到 /api/core/agents/ 下的请求按客户端地址',
        '# 限速；别的请求键为空 = 不限。$uri 在限速生效时已被下面的 rewrite 去掉站点前缀。只看 Authorization 有没有：',
        '# 认证服务只在它为空时才可能把请求当匿名（auth.gate v1.4），所以匿名请求一定落在这个区里。',
        'map "$request_method:$http_authorization:$uri" $honeycomb_anon_key {',
        '    default "";',
        '    "~^POST:[ \\t]*:/api/core/agents/" $binary_remote_addr;',
        '}',
        'limit_req_zone $honeycomb_anon_key zone=honeycomb_anon:1m rate=120r/m;',
        '# 生成的组装只有一个端口（gateway.v1 第十三节）：端口标记恒为空，gate.inc 里那行因此什么也不发，同时把客户端自带的清掉。',
        'map $server_port $honeycomb_port { default ""; }',
        "",
        "server {",
        "    listen 80;",
        "    server_name _;",
        "    charset utf-8;",
        "",
        "    limit_req zone=honeycomb_anon burst=60 nodelay;",
        "    limit_req_status 429;",
        "",
        "    # 请求体上限：nginx 的默认值（1m）写明白。在场心跳的 app / title 不设长度上限（截断后照收），靠它兜住乱发的大包。",
        "    client_max_body_size 1m;",
        "",
        "    # 跳转一律用相对 Location。默认 absolute_redirect on 时 nginx 会拿 $host",
        "    # 拼绝对 URL，而 $host **不带端口** —— 于是 http://IP:8800/ 的 302 跳到了",
        "    # http://IP/...，打在 80 上，浏览器看到的是「自动跳转然后 502」。真机踩过。",
        "    absolute_redirect off;",
        "",
        '    set $honeycomb_base "${HONEYCOMB_BASE_PATH}";',
        "",
        "    # 上游一律运行期解析（Docker 内置 DNS + 变量 proxy_pass）：写死主机名只在启动时",
        "    # 解析一次，后端被单独重建换了 IP 后网关一直 502（2026-09-30 真机）。变量",
        "    # proxy_pass 不做前缀替换，所以每条先 rewrite … break 改好路径（query 原样保留；",
        "    # \\Q…\\E 让前缀按字面匹配），缺省的 proxy_redirect 也没了，照旧写明。",
        "    # 各条用各自的变量名：/__auth_verify 子请求与主请求共用变量，同名会互相覆盖。",
        "    resolver 127.0.0.11 valid=10s ipv6=off;",
        f"    set $honeycomb_nav '{_nav_json(statics, homes[0] if homes else None)}';",
        "",
        "    location = /healthz { return 200 \"ok\\n\"; add_header Content-Type text/plain; }",
        "",
        "    # 顶栏、设计 tokens、站点图标（modules/nginx-docker/static）。不含用户数据，不设门。",
        f"    location {_b('/__cockpit/')} {{",
        "        alias /usr/share/nginx/html/__cockpit/;",
        "        add_header Cache-Control \"no-cache\";",
        "    }",
        f"    location = {_b('/favicon.ico')} {{ alias /usr/share/nginx/html/__cockpit/favicon.ico; }}",
        f"    location = {_b('/favicon.svg')} {{ alias /usr/share/nginx/html/__cockpit/favicon.svg; }}",
    ]
    # 根路径：有主界面跳主界面；没有但有门就跳登录页（唯一确实存在的页面）；都没有就不管。
    if homes:
        L += ["", f"    location = {BASE} {{ return 302 {_b(homes[0])}; }}"]
    elif gate:
        L += ["", f"    location = {BASE} {{ return 302 {_b('/login/')}; }}"]
    if gate:
        L += [
            "",
            "    # 登录门（gateway.v1 冻结 /__auth_verify 与 @to_login 两个名字）。",
            "    # auth_request 只看状态码，body 不转；客户端自带的租户头不转给认证服务。",
            "    location = /__auth_verify {",
            "        internal;",
            '        set $honeycomb_auth "${AUTH_UPSTREAM}";',
            "        rewrite ^ /api/auth/verify break;",
            "        proxy_pass http://$honeycomb_auth;",
            "        proxy_pass_request_body off;",
            "        proxy_set_header Content-Length \"\";",
            "        proxy_set_header X-Nexus-Tenant \"\";",
            "        proxy_set_header X-Original-URI $request_uri;",
            "        proxy_set_header X-Original-Method $request_method;",
            "        proxy_set_header X-Nexus-Scope \"\";",
            "        proxy_set_header X-Nexus-Anonymous \"\";",
            "        proxy_set_header X-Nexus-Same-Host \"\";",
            # 生成的组装只有一个端口、不发端口头（gateway.v1 第十三节）；客户端自带的清掉，认证服务才不会被它骗去走管理端口那套。
            "        proxy_set_header X-Nexus-Port \"\";",
            "    }",
            f"    location @to_login {{ return 302 {_b('/login/')}; }}",
            "",
            "    # 认证服务的整个 /api/auth/ 前缀。不设门——替换进来的认证服务，",
            "    # 这个前缀下每个非登录端点都得自己鉴权，网关不替它挡。",
            "    # 转发时去掉站点前缀：认证服务永远看到 /api/auth/...（gateway.v1）。",
            f"    location {_b('/api/auth/')} {{",
            '        set $honeycomb_auth "${AUTH_UPSTREAM}";',
            f"        rewrite (?s)^\\Q{_b('/api/auth/')}\\E(.*)$ /api/auth/$1 break;",
            "        proxy_pass http://$honeycomb_auth;",
            f"        proxy_redirect http://${{AUTH_UPSTREAM}}/api/auth/ {_b('/api/auth/')};",
            "        proxy_set_header Host $host;",
            "        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
            "        proxy_set_header X-Nexus-Tenant \"\";",
            "        proxy_set_header X-Nexus-Scope \"\";",
            "        proxy_set_header X-Nexus-Anonymous \"\";",
            "        proxy_set_header X-Nexus-Same-Host \"\";",
            # 生成的组装只有一个端口、不发端口头（gateway.v1 第十三节）；客户端自带的清掉，认证服务才不会被它骗去走管理端口那套。
            "        proxy_set_header X-Nexus-Port \"\";",
            "    }",
        ]
    for st in statics:
        if st["prefix"] == "/hive/":
            # 计时页并入蜂巢页（302）；宠物素材读命名卷，不设门、没有的种类 404（与 deploy/ 手写那份逐字对应）
            L += [
                "",
                "    # 计时页并入蜂巢页（hive.stage.v1）：旧地址临时跳转（302，以后可能改）。",
                f"    location = {_b('/timer')} {{ return 302 {_b('/hive/')}; }}",
                f"    location = {_b('/timer/')} {{ return 302 {_b('/hive/')}; }}",
                "",
                f"    location {_b('/hive/pets/')} {{",
                "        alias /usr/share/nginx/html/hive-pets/;",
                "        try_files $uri =404;",
                "        add_header Cache-Control \"no-cache\";",
                "    }",
            ]
        L += ["", f"    location {_b(st['prefix'])} {{"]
        if gate and st["gated"]:
            L += [
                "        include /etc/nginx/honeycomb/gate.inc;",
                "        include /etc/nginx/honeycomb/inject.inc;",
            ]
        L += [
            f"        alias {st['dir']}/;",
            f"        index {st['index']};",
            f"        try_files $uri $uri/ {_b(st['prefix'])}{st['index']};" if st["prefix"] != "/login/"
            else "        try_files $uri $uri/ =404;",
            "    }",
        ]
    for r in retired or []:
        L += ["", f"    # 退役的页面（gateway.v1 第十二节）：任何路径临时跳转（302）到 {r['to']}，目标页自己过门。",
              f"    location = {_b(r['prefix'].rstrip('/'))} {{ return 302 {_b(r['to'])}; }}",
              f"    location {_b(r['prefix'])} {{ return 302 {_b(r['to'])}; }}"]
    for i, r in enumerate(routes):
        if r.get("prefix") in ("/api/auth/",):
            continue          # 门自己那条上面已经写了
        # degraded：轮询型端点（顶栏计时芯片）。未登录或后端挂了都回这份 JSON，
        # 不跳登录页——给一个每 10s 一次的 XHR 回 302 毫无意义。
        degraded = r.get("degraded")
        if degraded is not None and "'" in str(degraded):
            raise BadManifest(f"路由 {r['prefix']} 的 degraded 里不能有单引号：{degraded!r}")
        if r.get("bridge"):
            L += _bridge_route(i, r, gate)
            continue
        L += ["", f"    location {'= ' if r.get('exact') else ''}{_b(r['prefix'])} {{"]
        gated = gate and r.get("gated")
        if gated and degraded is None:
            L += ["        include /etc/nginx/honeycomb/gate.inc;"]
        elif gated:
            L += [
                "        auth_request /__auth_verify;",
                "        auth_request_set $honeycomb_tenant $upstream_http_x_nexus_tenant;",
                f"        error_page 401 = @degraded_{i};",
                "        proxy_set_header X-Nexus-Tenant $honeycomb_tenant;",
                "        auth_request_set $honeycomb_scope $upstream_http_x_nexus_scope;",
                "        auth_request_set $honeycomb_anonymous $upstream_http_x_nexus_anonymous;",
                "        proxy_set_header X-Nexus-Scope $honeycomb_scope;",
                "        proxy_set_header X-Nexus-Anonymous $honeycomb_anonymous;",
                "        proxy_set_header X-Nexus-Same-Host $honeycomb_same_host;",
                "        proxy_set_header X-Nexus-Port $honeycomb_port;",
            ]
        else:
            L += ["        proxy_set_header X-Nexus-Tenant \"\";",
                  "        proxy_set_header X-Nexus-Scope \"\";", "        proxy_set_header X-Nexus-Anonymous \"\";",
                  "        proxy_set_header X-Nexus-Same-Host \"\";", "        proxy_set_header X-Nexus-Port \"\";"]
        upstream = r.get("upstream", r["prefix"])
        L += [
            f'        set $honeycomb_up_{i} "{r["service"]}:{r["port"]}";',
            f"        rewrite ^ {upstream} break;" if r.get("exact")
            else f"        rewrite (?s)^\\Q{_b(r['prefix'])}\\E(.*)$ {upstream}$1 break;",
            f"        proxy_pass http://$honeycomb_up_{i};",
            f"        proxy_redirect http://{r['service']}:{r['port']}{upstream} {_b(r['prefix'])};",
            "        proxy_set_header Host $host;",
            "        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
        ]
        if degraded is None:
            L += ["        proxy_read_timeout 30s;", "    }"]
        else:
            L += [
                "        proxy_connect_timeout 2s;",
                "        proxy_read_timeout 3s;",
                "        proxy_intercept_errors on;",
                f"        error_page 500 502 503 504 = @degraded_{i};",
                "    }",
                f"    location @degraded_{i} {{",
                "        default_type application/json;",
                f"        return 200 '{degraded}';",
                "    }",
            ]
    L += [
        "",
        "    # 部署方的额外路由（HONEYCOMB_EXTRA_ROUTES_DIR 里的 *.conf.template）。",
        "    include /etc/nginx/conf.d/extra/*.conf;",
        "}",
        "",
    ]
    return "\n".join(L)
