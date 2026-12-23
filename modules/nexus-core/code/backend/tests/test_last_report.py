"""v2.70：最近一次上报的时刻——六个上报端点回 2xx 才推进，4xx 不推进，只增不减。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from _member_deletes_common import A, B, API, db

LAST = f"{API}/agents/last-report"
AGENTS = f"{API}/agents"
PRIVATE_USAGE = f"{AGENTS}/private-usage"
READ = {"X-Nexus-Scope": "read", "Authorization": "Bearer t"}
REPORT = {"X-Nexus-Scope": "report", "Authorization": "Bearer t"}


def _at() -> str:
    return datetime.now(timezone.utc).isoformat()


def _last(client, headers=None):
    resp = client.get(LAST, headers=headers or {})
    assert resp.status_code == 200, resp.text
    return resp.json()["at"]


def _start(client, headers=None):
    resp = client.post(f"{AGENTS}/start", json={"agent": "cc", "tool": "codex"}, headers=headers or {})
    assert resp.status_code == 201, resp.text
    return resp.json()["runId"]


def _approved_private_folder(client, tenant):
    from _private_folders_common import allow, approved  # noqa: PLC0415

    allow(client, tenant)
    approved(client, tenant=tenant)


def test_null_until_something_is_received_then_iso_utc(client):
    assert _last(client) is None
    _start(client)
    at = _last(client)
    assert datetime.fromisoformat(at).utcoffset() == timedelta(0) and abs(datetime.now(timezone.utc) - datetime.fromisoformat(at)) < timedelta(minutes=1)
    assert db()["agent_report_latest"].count_documents({}) == 1


def test_each_of_the_six_report_endpoints_advances_it(client):
    _approved_private_folder(client, A)
    calls = [
        lambda r: client.post(f"{AGENTS}/start", json={"agent": "cc", "tool": "codex"}, headers=A),
        lambda r: client.post(f"{AGENTS}/{r}/phase", json={"phase": "working", "at": _at()}, headers=A),
        lambda r: client.post(f"{AGENTS}/{r}/heartbeat", json={}, headers=A),
        lambda r: client.post(f"{AGENTS}/{r}/usage", json={"at": _at(), "tokens": {"input": 1, "cachedInput": 0, "output": 0, "reasoningOutput": 0}}, headers=A),
        lambda r: client.post(PRIVATE_USAGE, json={"date": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "clientKey": "m1"}, headers=A),
        lambda r: client.post(f"{AGENTS}/{r}/stop", json={"outcome": "done"}, headers=A),
    ]
    run = _start(client, A)
    seen = [_last(client, A)]
    for call in calls:
        db()["agent_report_latest"].update_one({"user": "ch_aaaa"}, {"$set": {"at": datetime(2020, 1, 1)}})  # 往回拨，看这一个能不能推回来
        resp = call(run)
        assert resp.status_code in (200, 201), (resp.status_code, resp.text)
        now = _last(client, A)
        assert datetime.fromisoformat(now).year >= 2026
        seen.append(now)
    assert all(s for s in seen)


def test_a_refused_report_does_not_advance_it(client):
    _start(client)
    mark = datetime(2020, 1, 1)
    db()["agent_report_latest"].update_one({"user": "u_local"}, {"$set": {"at": mark}})
    run = _start(client)
    db()["agent_report_latest"].update_one({"user": "u_local"}, {"$set": {"at": mark}})
    assert client.post(f"{AGENTS}/start", json={"nonsense": 1}).status_code == 422  # 体不合格
    assert client.post(f"{AGENTS}/r_nope/stop", json={"outcome": "done"}).status_code in (404, 409)
    assert client.post(f"{AGENTS}/{run}/heartbeat", json={"nonsense": 1}).status_code == 422
    assert client.post(f"{AGENTS}/{run}/phase", json={"phase": "working", "at": _at()}, headers={"X-Nexus-Scope": "bogus"}).status_code == 403
    assert client.post(PRIVATE_USAGE, json={"date": "2026-01-01", "clientKey": "m1"}).status_code == 403  # 没有算数的文件夹
    assert _last(client) == "2020-01-01T00:00:00+00:00"


def test_it_never_goes_backwards(client):
    _start(client)
    future = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1)
    db()["agent_report_latest"].update_one({"user": "u_local"}, {"$set": {"at": future}})
    _start(client)
    assert datetime.fromisoformat(_last(client)).replace(tzinfo=None) == future.replace(microsecond=future.microsecond // 1000 * 1000)


def test_it_is_per_tenant_and_reading_needs_read_scope(client):
    _start(client, A)
    assert _last(client, A) and _last(client, B) is None
    assert client.get(LAST, headers=READ).status_code == 200
    assert client.get(LAST, headers=REPORT).status_code == 403
    assert client.get(LAST, headers={"X-Nexus-Scope": "report", "X-Nexus-Anonymous": "1"}).status_code == 403


def test_the_static_path_is_not_swallowed_by_the_run_routes(client):
    assert client.get(LAST).status_code == 200 and client.post(LAST, json={}).status_code == 405
