"""契约 v2.71：分了两个端口时，员工一边的事件入口不收代理运行。

要害：员工不能凭空造一条运行，也不能抢先用 ``agent:<runId>`` 顶掉真的那一条。
"""

from __future__ import annotations

import pytest

API = "/api/core"
AGENTS = f"{API}/agents"
EMPLOYEE = {"X-Nexus-Port": "employee"}
ADMIN = {"X-Nexus-Port": "admin"}


def _db():
    from app.repo import get_db  # noqa: PLC0415

    return get_db()


def _envelope(source: str, dedupe_key: str, type_: str = "agent.run.completed") -> dict:
    return {
        "spec": "yq-event/v1", "id": f"evt_{dedupe_key.replace(':', '_')}", "dedupeKey": dedupe_key,
        "type": type_, "user": "u_local", "source": source, "time": "2026-09-28T10:00:00+00:00",
        "subject": {"zone": "z1", "project": "p1", "task": "t1"},
        "data": {"agent": "a", "tool": "t", "startAt": "2026-09-28T09:00:00+00:00",
                 "durationSeconds": 60, "outcome": "done"},
    }


def _agent_events() -> list[dict]:
    return list(_db()["events"].find({"type": "agent.run.completed"}, {"_id": 0}))


@pytest.mark.parametrize("headers", [
    [("X-Nexus-Port", "employee")],
    [("X-Nexus-Port", "anything")],
    [("X-Nexus-Port", "admin"), ("X-Nexus-Port", "admin")],  # 重复：网关只会给一个，不算管理端口
])
@pytest.mark.parametrize("source", ["agent-hook", "my-own-hook"])
def test_employee_side_cannot_write_an_agent_run_through_the_event_entry(client, headers, source):
    body = client.post(f"{API}/events", json=_envelope(source, "made-up"), headers=headers).json()
    assert (body["accepted"], len(body["rejected"])) == (0, 1) and "v2.71" in body["rejected"][0]["reason"]
    assert _agent_events() == []


def test_employee_side_cannot_use_the_agent_hook_source_with_another_type(client):
    body = client.post(f"{API}/events", json=_envelope("agent-hook", "x", "session.completed"), headers=EMPLOYEE).json()
    assert body["accepted"] == 0 and len(body["rejected"]) == 1


def test_the_rest_of_a_batch_is_still_taken(client):
    ok = {**_envelope("timer-x", "human-1", "session.completed"),
          "data": {"startAt": "2026-09-28T09:00:00+00:00", "durationSeconds": 60}}
    body = client.post(f"{API}/events", json=[_envelope("agent-hook", "made-up"), ok], headers=EMPLOYEE).json()
    assert [r["index"] for r in body["rejected"]] == [0]


@pytest.mark.parametrize("headers", [{}, ADMIN])
def test_single_port_and_admin_port_are_unchanged(client, headers):
    body = client.post(f"{API}/events", json=_envelope("my-own-hook", "kept"), headers=headers).json()
    assert body["accepted"] == 1 and len(_agent_events()) == 1


def test_a_run_reported_on_the_employee_side_still_closes_into_one_event(client):
    """服务端自己组的那条不受影响：从员工一边 start / stop，照样落一条。"""
    run = client.post(f"{AGENTS}/start", json={"agent": "claude-code", "tool": "Bash"}, headers=EMPLOYEE).json()
    stop = client.post(f"{AGENTS}/{run['runId']}/stop", json={"outcome": "done"}, headers=EMPLOYEE)
    assert stop.status_code == 200, stop.text
    events = _agent_events()
    assert [e["dedupeKey"] for e in events] == [f"agent:{run['runId']}"] and events[0]["source"] == "agent-hook"


def test_employee_cannot_take_the_place_of_an_open_runs_closing_event(client):
    """抢先塞一条同 dedupeKey 的：被拒，真的那条照常落账、相位不丢。"""
    run = client.post(f"{AGENTS}/start", json={"agent": "claude-code", "tool": "Bash"}, headers=EMPLOYEE).json()
    fake = {**_envelope("agent-hook", f"agent:{run['runId']}"),
            "data": {"agent": "claude-code", "tool": "Bash", "startAt": "2026-09-28T09:00:00+00:00",
                     "durationSeconds": 1, "outcome": "done", "unverified": True}}
    assert client.post(f"{API}/events", json=fake, headers=EMPLOYEE).json()["accepted"] == 0
    stop = client.post(f"{AGENTS}/{run['runId']}/stop", json={"outcome": "done"}, headers=EMPLOYEE).json()
    assert stop.get("duplicate") is not True
    events = _agent_events()
    assert len(events) == 1 and events[0]["data"].get("unverified") is not True
