"""调用方范围与匿名上报（契约 v2.19，``app/scope.py`` + agents 的匿名隔离）。

网关转来 ``X-Nexus-Scope`` / ``X-Nexus-Anonymous``；这里验 nexus-core 这一道：report / 匿名只有上报端点（四个；v2.63 起加 usage，那一个在 test_agent_usage.py 里验），
read 再加 GET，其余 403；匿名开的运行与验证过的运行互相够不着，响应里不漏别人的东西。
"""

from __future__ import annotations

import pytest

API = "/api/core"
AGENTS = f"{API}/agents"
REPORT = {"X-Nexus-Scope": "report", "Authorization": "Bearer t"}
READ = {"X-Nexus-Scope": "read", "Authorization": "Bearer t"}
WRITE = {"X-Nexus-Scope": "write", "Authorization": "Bearer t"}
ANON = {"X-Nexus-Scope": "report", "X-Nexus-Anonymous": "1"}
RUN = {"agent": "claude-code", "tool": "Bash"}
NOW = "2026-10-09T10:00:00+00:00"


def _db():
    from app.repo import get_db  # noqa: PLC0415

    return get_db()


def _start(client, headers, expect=201, **body):
    resp = client.post(f"{AGENTS}/start", json={**RUN, **body}, headers=headers)
    assert resp.status_code == expect, resp.text
    return resp.json()


# ─────────────────────────────────────────── 放行表


@pytest.mark.parametrize("headers", [REPORT, ANON])
def test_report_scope_and_anonymous_only_reach_the_report_endpoints(client, seeded, headers):
    run = _start(client, headers)
    assert set(run) == {"runId", "startedAt", "heartbeatSeconds"}  # v2.18 起 start 响应带建议的心跳间隔
    phase = client.post(f"{AGENTS}/{run['runId']}/phase", json={"phase": "working", "at": run["startedAt"]},
                        headers=headers)
    assert phase.status_code == 200 and set(phase.json()) == {"runId", "phase", "applied", "reason"}
    stop = client.post(f"{AGENTS}/{run['runId']}/stop", json={"outcome": "done"}, headers=headers)
    assert stop.status_code == 200
    assert set(stop.json()) == {"runId", "duplicate", "outcome", "durationSeconds", "event"}
    # 什么都读不到：每一类 GET、流式也好普通也好
    for path in ("/views/tree", "/views/current", "/views/lanes", "/views/agent-time", "/events", "/export",
                 "/planner/zones", "/detector/rules", "/activity/suggestions", f"/agents/{run['runId']}/phase",
                 "/agents/start", "/agents"):
        assert client.get(API + path, headers=headers).status_code == 403, path
    # 什么别的都写不了
    for method, path in (("POST", "/events"), ("POST", "/timer/start"), ("POST", "/timer/stop"),
                         ("POST", "/activity/presence"), ("POST", "/activity/suggestions"),
                         ("POST", "/planner/tasks"), ("DELETE", f"/agents/{run['runId']}/stop"),
                         ("PUT", "/agents/start"), ("PATCH", "/agents/start"), ("POST", "/restore"),
                         ("POST", "/agents/start/"), ("POST", f"/agents/{run['runId']}/stop/"),
                         ("POST", f"/agents/{run['runId']}/cancel"), ("POST", f"/agents/{run['runId']}/phase/x"),
                         ("HEAD", "/agents/start"), ("OPTIONS", "/agents/start"), ("HEAD", "/views/tree")):
        resp = client.request(method, API + path, json={}, headers=headers)
        assert resp.status_code == 403, (method, path, resp.status_code)


def test_heartbeat_is_in_the_table_even_before_the_endpoint_exists(client):
    """上报面里给 heartbeat 留了位：端点没实现时是路由自己的 404 / 405，不是范围的 403。"""
    resp = client.post(f"{AGENTS}/run_x/heartbeat", json={}, headers=REPORT)
    assert resp.status_code != 403


def test_read_scope_reads_everything_and_writes_only_reports(client, seeded):
    assert client.get(f"{API}/views/tree", headers=READ).status_code == 200
    assert client.get(f"{API}/views/lanes", headers=READ).status_code == 200
    run = _start(client, READ)
    assert client.post(f"{AGENTS}/{run['runId']}/stop", json={"outcome": "done"}, headers=READ).status_code == 200
    task = next(iter(seeded["tasks"].values()))["id"]
    for method, path, body in (("POST", "/events", {"events": []}), ("POST", "/timer/start", {"taskId": task}),
                               ("POST", "/activity/presence", {}), ("DELETE", "/views/tree", None),
                               ("HEAD", "/views/tree", None)):
        resp = client.request(method, API + path, json=body, headers=READ)
        assert resp.status_code == 403, (method, path)
    # 没写成：计时器没被开起来
    assert client.get(f"{API}/views/current", headers=READ).json()["running"] is False


def test_method_override_headers_are_not_honoured(client, seeded):
    task = next(iter(seeded["tasks"].values()))["id"]
    for name in ("X-HTTP-Method-Override", "X-Method-Override", "X-HTTP-Method"):
        resp = client.post(f"{API}/timer/start", json={"taskId": task}, headers={**READ, name: "GET"})
        assert resp.status_code == 403, name
        resp = client.get(f"{API}/views/tree", headers={**REPORT, name: "POST"})
        assert resp.status_code == 403, name
    assert client.get(f"{API}/views/current").json()["running"] is False


def test_write_scope_and_no_header_behave_as_before(client, seeded):
    task = next(iter(seeded["tasks"].values()))["id"]
    for headers in (WRITE, {"Authorization": "Bearer legacy"}, {}):
        assert client.get(f"{API}/views/tree", headers=headers).status_code == 200
        assert client.post(f"{API}/timer/start", json={"taskId": task}, headers=headers).status_code == 200
        assert client.post(f"{API}/timer/stop", headers=headers).status_code == 200
    # 只许人的端点对 write 照旧 403（既有守卫），对人照旧可用
    body = '{"rules":[]}'
    put = {"If-Match": '"0"', "Content-Type": "application/json"}
    assert client.put(f"{API}/detector/rules", content=body, headers={**WRITE, **put}).status_code == 403
    assert client.put(f"{API}/detector/rules", content=body, headers=put).status_code == 200


def test_unknown_or_doubled_scope_is_rejected_and_health_is_exempt(client):
    assert client.get(f"{API}/views/tree", headers={"X-Nexus-Scope": "admin"}).status_code == 403
    assert client.get(f"{API}/views/tree", headers={"X-Nexus-Scope": "WRITE"}).status_code == 403
    doubled = [("X-Nexus-Scope", "report"), ("X-Nexus-Scope", "write")]
    assert client.get(f"{API}/views/tree", headers=doubled).status_code == 403
    # 匿名标记赢过它自带的范围头：标了匿名就只有上报面
    assert client.get(f"{API}/views/tree", headers={"X-Nexus-Scope": "write", "X-Nexus-Anonymous": "1"}).status_code == 403
    assert client.get(f"{API}/views/tree", headers={"X-Nexus-Anonymous": "yes"}).status_code == 403
    assert client.get(f"{API}/health", headers=ANON).status_code == 200  # 容器健康检查


# ─────────────────────────────────────────── 匿名运行的隔离


def test_anonymous_run_is_unverified_in_lanes_and_in_the_fact(client, seeded):
    anon = _start(client, ANON, label="sandbox")
    mine = _start(client, {}, label="mine")
    live = {a["runId"]: a for a in client.get(f"{API}/views/lanes").json()["agents"]}
    assert live[anon["runId"]]["unverified"] is True and live[mine["runId"]]["unverified"] is False
    for run in (anon, mine):
        assert client.post(f"{AGENTS}/{run['runId']}/stop", json={"outcome": "done"}).status_code == 200
    closed = {a["runId"]: a for a in client.get(f"{API}/views/lanes").json()["agents"]}
    assert closed[anon["runId"]]["unverified"] is True and closed[mine["runId"]]["unverified"] is False
    facts = {e["dedupeKey"]: e["data"] for e in _db()["events"].find({"type": "agent.run.completed"})}
    assert facts[f"agent:{anon['runId']}"]["unverified"] is True
    assert "unverified" not in facts[f"agent:{mine['runId']}"]  # 验证过的运行写出的事实与以前逐字节相同


def test_anonymous_cannot_touch_or_tell_apart_authenticated_runs(client, seeded):
    mine = _start(client, WRITE)
    missing = "run_000000000000"
    for run_id in (mine["runId"], missing):
        phase = client.post(f"{AGENTS}/{run_id}/phase", json={"phase": "error", "at": NOW}, headers=ANON)
        stop = client.post(f"{AGENTS}/{run_id}/stop", json={"outcome": "failed"}, headers=ANON)
        assert (phase.status_code, stop.status_code) == (404, 404)
        # 「不是你的」与「不存在」是同一句话
        assert phase.json() == stop.json() == {"detail": f"代理运行不存在：{run_id!r}"}
    doc = _db()["agent_runs"].find_one({"runId": mine["runId"]})
    assert "closing" not in doc and not doc.get("phases")
    # 结束之后也一样：匿名够不着那条已落账的事实（不回 duplicate + outcome）
    assert client.post(f"{AGENTS}/{mine['runId']}/stop", json={"outcome": "done"}, headers=WRITE).status_code == 200
    stop = client.post(f"{AGENTS}/{mine['runId']}/stop", json={"outcome": "failed"}, headers=ANON)
    assert stop.status_code == 404 and "outcome" not in stop.json()
    # 匿名自己的运行结束后重复 stop 照旧回原事件
    anon = _start(client, ANON)
    assert client.post(f"{AGENTS}/{anon['runId']}/stop", json={"outcome": "done"}, headers=ANON).status_code == 200
    again = client.post(f"{AGENTS}/{anon['runId']}/stop", json={"outcome": "failed"}, headers=ANON)
    assert again.status_code == 200 and again.json()["duplicate"] is True and again.json()["outcome"] == "done"


def test_client_key_namespaces_do_not_cross(client, seeded):
    mine = _start(client, WRITE, clientKey="session-1", label="mine", match="my-window")
    # 匿名拿同一个 clientKey：开出自己的新运行，认领不到、也改不了我的
    anon = _start(client, ANON, clientKey="session-1", label="evil", match="my-window")
    assert anon["runId"] != mine["runId"]
    doc = _db()["agent_runs"].find_one({"runId": mine["runId"]})
    assert (doc["label"], doc["match"], doc["clientKey"]) == ("mine", "my-window", "session-1")
    # 匿名自己的重试回它自己的那个（200，不是新建）
    again = client.post(f"{AGENTS}/start", json={**RUN, "clientKey": "session-1"}, headers=ANON)
    assert again.status_code == 200 and again.json() == anon
    # 反过来：验证过的调用方用匿名名字空间的前缀 → 400；它的重试也认领不到匿名的运行
    resp = client.post(f"{AGENTS}/start", json={**RUN, "clientKey": "anon:session-1"}, headers=WRITE)
    assert resp.status_code == 400
    assert _start(client, WRITE, expect=200, clientKey="session-1") == mine


def test_anonymous_cannot_attach_to_tasks_projects_or_windows(client, seeded):
    task = next(iter(seeded["tasks"].values()))
    # 存在的任务、不存在的任务、不存在的项目：一律同一个 201，落收件箱——没有「这个 id 存在吗」的探针
    for body in ({"taskId": task["id"]}, {"taskId": "t_does_not_exist"}, {"projectId": "p_does_not_exist"},
                 {"taskId": task["id"], "projectId": "p_does_not_exist"}):
        run = _start(client, ANON, match="window title", **body)
        doc = _db()["agent_runs"].find_one({"runId": run["runId"]})
        assert doc["taskId"] is None and doc["projectId"] == "p_inbox" and "match" not in doc, body
        assert doc["unverified"] is True
    # 对照：带 report 令牌的可以挂任务，给错了照旧 404
    assert _db()["agent_runs"].find_one({"runId": _start(client, REPORT, taskId=task["id"])["runId"]})["taskId"] == task["id"]
    _start(client, REPORT, expect=404, taskId="t_does_not_exist")


def test_live_anonymous_runs_are_capped_per_tenant(client, seeded, monkeypatch):
    from app.modules.timer import agents  # noqa: PLC0415

    monkeypatch.setattr(agents, "MAX_ANONYMOUS_RUNS", 3)
    runs = [_start(client, ANON, clientKey=f"k{i}") for i in range(3)]
    resp = client.post(f"{AGENTS}/start", json=RUN, headers=ANON)
    assert resp.status_code == 429 and "上限" in resp.json()["detail"]
    assert _db()["agent_runs"].count_documents({"unverified": True}) == 3
    # 同 clientKey 的重试不占名额；验证过的调用方不受这个上限管
    assert client.post(f"{AGENTS}/start", json={**RUN, "clientKey": "k0"}, headers=ANON).status_code == 200
    _start(client, REPORT)
    _start(client, {})
    # 结束一个，名额就回来
    assert client.post(f"{AGENTS}/{runs[0]['runId']}/stop", json={"outcome": "done"}, headers=ANON).status_code == 200
    _start(client, ANON)


def test_anonymous_cap_holds_when_concurrent_starts_pass_the_precheck(client, seeded, monkeypatch):
    """count-then-insert 不原子：别的并发 start 在预检之后才插进来。预检被骗过也不能多放。"""
    from app.modules.timer import agents, repo  # noqa: PLC0415

    monkeypatch.setattr(agents, "MAX_ANONYMOUS_RUNS", 3)
    for i in range(3):  # 三条「并发者」已经插进去了，而预检只看到 2
        _start(client, ANON, clientKey=f"c{i}")
    real = repo.count_unverified_agent_runs
    calls = []
    monkeypatch.setattr(repo, "count_unverified_agent_runs", lambda u: (calls.append(1), 2 if len(calls) == 1 else real(u))[1])
    resp = client.post(f"{AGENTS}/start", json={**RUN, "clientKey": "late"}, headers=ANON)
    assert resp.status_code == 429
    assert _db()["agent_runs"].count_documents({"unverified": True}) == 3  # 撤回了自己的那条


def test_anonymous_slots_are_released_on_stop_and_on_failure(client, seeded, monkeypatch):
    from app.modules.timer import agents, repo  # noqa: PLC0415

    monkeypatch.setattr(agents, "MAX_ANONYMOUS_RUNS", 4)
    runs = [_start(client, ANON, clientKey=f"s{i}") for i in range(4)]
    for r in runs[:2]:
        assert client.post(f"{AGENTS}/{r['runId']}/stop", json={"outcome": "done"}, headers=ANON).status_code == 200
    for i in range(2):
        _start(client, ANON, clientKey=f"again{i}")  # 停掉 2 个，再开 2 个
    _start(client, ANON, expect=429)
    # 插入之后数名额时出错：那条半截的运行不留下（否则名额永久被占）
    for r in runs[2:]:
        client.post(f"{AGENTS}/{r['runId']}/stop", json={"outcome": "done"}, headers=ANON)
    before = _db()["agent_runs"].count_documents({"unverified": True})
    real = repo.count_unverified_agent_runs
    state = {"n": 0}

    def boom(u):
        state["n"] += 1
        if state["n"] == 2:  # 第 1 次是预检，第 2 次是插入后的复数
            raise RuntimeError("mongo down")
        return real(u)

    monkeypatch.setattr(repo, "count_unverified_agent_runs", boom)
    with pytest.raises(RuntimeError):
        client.post(f"{AGENTS}/start", json={**RUN, "clientKey": "x"}, headers=ANON)
    assert _db()["agent_runs"].count_documents({"unverified": True}) == before


def test_nexus_core_has_no_websocket_endpoints():
    """ScopeMiddleware 只管 http（websocket 作用域直接放过）。所以 nexus-core 不能有 WebSocket 端点：
    哪天加了，这条红——到时要先给 websocket 也做范围拦截（流式 SSE 走的是 http，被拦截；目前也没有）。"""
    from starlette.routing import WebSocketRoute  # noqa: PLC0415

    from app.main import app  # noqa: PLC0415

    assert [r.path for r in app.routes if isinstance(r, WebSocketRoute)] == []


def test_length_limits_still_apply_to_anonymous(client):
    for body in ({"agent": "a" * 65}, {"label": "l" * 65}, {"clientKey": "k" * 129}, {"model": "m" * 65}):
        resp = client.post(f"{AGENTS}/start", json={**RUN, **body}, headers=ANON)
        assert resp.status_code == 422, body


def test_unverified_runs_cannot_claim_or_scramble_the_humans_attention(client, seeded):
    """v2.17 的注意力按「窗口标题 == 会话名」认运行；匿名起一个同名的运行，既认不到自己头上，也搅不乱真的那条。"""
    from app.modules.activity import session_link  # noqa: PLC0415
    from app.modules.timer import service as timer_service  # noqa: PLC0415

    mine = _start(client, WRITE, label="cockpit-dev")
    _now, rows = timer_service.list_lane_runs("u_local")
    assert session_link.watched(rows, "kitty", "cockpit-dev") == mine["runId"]
    anon = _start(client, ANON, label="cockpit-dev")
    lone = _start(client, ANON, label="only-anonymous")
    _now, rows = timer_service.list_lane_runs("u_local")
    assert {r["runId"]: r["unverified"] for r in rows} == {mine["runId"]: False, anon["runId"]: True, lone["runId"]: True}
    assert session_link.watched(rows, "kitty", "cockpit-dev") == mine["runId"]  # 不是「对上不止一条 → None」
    assert session_link.watched(rows, "kitty", "only-anonymous") is None



def test_anonymous_runs_stay_in_the_lanes_but_not_in_agent_time(client, seeded):
    """契约：匿名只写泳道。unverified 的运行不进代理时长（投影与 open[]），验证过的照常。"""
    anon, mine = _start(client, ANON, label="sandbox"), _start(client, {}, label="mine")
    open_ids = {o["runId"] for o in client.get(f"{API}/views/agent-time").json()["open"]}
    assert open_ids == {mine["runId"]}
    lanes = {a["runId"]: a for a in client.get(f"{API}/views/lanes").json()["agents"]}
    assert lanes[anon["runId"]]["unverified"] is True  # 泳道里还看得见，带标
    for run in (anon, mine):
        assert client.post(f"{AGENTS}/{run['runId']}/stop", json={"outcome": "done"}).status_code == 200
    stats = client.get(f"{API}/views/agent-time").json()
    assert stats["runs"] == 1 and sum(d["runs"] for d in stats["days"]) == 1
    assert _db()["events"].count_documents({"type": "agent.run.completed"}) == 2  # 事实两条都在
    assert {a["runId"]: a["unverified"] for a in client.get(f"{API}/views/lanes").json()["agents"]}[anon["runId"]] is True


def test_websocket_scope_with_a_scope_or_anonymous_header_is_rejected():
    import asyncio  # noqa: PLC0415

    from app.scope import ScopeMiddleware  # noqa: PLC0415

    reached, sent = [], []

    async def app(scope, receive, send):
        reached.append(scope["type"])

    async def send(msg):
        sent.append(msg)

    async def run(headers):
        await ScopeMiddleware(app)({"type": "websocket", "path": "/x", "headers": headers}, None, send)

    for headers in ([(b"x-nexus-anonymous", b"1")], [(b"X-Nexus-Scope", b"report")], [(b"x-nexus-scope", b"write")]):
        asyncio.run(run(headers))
    assert reached == [] and [m["type"] for m in sent] == ["websocket.close"] * 3
    asyncio.run(run([]))  # 对照：没有这两个头的照旧放过（没有 ws 端点，另有测试盯着）
    assert reached == ["websocket"]


def test_anonymous_run_is_not_listed_in_views_current(client, seeded):
    """终审：views/current 的 agents 是验证过的代理；匿名运行（可顶着可信代理的名字）只在 views/lanes 里带 unverified。"""
    anon = _start(client, ANON, label="sandbox")
    mine = _start(client, {}, label="mine")
    cur = client.get(f"{API}/views/current").json()
    assert [a["runId"] for a in cur["agents"]] == [mine["runId"]] and cur["hiddenCount"] == 0
    assert anon["runId"] in {a["runId"] for a in client.get(f"{API}/views/lanes").json()["agents"]}


def test_same_host_anonymous_run_is_verified_and_later_calls_work(client, seeded):
    """v2.43：匿名 + X-Nexus-Same-Host: 1 = 开已核实的运行；之后的 phase / stop 照常；没有这个头仍是未核实。"""
    host = {**ANON, "X-Nexus-Same-Host": "1"}
    local = _start(client, host, label="local")
    remote = _start(client, ANON, label="remote")
    odd = _start(client, {**ANON, "X-Nexus-Same-Host": "true"}, label="odd")  # 只认 "1"
    live = {a["runId"]: a for a in client.get(f"{API}/views/lanes").json()["agents"]}
    assert live[local["runId"]]["unverified"] is False
    assert live[remote["runId"]]["unverified"] is True and live[odd["runId"]]["unverified"] is True
    assert client.post(f"{AGENTS}/{local['runId']}/phase", headers=host,
                       json={"phase": "working", "at": NOW}).status_code == 200
    assert client.post(f"{AGENTS}/{local['runId']}/stop", headers=host, json={"outcome": "done"}).status_code == 200
    # 本机头不给别人的未核实运行更多权限：不带它的匿名照旧碰不到已核实的运行
    mine = _start(client, {}, label="mine")
    assert client.post(f"{AGENTS}/{mine['runId']}/stop", headers=ANON, json={"outcome": "done"}).status_code == 404
    facts = {e["dedupeKey"]: e["data"] for e in _db()["events"].find({"type": "agent.run.completed"})}
    assert "unverified" not in facts[f"agent:{local['runId']}"]


def test_same_host_anonymous_cannot_touch_or_take_over_token_runs(client, seeded):
    """本机头只改新运行的 unverified 标记，不放宽能碰谁：本机匿名只能动匿名开的运行；令牌开的运行
    （在跑的、已结束的）与不存在同一个 404；clientKey 也夺不走令牌开的运行。"""
    host = {**ANON, "X-Nexus-Same-Host": "1"}
    tok = _start(client, WRITE, label="tok", clientKey="shared-key")
    for path, body in (("phase", {"phase": "working", "at": NOW}), ("stop", {"outcome": "failed"}), ("heartbeat", {})):
        for h in (host, ANON):
            assert client.post(f"{AGENTS}/{tok['runId']}/{path}", headers=h, json=body).status_code == 404, (path, h)
    # 同一个 clientKey：匿名（含本机）另起运行，不接管令牌那条
    mine = _start(client, host, label="tok", clientKey="shared-key")
    assert mine["runId"] != tok["runId"]
    # 别处来的匿名用同一个 clientKey：开一个新的未核实运行，不接管本机那条已核实的
    rem = _start(client, ANON, label="tok", clientKey="shared-key")
    assert rem["runId"] not in (tok["runId"], mine["runId"])
    live = {a["runId"]: a for a in client.get(f"{API}/views/lanes").json()["agents"]}
    assert live[rem["runId"]]["unverified"] is True and live[mine["runId"]]["unverified"] is False
    assert _start(client, ANON, label="tok", clientKey="shared-key", expect=200)["runId"] == rem["runId"]
    other = _start(client, ANON, label="o2", clientKey="other-key")
    assert _start(client, host, label="tok", clientKey="shared-key", expect=200)["runId"] == mine["runId"]  # 自己的 key 照旧复用
    # 令牌那条结束后（只剩事实）同样碰不到；本机匿名自己结束过的，再 stop 仍认得（回原事件）
    assert client.post(f"{AGENTS}/{tok['runId']}/stop", headers=WRITE, json={"outcome": "done"}).status_code == 200
    assert client.post(f"{AGENTS}/{tok['runId']}/stop", headers=host, json={"outcome": "done"}).status_code == 404
    assert client.post(f"{AGENTS}/{mine['runId']}/stop", headers=host, json={"outcome": "done"}).status_code == 200
    assert client.post(f"{AGENTS}/{mine['runId']}/stop", headers=host, json={"outcome": "done"}).status_code == 200
    # 不是本机的匿名：自己的未核实运行照常，碰不到本机匿名开的
    assert client.post(f"{AGENTS}/{other['runId']}/stop", headers=ANON, json={"outcome": "done"}).status_code == 200
    # 别处来的匿名碰不到本机匿名开的（已核实）运行；本机匿名则能碰别处匿名开的（未核实）运行
    again = _start(client, host, label="x")
    assert client.post(f"{AGENTS}/{again['runId']}/stop", headers=ANON, json={"outcome": "done"}).status_code == 404
    remote = _start(client, ANON, label="y")
    assert client.post(f"{AGENTS}/{remote['runId']}/stop", headers=host, json={"outcome": "done"}).status_code == 200
    assert client.post(f"{AGENTS}/{again['runId']}/stop", headers=host, json={"outcome": "done"}).status_code == 200
    # 标记是内部的：不在任何读出里
    lanes = client.get(f"{API}/views/lanes").text
    assert "anonymousOpened" not in lanes


def test_same_host_only_true_for_anonymous_callers():
    import asyncio
    from app import scope

    seen = []

    async def app(s, receive, send):
        seen.append(scope.caller())

    async def call(headers):
        await scope.ScopeMiddleware(app)({"type": "http", "path": "/api/core/agents/start", "method": "POST",
                                          "headers": [(k.encode(), v.encode()) for k, v in headers]}, None, None)

    for headers in ([("x-nexus-same-host", "1")], [("x-nexus-scope", "write"), ("x-nexus-same-host", "1")],
                    [("x-nexus-scope", "report"), ("x-nexus-same-host", "1")]):
        asyncio.run(call(headers))
    asyncio.run(call([("x-nexus-anonymous", "1"), ("x-nexus-same-host", "1")]))
    assert [c.same_host for c in seen] == [False, False, False, True]
