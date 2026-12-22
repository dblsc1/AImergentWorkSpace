"""私人用量（契约 v2.66）：只有这个租户此刻有算数的文件夹才收；累计值取最大、两台机器相加；
write 令牌才能报、只在员工一边，read 能读，report / 匿名两头都不通。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

URL = "/api/core/agents/private-usage"
FOLDERS = "/api/core/agents/private-folders"
A = {"X-Nexus-Tenant": "ch_aaaa"}
B = {"X-Nexus-Tenant": "ch_bbbb"}
ADMIN = {"X-Nexus-Port": "admin"}
WRITE = {"X-Nexus-Scope": "write", "Authorization": "Bearer t"}
READ = {"X-Nexus-Scope": "read", "Authorization": "Bearer t"}
REPORT = {"X-Nexus-Scope": "report", "Authorization": "Bearer t"}
ANON = {"X-Nexus-Scope": "report", "X-Nexus-Anonymous": "1"}


def _count(client, key="m1", tenant=None, path=None):
    """让 (tenant, key) 有算数的文件夹：开关开、批准一个。"""
    tenant = tenant or {}
    admin = {**tenant, **ADMIN}
    assert client.put(f"{FOLDERS}/allowed", json={"allowed": True}, headers=admin).status_code == 200
    resp = client.post(FOLDERS, json={"path": path or f"/home/{key}/secret", "clientKey": key}, headers=tenant)
    assert resp.status_code in (200, 201), resp.text
    done = client.post(f"{FOLDERS}/decision", json={"id": resp.json()["id"], "decision": "approved"}, headers=admin)
    assert done.status_code == 200, done.text
    return resp.json()["id"]


@pytest.fixture()
def counted(client):
    """默认租户（u_local）带着 m1 / m2 两台机器的已批准文件夹。"""
    _count(client, "m1")
    _count(client, "m2")


def _day(offset: int = 0) -> str:
    return (datetime.now(timezone.utc).date() + timedelta(days=offset)).isoformat()


def _tokens(i=0, c=0, o=0, r=0) -> dict:
    return {"input": i, "cachedInput": c, "output": o, "reasoningOutput": r}


def _post(client, *, headers=None, expect=200, **over):
    body = {"date": _day(), "clientKey": "m1", **over}
    resp = client.post(URL, json=body, headers=headers or {})
    assert resp.status_code == expect, resp.text
    return resp.json()


def _get(client, query="", headers=None, expect=200):
    resp = client.get(URL + query, headers=headers or {})
    assert resp.status_code == expect, resp.text
    return resp.json()


def _folder_ids(client, tenant=None):
    return [f["id"] for f in client.get(FOLDERS, headers=tenant or {}).json()["folders"]]


# ---------------------------------------------------------------- 谁的用量才收


def test_refused_without_any_folder_and_nothing_is_stored(client):
    _post(client, expect=403)
    assert _get(client) == {"tokens": _tokens(), "days": []}


def test_refused_while_the_folder_is_only_pending(client):
    client.put(f"{FOLDERS}/allowed", json={"allowed": True}, headers=ADMIN)
    client.post(FOLDERS, json={"path": "/home/a", "clientKey": "m1"})
    _post(client, expect=403)


def test_refused_when_the_switch_is_off_even_with_an_approved_folder(client):
    _count(client)
    client.put(f"{FOLDERS}/allowed", json={"allowed": False}, headers=ADMIN)
    _post(client, expect=403)


def test_refused_when_the_approved_folder_has_another_client_key(client):
    _count(client, "m1")
    _post(client, clientKey="m2", expect=403)
    _post(client, clientKey="m1")


@pytest.mark.parametrize("change", ["rejected", "withdrawn"])
def test_refused_after_approval_is_revoked_or_withdrawn(client, change):
    folder_id = _count(client)
    _post(client)
    if change == "rejected":
        client.post(f"{FOLDERS}/decision", json={"id": folder_id, "decision": "rejected"}, headers=ADMIN)
    else:
        client.post(f"{FOLDERS}/withdraw", json={"id": folder_id})
    _post(client, expect=403)
    assert _get(client)["tokens"] == _tokens()  # 之前报过的 0 照读；被拒的没写


def test_accepted_again_after_switch_back_on_and_one_other_folder_is_enough(client):
    _count(client, "m1", path="/a")
    folder = client.post(FOLDERS, json={"path": "/b", "clientKey": "m1"}).json()
    client.post(f"{FOLDERS}/decision", json={"id": folder["id"], "decision": "rejected"}, headers=ADMIN)
    _post(client)  # /a 仍批准着
    client.put(f"{FOLDERS}/allowed", json={"allowed": False}, headers=ADMIN)
    _post(client, expect=403)
    client.put(f"{FOLDERS}/allowed", json={"allowed": True}, headers=ADMIN)
    _post(client)


def test_admin_port_cannot_report_usage(client, counted):
    _post(client, headers=ADMIN, expect=403)
    assert _get(client, headers=ADMIN) == {"tokens": _tokens(), "days": []}  # 读两边都行
    assert _get(client)["days"] == []


def test_admin_header_variants_are_not_admin_for_reporting(client, counted):
    for value in ("Admin", "admin, admin", "user"):
        _post(client, headers={"X-Nexus-Port": value})  # 不是管理端口 = 员工一边
    assert client.post(URL, json={"date": _day(), "clientKey": "m1"},
                       headers=[("X-Nexus-Port", "admin"), ("X-Nexus-Port", "admin")]).status_code == 200


# ---------------------------------------------------------------- 用量本身


def test_nothing_reported_is_all_zero(client):
    assert _get(client) == {"tokens": _tokens(), "days": []}


def test_report_without_tokens_counts_zero(client, counted):
    out = _post(client)
    assert out == {"date": _day(), "tokens": _tokens()}
    assert _get(client) == {"tokens": _tokens(), "days": [{"date": _day(), "tokens": _tokens()}]}


def test_cumulative_values_keep_the_maximum_per_field(client, counted):
    _post(client, tokens=_tokens(100, 50, 20, 5))
    out = _post(client, tokens=_tokens(80, 70, 30, 1))  # 乱序 / 重启后从小数报起：每个数各取大
    assert out["tokens"] == _tokens(100, 70, 30, 5)
    assert _get(client)["tokens"] == _tokens(100, 70, 30, 5)


def test_max_holds_under_concurrent_reports(client, counted):
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: _post(client, tokens=_tokens(n, n, n, n)), range(1, 40)))
    assert _get(client)["tokens"] == _tokens(39, 39, 39, 39)


def test_two_client_keys_add_up_and_days_are_ascending(client, counted):
    _post(client, clientKey="m1", tokens=_tokens(10, 0, 4, 0))
    out = _post(client, clientKey="m2", tokens=_tokens(5, 1, 3, 2))
    assert out["tokens"] == _tokens(15, 1, 7, 2)
    _post(client, date=_day(-1), tokens=_tokens(1, 0, 1, 0))
    got = _get(client, f"?from={_day(-1)}&to={_day()}")
    assert [d["date"] for d in got["days"]] == [_day(-1), _day()]
    assert got["tokens"] == _tokens(16, 1, 8, 2)
    assert _get(client)["tokens"] == _tokens(15, 1, 7, 2)  # 缺省 = 今天


def test_totals_per_day(client, counted):
    _post(client, date=_day(-2), tokens=_tokens(3, 0, 0, 0))
    _post(client, date=_day(-2), clientKey="m2", tokens=_tokens(4, 0, 0, 0))
    _post(client, date=_day(0), tokens=_tokens(0, 0, 9, 0))
    got = _get(client, f"?from={_day(-2)}&to={_day()}")
    assert got["days"] == [{"date": _day(-2), "tokens": _tokens(7)}, {"date": _day(), "tokens": _tokens(0, 0, 9, 0)}]
    assert got["tokens"] == _tokens(7, 0, 9, 0)


def test_the_declared_field_is_gone(client, counted):
    _post(client, declared=True, expect=422)
    _post(client, declared=False, expect=422)
    assert "declared" not in _post(client)
    assert "declared" not in _get(client)


def test_twenty_client_keys_per_tenant_and_a_21st_is_422(client):
    for i in range(20):
        _count(client, f"k{i}")
        _post(client, clientKey=f"k{i}", tokens=_tokens(i))
    _count(client, "k20")
    _post(client, clientKey="k20", expect=422)
    out = _post(client, clientKey="k5", tokens=_tokens(100))  # 已有的 key 照常
    assert out["tokens"]["input"] == sum(range(20)) - 5 + 100
    _count(client, "k0", tenant=B)  # 别的租户有自己的 20
    _post(client, clientKey="k0", headers=B)


@pytest.mark.parametrize("over", [
    {"date": _day(2)}, {"date": _day(-32)}, {"date": "2026-02-30"}, {"date": "26-1-1"},
    {"clientKey": ""}, {"clientKey": "x" * 129},
    {"tokens": {"input": 1}}, {"tokens": _tokens(1, 2, 0, 0)}, {"tokens": _tokens(-1, 0, 0, 0)},
    {"folder": "/home/x/secret"}, {"model": "gpt"}, {"project": "p"}, {"declared": True},
])
def test_body_rules_422(client, counted, over):
    _post(client, expect=422, **over)


def test_missing_date_or_client_key_is_422(client, counted):
    assert client.post(URL, json={"clientKey": "m1"}).status_code == 422
    assert client.post(URL, json={"date": _day()}).status_code == 422


def test_date_edges_are_accepted(client, counted):
    _post(client, date=_day(1))
    _post(client, date=_day(-31))


@pytest.mark.parametrize("query", [
    f"?from={_day()}&to={_day(-1)}", f"?from={_day(-92)}&to={_day()}", "?from=nope", "?from=2026-02-30", "?to=2026-13-01",
])
def test_range_rules_422(client, query):
    _get(client, query, expect=422)


def test_span_of_92_days_is_fine(client):
    assert _get(client, f"?from={_day(-91)}&to={_day()}")["days"] == []


# ---------------------------------------------------------------- 范围与租户


def test_scope_matrix(client):
    _count(client)
    _post(client, headers=WRITE)
    assert _get(client, headers=WRITE)["tokens"] == _tokens()
    assert _get(client, headers={"X-Nexus-Scope": "read"})["days"]  # 管理员看成员
    assert _get(client, headers=READ)["days"]
    assert _get(client, headers={**READ, **ADMIN})["days"]
    body = {"date": _day(), "clientKey": "m1"}
    for headers in (READ, REPORT, ANON, {**READ, **ADMIN}, {**WRITE, **ADMIN}):
        assert client.post(URL, json=body, headers=headers).status_code == 403, headers
    for headers in (REPORT, ANON, {**ANON, **ADMIN}):
        assert client.get(URL, headers=headers).status_code == 403


def test_tenants_do_not_see_or_use_each_others_folders(client):
    _count(client, tenant=A)
    _post(client, headers=B, expect=403)  # A 的批准不算 B 的
    _post(client, headers=A, tokens=_tokens(9, 0, 9, 0))
    assert _get(client, headers=A) == {"tokens": _tokens(9, 0, 9, 0),
                                       "days": [{"date": _day(), "tokens": _tokens(9, 0, 9, 0)}]}
    assert _get(client, headers=B) == {"tokens": _tokens(), "days": []}
    assert _get(client) == {"tokens": _tokens(), "days": []}


def test_nothing_about_folders_is_stored_with_the_usage(client, counted):
    from app.repo import get_db  # noqa: PLC0415

    _post(client, tokens=_tokens(1, 0, 1, 0))
    docs = list(get_db()["agent_private_usage"].find({}, {"_id": 0}))
    assert docs and all(set(d) <= {"user", "date", "clientKey", *_tokens()} for d in docs)


def test_first_write_lost_race_is_retried(client, counted, monkeypatch):
    """两个请求同时新建同一行：输的那个撞唯一索引，再来一次就落在已有的行上（审核 2026-12-23）。"""
    from pymongo.errors import DuplicateKeyError  # noqa: PLC0415

    from app.modules.private_usage import repo  # noqa: PLC0415

    real, calls = repo._col(), []

    class LosesOnce:
        def update_one(self, *args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise DuplicateKeyError("dup")
            return real.update_one(*args, **kwargs)

        def __getattr__(self, name):
            return getattr(real, name)

    monkeypatch.setattr(repo, "_col", lambda: LosesOnce())
    assert _post(client, tokens=_tokens(3, 0, 1, 0))["tokens"] == _tokens(3, 0, 1, 0)
    assert len(calls) == 2
