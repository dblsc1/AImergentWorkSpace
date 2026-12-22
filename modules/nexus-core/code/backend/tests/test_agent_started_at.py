"""``start`` 的 ``startedAt``（契约 v2.64；对外协议 ``contracts/agent.lane.v1``「开始时刻」）。

要害：适配器晚知道这条运行时，把真正的开始时刻带上，开始之前那一轮的相位才不会被钳到「收到 start 的那一刻」。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

API = "/api/core"
AGENTS = f"{API}/agents"
ANON = {"X-Nexus-Scope": "report", "X-Nexus-Anonymous": "1"}


def _db():
    from app.repo import get_db  # noqa: PLC0415

    return get_db()


def _at(**delta) -> str:
    return (datetime.now(timezone.utc) + timedelta(**delta)).isoformat()


def _start(client, expect=201, headers=None, **body):
    resp = client.post(f"{AGENTS}/start", json={"agent": "cc", "tool": "codex", **body}, headers=headers or {})
    assert resp.status_code == expect, resp.text
    return resp.json()


def _run(run_id: str) -> dict:
    return _db()["agent_runs"].find_one({"runId": run_id}, {"_id": 0})


def test_a_backdated_start_keeps_the_turn_that_happened_before_it(client):
    began, turn_end = _at(minutes=-20), _at(minutes=-1)
    run = _start(client, startedAt=began, phase="working")
    assert run["startedAt"] == began
    doc = _run(run["runId"])
    assert doc["startedAt"] == began and doc["phases"] == [{"at": began, "phase": "working"}]
    assert datetime.fromisoformat(doc["lastSeenAt"]) > datetime.fromisoformat(turn_end)      # 信号时刻是收到请求的此刻，不往前填
    # 这一轮结束的相位在「收到 start」之前：现在不会被钳到起点
    idle = client.post(f"{AGENTS}/{run['runId']}/phase", json={"phase": "idle", "at": turn_end}).json()
    assert idle["applied"] is True
    assert [p["at"] for p in _run(run["runId"])["phases"]] == [began, turn_end]
    stop = client.post(f"{AGENTS}/{run['runId']}/stop", json={"outcome": "done"}).json()
    data = _db()["events"].find_one({"type": "agent.run.completed", "dedupeKey": f"agent:{run['runId']}"})["data"]
    assert data["startAt"] == began and 19 * 60 - 5 <= data["workingSeconds"] <= 19 * 60 + 5
    assert stop["durationSeconds"] >= 20 * 60


def test_without_it_the_start_is_now_as_before(client):
    before = datetime.now(timezone.utc)
    run = _start(client)
    assert before - timedelta(seconds=1) <= datetime.fromisoformat(run["startedAt"]) <= datetime.now(timezone.utc)


def test_bad_values_are_422_and_a_slightly_future_one_counts_as_now(client):
    _start(client, 422, startedAt="2026-12-22T10:00:00")              # 没有时区偏移
    _start(client, 422, startedAt="yesterday")
    _start(client, 422, startedAt=_at(seconds=400))                    # 超前 300 秒以上
    _start(client, 422, startedAt=_at(hours=-25))                      # 早于此刻 24 小时以上
    run = _start(client, startedAt=_at(seconds=120))                   # 容差内的超前：当此刻
    assert datetime.fromisoformat(run["startedAt"]) <= datetime.now(timezone.utc)
    assert _db()["agent_runs"].count_documents({}) == 1


def test_a_retry_with_the_same_client_key_does_not_move_the_start(client):
    began = _at(minutes=-10)
    first = _start(client, startedAt=began, clientKey="k1")
    again = _start(client, 200, startedAt=_at(minutes=-30), clientKey="k1")
    assert again["runId"] == first["runId"] and again["startedAt"] == began


def test_an_anonymous_caller_cannot_backdate(client):
    before = datetime.now(timezone.utc)
    run = _start(client, headers=ANON, startedAt=_at(minutes=-30))
    assert datetime.fromisoformat(run["startedAt"]) >= before - timedelta(seconds=1)
