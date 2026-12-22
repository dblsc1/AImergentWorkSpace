"""代理运行的 token 用量（契约 v2.63「代理的 token 用量」；对外协议 ``contracts/agent.lane.v1``「用量」）。

要害：上报的是累计值，运行的用量取各次上报里每个数的最大值；在跑时住在运行上，结束时随那一条事实落账；
``views/time-lanes`` 两头都读得到。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

API = "/api/core"
AGENTS = f"{API}/agents"
A = {"X-Nexus-Tenant": "ch_aaaa"}
B = {"X-Nexus-Tenant": "ch_bbbb"}
REPORT = {"X-Nexus-Scope": "report", "Authorization": "Bearer t"}


def _db():
    from app.repo import get_db  # noqa: PLC0415

    return get_db()


def _start(client, headers=None, **body) -> dict:
    resp = client.post(f"{AGENTS}/start", json={"agent": "cc", "tool": "codex", **body}, headers=headers or {})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _at(seconds: float = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def _tokens(i: int, c: int, o: int, r: int) -> dict:
    return {"input": i, "cachedInput": c, "output": o, "reasoningOutput": r}


def _usage(client, run_id, tokens, *, at=None, expect=200, headers=None, **extra):
    resp = client.post(f"{AGENTS}/{run_id}/usage", json={"at": at or _at(), "tokens": tokens, **extra}, headers=headers or {})
    assert resp.status_code == expect, resp.text
    return resp.json()


def _lane(client, run_id, headers=None) -> dict:
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    body = client.get(f"{API}/views/time-lanes", params={"since": since}, headers=headers or {}).json()
    return next(a for a in body["agents"] if a["runId"] == run_id)


def test_reports_are_cumulative_and_the_run_total_is_the_largest_of_each(client):
    run = _start(client, model="gpt-x")
    first = _usage(client, run["runId"], _tokens(100, 40, 10, 2), model="gpt-x")
    assert first == {"runId": run["runId"], "applied": True, "reason": None, "tokens": _tokens(100, 40, 10, 2)}
    assert _usage(client, run["runId"], _tokens(250, 90, 30, 5))["tokens"] == _tokens(250, 90, 30, 5)
    # 适配器重启后从小数报起：收下，但总数不变小
    late = _usage(client, run["runId"], _tokens(20, 0, 3, 0))
    assert late["applied"] is True and late["tokens"] == _tokens(250, 90, 30, 5)
    doc = _db()["agent_runs"].find_one({"runId": run["runId"]})
    assert [p["input"] for p in doc["usage"]] == [100, 250, 20] and doc["usage"][0]["model"] == "gpt-x"
    assert "model" not in doc["usage"][1]


def test_the_same_report_twice_is_a_duplicate_and_out_of_order_reports_are_sorted(client):
    run = _start(client)
    t0, t1 = _at(1), _at(2)      # 都在运行开始之后（早于开始的会被钳到开始）
    _usage(client, run["runId"], _tokens(200, 0, 20, 0), at=t1)
    again = _usage(client, run["runId"], _tokens(200, 0, 20, 0), at=t1)
    assert again["applied"] is False and again["reason"] == "duplicate" and again["tokens"] == _tokens(200, 0, 20, 0)
    _usage(client, run["runId"], _tokens(100, 0, 10, 0), at=t0)     # 晚到的早一条
    doc = _db()["agent_runs"].find_one({"runId": run["runId"]})
    assert [p["input"] for p in doc["usage"]] == [100, 200]


def test_bad_bodies_are_422_and_unknown_runs_are_404(client):
    run = _start(client)
    rid = run["runId"]
    for tokens in (_tokens(10, 11, 0, 0), _tokens(10, 0, 5, 6), _tokens(-1, 0, 0, 0), {"input": 1, "cachedInput": 0, "output": 0},
                   {**_tokens(1, 0, 0, 0), "extra": 1}, {**_tokens(1, 0, 0, 0), "input": 1.5}, {**_tokens(1, 0, 0, 0), "input": "1"}):
        _usage(client, rid, tokens, expect=422)
    _usage(client, rid, _tokens(1, 0, 0, 0), at="2026-12-22T10:00:00", expect=422)            # 没有时区偏移
    _usage(client, rid, _tokens(1, 0, 0, 0), at=_at(400), expect=422)                         # 超前 300 秒以上
    _usage(client, rid, _tokens(1, 0, 0, 0), expect=422, progress="做到一半")                  # 未知字段
    _usage(client, "run_nope", _tokens(1, 0, 0, 0), expect=404)
    assert "usage" not in _db()["agent_runs"].find_one({"runId": rid})


def test_usage_lands_in_the_completed_event_and_a_late_report_is_closed(client):
    run = _start(client)
    rid = run["runId"]
    _usage(client, rid, _tokens(300, 100, 40, 8), model="gpt-x")
    assert client.post(f"{AGENTS}/{rid}/stop", json={"outcome": "done"}).status_code == 200
    data = _db()["events"].find_one({"type": "agent.run.completed", "dedupeKey": f"agent:{rid}"})["data"]
    assert data["tokens"] == _tokens(300, 100, 40, 8) and len(data["usage"]) == 1
    late = _usage(client, rid, _tokens(999, 0, 99, 0))
    assert late == {"runId": rid, "applied": False, "reason": "closed", "tokens": _tokens(300, 100, 40, 8)}
    # 没报过用量的运行：事实里不出现这两个键，结束后再报也是 closed、总数 null
    quiet = _start(client)["runId"]
    client.post(f"{AGENTS}/{quiet}/stop", json={"outcome": "done"})
    data = _db()["events"].find_one({"type": "agent.run.completed", "dedupeKey": f"agent:{quiet}"})["data"]
    assert "usage" not in data and "tokens" not in data
    assert _usage(client, quiet, _tokens(1, 0, 0, 0))["tokens"] is None


def test_time_lanes_shows_tokens_for_running_and_finished_runs(client):
    run = _start(client, model="gpt-x", phase="working")
    rid = run["runId"]
    assert _lane(client, rid)["tokens"] is None and _lane(client, rid)["model"] == "gpt-x"
    _usage(client, rid, _tokens(300, 100, 40, 8))
    assert _lane(client, rid)["tokens"] == _tokens(300, 100, 40, 8)
    client.post(f"{AGENTS}/{rid}/stop", json={"outcome": "done"})
    lane = _lane(client, rid)
    assert lane["running"] is False and lane["tokens"] == _tokens(300, 100, 40, 8) and lane["model"] == "gpt-x"


def test_usage_is_a_liveness_signal_and_stays_inside_the_tenant(client):
    run = _start(client, headers=A, heartbeat=True)
    rid = run["runId"]
    before = _db()["agent_runs"].find_one({"runId": rid})["lastSeenAt"]
    _usage(client, rid, _tokens(5, 0, 1, 0), headers=A)
    assert _db()["agent_runs"].find_one({"runId": rid})["lastSeenAt"] >= before
    _usage(client, rid, _tokens(5, 0, 1, 0), headers=B, expect=404)          # 别的租户看不见这条运行


def test_a_report_scope_token_may_post_usage(client):
    run = client.post(f"{AGENTS}/start", json={"agent": "cc", "tool": "codex"}, headers=REPORT).json()
    resp = client.post(f"{AGENTS}/{run['runId']}/usage", json={"at": _at(), "tokens": _tokens(1, 0, 0, 0)}, headers=REPORT)
    assert resp.status_code == 200 and resp.json()["applied"] is True
    assert client.get(f"{AGENTS}/{run['runId']}/usage", headers=REPORT).status_code == 403   # 只有这一个 POST
    assert client.post(f"{AGENTS}/{run['runId']}/usage/", json={}, headers=REPORT).status_code == 403


def test_reports_past_the_cap_merge_into_the_last_one(client, monkeypatch):
    from app.modules.timer import agent_usage  # noqa: PLC0415

    monkeypatch.setattr(agent_usage, "MAX_USAGE", 3)
    run = _start(client)
    rid = run["runId"]
    for n in range(1, 6):
        _usage(client, rid, _tokens(n * 10, 0, n, 0), at=_at(n))
    doc = _db()["agent_runs"].find_one({"runId": rid})
    assert [p["input"] for p in doc["usage"]] == [10, 20, 50]
    assert _lane(client, rid)["tokens"] == _tokens(50, 0, 5, 0)
