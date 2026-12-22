"""私人文件夹只报用量（契约 v2.65；对外协议 ``contracts/agent.lane.v1``「私人文件夹」）。

要害：只存按天的 token 合计与有无申报；累计值取最大、两台机器相加、``declared`` 每台机器最近一次为准、任一台为真即真；
write 令牌才能报，read 能读，report / 匿名两头都不通。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

URL = "/api/core/agents/private-usage"
A = {"X-Nexus-Tenant": "ch_aaaa"}
B = {"X-Nexus-Tenant": "ch_bbbb"}
WRITE = {"X-Nexus-Scope": "write", "Authorization": "Bearer t"}
READ = {"X-Nexus-Scope": "read", "Authorization": "Bearer t"}
REPORT = {"X-Nexus-Scope": "report", "Authorization": "Bearer t"}
ANON = {"X-Nexus-Scope": "report", "X-Nexus-Anonymous": "1"}


def _day(offset: int = 0) -> str:
    return (datetime.now(timezone.utc).date() + timedelta(days=offset)).isoformat()


def _tokens(i=0, c=0, o=0, r=0) -> dict:
    return {"input": i, "cachedInput": c, "output": o, "reasoningOutput": r}


def _post(client, *, headers=None, expect=200, **over):
    body = {"date": _day(), "clientKey": "m1", "declared": True, **over}
    resp = client.post(URL, json=body, headers=headers or {})
    assert resp.status_code == expect, resp.text
    return resp.json()


def _get(client, query="", headers=None, expect=200):
    resp = client.get(URL + query, headers=headers or {})
    assert resp.status_code == expect, resp.text
    return resp.json()


def test_nothing_reported_is_all_zero_and_not_declared(client):
    assert _get(client) == {"declared": False, "tokens": _tokens(), "days": []}


def test_report_without_tokens_counts_zero_and_declares(client):
    out = _post(client)
    assert out == {"date": _day(), "declared": True, "tokens": _tokens()}
    assert _get(client) == {"declared": True, "tokens": _tokens(), "days": [{"date": _day(), "tokens": _tokens()}]}


def test_cumulative_values_keep_the_maximum_per_field(client):
    _post(client, tokens=_tokens(100, 50, 20, 5))
    out = _post(client, tokens=_tokens(80, 70, 30, 1))  # 乱序 / 重启后从小数报起：每个数各取大
    assert out["tokens"] == _tokens(100, 70, 30, 5)
    assert _get(client)["tokens"] == _tokens(100, 70, 30, 5)


def test_two_client_keys_add_up_and_days_are_ascending(client):
    _post(client, clientKey="m1", tokens=_tokens(10, 0, 4, 0))
    out = _post(client, clientKey="m2", tokens=_tokens(5, 1, 3, 2))
    assert out["tokens"] == _tokens(15, 1, 7, 2)
    _post(client, date=_day(-1), tokens=_tokens(1, 0, 1, 0))
    got = _get(client, f"?from={_day(-1)}&to={_day()}")
    assert [d["date"] for d in got["days"]] == [_day(-1), _day()]
    assert got["tokens"] == _tokens(16, 1, 8, 2)
    assert _get(client)["tokens"] == _tokens(15, 1, 7, 2)  # 缺省 = 今天


def test_declared_latest_wins_per_client_key_and_any_true_across_keys(client):
    _post(client, clientKey="m1", declared=True)
    assert _get(client)["declared"] is True
    _post(client, clientKey="m1", declared=False)
    assert _get(client)["declared"] is False
    _post(client, clientKey="m2", declared=True)
    assert _get(client)["declared"] is True
    _post(client, clientKey="m2", declared=False)
    assert _get(client)["declared"] is False


def test_declared_is_not_limited_to_the_date_range(client):
    _post(client, date=_day(-20), declared=True)
    assert _get(client, f"?from={_day()}&to={_day()}") == {"declared": True, "tokens": _tokens(), "days": []}


@pytest.mark.parametrize("over", [
    {"date": _day(2)}, {"date": _day(-32)}, {"date": "2026-02-30"}, {"date": "26-1-1"},
    {"clientKey": ""}, {"clientKey": "x" * 129},
    {"declared": 1}, {"declared": "true"},
    {"tokens": {"input": 1}}, {"tokens": _tokens(1, 2, 0, 0)}, {"tokens": _tokens(-1, 0, 0, 0)},
    {"folder": "/home/x/secret"}, {"model": "gpt"}, {"project": "p"},
])
def test_body_rules_422(client, over):
    _post(client, expect=422, **over)


def test_missing_declared_or_date_is_422(client):
    assert client.post(URL, json={"date": _day(), "clientKey": "m"}).status_code == 422
    assert client.post(URL, json={"clientKey": "m", "declared": True}).status_code == 422


def test_date_edges_are_accepted(client):
    _post(client, date=_day(1))
    _post(client, date=_day(-31))


@pytest.mark.parametrize("query", [
    f"?from={_day()}&to={_day(-1)}", f"?from={_day(-92)}&to={_day()}", "?from=nope", "?from=2026-02-30", "?to=2026-13-01",
])
def test_range_rules_422(client, query):
    _get(client, query, expect=422)


def test_span_of_92_days_is_fine(client):
    assert _get(client, f"?from={_day(-91)}&to={_day()}")["days"] == []


def test_scope_matrix(client):
    _post(client, headers=WRITE)
    assert _get(client, headers=WRITE)["declared"] is True
    assert _get(client, headers={"X-Nexus-Scope": "read"})["declared"] is True  # 管理员看成员
    assert _get(client, headers=READ)["declared"] is True
    body = {"date": _day(), "clientKey": "m1", "declared": True}
    for headers in (READ, REPORT, ANON):
        assert client.post(URL, json=body, headers=headers).status_code == 403
    for headers in (REPORT, ANON):
        assert client.get(URL, headers=headers).status_code == 403


def test_tenants_do_not_see_each_other(client):
    _post(client, headers=A, tokens=_tokens(9, 0, 9, 0))
    _post(client, headers=B, clientKey="m1", declared=False, tokens=_tokens(1, 0, 1, 0))
    assert _get(client, headers=A) == {"declared": True, "tokens": _tokens(9, 0, 9, 0),
                                       "days": [{"date": _day(), "tokens": _tokens(9, 0, 9, 0)}]}
    assert _get(client, headers=B)["declared"] is False
    assert _get(client, headers=B)["tokens"] == _tokens(1, 0, 1, 0)


def test_nothing_about_folders_is_stored(client):
    from app.repo import get_db  # noqa: PLC0415

    _post(client, tokens=_tokens(1, 0, 1, 0))
    docs = list(get_db()["agent_private_usage"].find({}, {"_id": 0})) + list(get_db()["agent_private_declared"].find({}, {"_id": 0}))
    assert docs and all(set(d) <= {"user", "date", "clientKey", "declared", "receivedAt", *_tokens()} for d in docs)
