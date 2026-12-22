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
    _start(client, 422, startedAt=_at(days=-8), heartbeat=True)        # 带心跳的：早于此刻 7 天以上
    _start(client, 422, startedAt=_at(hours=-25))                      # 不带心跳的：24 小时以上
    _start(client, 422, startedAt=_at(hours=-13))                      # 不发心跳的：早于遗忘超时（缺省 12 小时）也不收
    run = _start(client, startedAt=_at(seconds=120))                   # 容差内的超前：当此刻
    assert datetime.fromisoformat(run["startedAt"]) <= datetime.now(timezone.utc)
    assert _db()["agent_runs"].count_documents({}) == 1


def test_a_heartbeat_run_may_start_up_to_a_day_back(client):
    began = _at(hours=-13)
    run = _start(client, startedAt=began, heartbeat=True)
    assert run["startedAt"] == began
    assert client.post(f"{AGENTS}/{run['runId']}/heartbeat", json={}).status_code == 200
    assert "closing" not in _run(run["runId"])


def test_a_heartbeat_run_may_start_six_days_back_but_not_eight(client):
    began = _at(days=-6)
    run = _start(client, startedAt=began, heartbeat=True)
    assert run["startedAt"] == began
    assert client.post(f"{AGENTS}/{run['runId']}/heartbeat", json={}).json()["applied"] is True
    _start(client, 422, startedAt=_at(days=-8), heartbeat=True)
    _start(client, 422, startedAt=_at(hours=-25))                      # 不带心跳的仍是 24 小时


def test_a_local_offset_is_stored_as_utc_so_the_last_signal_never_moves_back(client):
    """要害：lastSeenAt 的单调是比字符串（repo._seen_max）。原样存 ``+08:00`` 的写法，头一次心跳就会把
    lastSeenAt 拉回开始时刻，运行随后按失联关掉。"""
    local = timezone(timedelta(hours=8))
    began = datetime.now(local) - timedelta(minutes=40)
    run = _start(client, startedAt=began.isoformat(), heartbeat=True)
    assert run["startedAt"].endswith("+00:00") and datetime.fromisoformat(run["startedAt"]) == began
    assert client.post(f"{AGENTS}/{run['runId']}/heartbeat", json={}).status_code == 200
    doc = _run(run["runId"])
    assert datetime.fromisoformat(doc["lastSeenAt"]) > began + timedelta(minutes=39)
    assert [a["runId"] for a in client.get(f"{API}/views/current").json()["agents"]] == [run["runId"]]   # 读端会收掉失联的：它还在
    mid = (began + timedelta(minutes=10)).isoformat()                  # 本地偏移写的相位：不早于开始，不被钳
    assert client.post(f"{AGENTS}/{run['runId']}/phase", json={"phase": "working", "at": mid}).json()["applied"] is True
    assert _run(run["runId"])["phases"][-1]["at"] == mid


def test_a_retry_with_the_same_client_key_does_not_move_the_start(client):
    began = _at(minutes=-10)
    first = _start(client, startedAt=began, clientKey="k1")
    again = _start(client, 200, startedAt=_at(minutes=-30), clientKey="k1")
    assert again["runId"] == first["runId"] and again["startedAt"] == began


def test_an_anonymous_caller_cannot_backdate(client):
    before = datetime.now(timezone.utc)
    run = _start(client, headers=ANON, startedAt=_at(minutes=-30))
    assert datetime.fromisoformat(run["startedAt"]) >= before - timedelta(seconds=1)
