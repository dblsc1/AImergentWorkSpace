"""私人文件夹清单（契约 v2.66）：员工申请、管理员批准、开关。

要害是谁能做什么（管理端口 / 员工一边 / 范围 / 租户）与路径规则；每一行都有测试。
"""

from __future__ import annotations

import json

import pytest

from _private_folders_common import A, ADMIN, PATH, URL, allow, approved, ask, decide, listing, withdraw


# ---------------------------------------------------------------- 清单与状态


def test_default_is_not_allowed_and_empty(client):
    assert client.get(URL).json() == {"allowed": False, "folders": []}


def test_request_while_not_allowed_is_403_and_stores_nothing(client):
    ask(client, expect=403)
    allow(client)
    assert listing(client)["folders"] == []


def test_admin_allows_then_request_is_listed_pending(client):
    assert allow(client) == {"allowed": True}
    folder = ask(client)
    assert set(folder) == {"id", "path", "clientKey", "status", "requestedAt", "decidedAt"}
    assert (folder["path"], folder["clientKey"], folder["status"], folder["decidedAt"]) == (PATH, "m1", "pending", None)
    assert folder["requestedAt"].endswith("+00:00")
    assert listing(client) == {"allowed": True, "folders": [folder]}


def test_same_request_again_is_200_and_unchanged(client):
    allow(client)
    first = ask(client)
    assert ask(client, expect=200) == first
    decide(client, first["id"], "approved")
    again = ask(client, expect=200)
    assert again["status"] == "approved" and again["decidedAt"] is not None
    assert len(listing(client)["folders"]) == 1


def test_same_path_other_client_key_is_another_entry(client):
    allow(client)
    one, two = ask(client, key="m1"), ask(client, key="m2")
    assert one["id"] != two["id"]
    assert [f["clientKey"] for f in listing(client)["folders"]] == ["m1", "m2"]


def test_decision_approved_rejected_idempotent_and_revoke(client):
    allow(client)
    folder = ask(client)
    ok = decide(client, folder["id"], "approved")
    assert ok["status"] == "approved" and ok["decidedAt"]
    assert decide(client, folder["id"], "approved") == ok  # 同一个决定再来一次：结果相同
    revoked = decide(client, folder["id"], "rejected")  # 撤销已批准的
    assert revoked["status"] == "rejected" and revoked["decidedAt"]
    assert decide(client, folder["id"], "rejected") == revoked
    assert listing(client)["folders"] == [revoked]


def test_withdraw_then_decision_is_409_and_withdraw_is_repeatable(client):
    allow(client)
    folder = ask(client)
    gone = withdraw(client, folder["id"])
    assert gone["status"] == "withdrawn"
    decide(client, folder["id"], "approved", expect=409)
    decide(client, folder["id"], "rejected", expect=409)
    assert withdraw(client, folder["id"]) == gone
    assert listing(client)["folders"][0]["status"] == "withdrawn"


@pytest.mark.parametrize("how", ["rejected", "withdrawn"])
def test_rerequest_goes_back_to_pending_with_decided_at_cleared(client, how):
    allow(client)
    folder = ask(client)
    if how == "rejected":
        decide(client, folder["id"], "rejected")
    else:
        decide(client, folder["id"], "approved")
        withdraw(client, folder["id"])
    again = ask(client, expect=200)
    assert (again["id"], again["status"], again["decidedAt"]) == (folder["id"], "pending", None)
    assert again["requestedAt"] >= folder["requestedAt"]
    assert listing(client)["folders"] == [again]


def test_unknown_id_is_404_for_withdraw_and_decision(client):
    allow(client)
    withdraw(client, "nope", expect=404)
    decide(client, "nope", "approved", expect=404)


def test_switch_off_keeps_the_list_and_on_again_restores_it(client):
    folder = approved(client)
    assert allow(client, value=False) == {"allowed": False}
    assert listing(client) == {"allowed": False, "folders": [folder]}
    ask(client, "/other", expect=403)
    allow(client)
    assert listing(client)["folders"] == [folder]


def test_listed_by_request_time(client):
    allow(client)
    ids = [ask(client, f"/p{i}")["id"] for i in range(5)]
    assert [f["id"] for f in listing(client)["folders"]] == ids


# ---------------------------------------------------------------- 路径


@pytest.mark.parametrize("raw, stored", [
    ("/home/a/x", "/home/a/x"), ("C:\\Users\\a\\x", "C:\\Users\\a\\x"), ("c:/x", "c:/x"),
    ("\\\\server\\share\\x", "\\\\server\\share\\x"),
    ("/home/a/x/", "/home/a/x"), ("/home/a/x//", "/home/a/x"), ("C:\\Users\\a\\x\\", "C:\\Users\\a\\x"),
    ("c:/x/", "c:/x"), ("\\\\server\\share\\", "\\\\server\\share"), ("/", "/"), ("///", "/"),
    ("C:\\", "C:\\"), ("C:\\\\", "C:\\"), ("d:/", "d:/"),
    ("/Home/../A b/é 中文/", "/Home/../A b/é 中文"),  # 不折叠大小写、不解析 ..
    ("/" + "a" * 1023, "/" + "a" * 1023),
])
def test_path_accepted_and_normalised(client, raw, stored):
    allow(client)
    assert ask(client, raw)["path"] == stored


@pytest.mark.parametrize("raw", [
    "", " ", "home/a", "./x", "../x", "~/x", "C:", "C:x", "1:/x", "CC:\\x", " /x", "file:///x",
    "\\", "\\\\", "\\\\\\", "\\x", "/" + "a" * 1024, "/" + "a" * 1100,
])
def test_path_rejected_422(client, raw):
    allow(client)
    ask(client, raw, expect=422)
    assert listing(client)["folders"] == []


@pytest.mark.parametrize("char", [
    "\x00", "\x01", "\n", "\r", "\t", "\x1b", "\x1f", "\x7f", "\x80", "\x85", "\x9f",
    "\u2028", "\u2029", "\u200e", "\u200f", "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",
    "\u2066", "\u2067", "\u2068", "\u2069", "\ud800", "\udfff",
])
def test_path_forbidden_characters_422_anywhere(client, char):
    allow(client)
    for raw in (f"/a{char}b", f"/ab{char}", f"/{char}ab", f"C:\\a{char}"):
        ask(client, raw, expect=422)
    assert listing(client)["folders"] == []


@pytest.mark.parametrize("char", [
    "\u00ad", "\u061c", "\u180e", "\u200b", "\u200c", "\u200d", "\u2060", "\u2064", "\u206a", "\ufeff", "\ufff9", "\U000e0001", "\U000e0041",  # Cf
    "\u00a0", "\u1680", "\u2000", "\u200a", "\u202f", "\u205f", "\u3000",  # 普通空格之外的空格
    "\u034f", "\u115f", "\u1160", "\u2800", "\u3164", "\uffa0", "\ufe00", "\ufe0f", "\U000e0100",  # 显示成空白的
    "\ue000", "\ufdd0", "\uffff", "\U0001fffe", "\u0378",  # 私用、非字符、未分配
])
def test_path_unseen_characters_422(client, char):
    """管理员照着显示出来的字批准：看不见的、看着像空白的都不收（审核 2026-12-23）。"""
    allow(client)
    for raw in (f"/home/a{char}b", f"/home/ab{char}", f"C:\\Work{char}"):
        ask(client, raw, expect=422)
    assert listing(client)["folders"] == []


@pytest.mark.parametrize("raw", ["/home/diary ", "/home/ diary", "/home/a /b", "C:\\Work \\x", "C:\\ Work", "/home/diary /"])
def test_path_segment_edge_spaces_422(client, raw):
    allow(client)
    ask(client, raw, expect=422)


def test_path_ordinary_text_still_passes(client):
    allow(client)
    for raw in ("/home/dev/my notes", "C:\\Users\\张三\\私人 项目", "/home/dev/ไทย/ทดสอบ", "/home/dev/tiếng Việt", "/srv/日記/メモ"):
        assert ask(client, raw)["path"] == raw


def test_path_1024_code_points_is_the_limit(client):
    allow(client)
    assert len(ask(client, "/" + "语" * 1023)["path"]) == 1024
    ask(client, "/" + "语" * 1024, expect=422)


def test_path_forbidden_characters_checked_before_and_after_stripping(client):
    allow(client)
    ask(client, "/a\u202e/", expect=422)


@pytest.mark.parametrize("key", ["", "k" * 129, "k\x00", "k\ud800"])
def test_client_key_bounds_422(client, key):
    allow(client)
    ask(client, key=key, expect=422)


def test_client_key_128_is_fine(client):
    allow(client)
    assert len(ask(client, key="k" * 128)["clientKey"]) == 128


@pytest.mark.parametrize("body", [
    {"path": PATH}, {"clientKey": "m"}, {"path": PATH, "clientKey": "m", "status": "approved"},
    {"path": PATH, "clientKey": "m", "id": "x"}, {"path": 1, "clientKey": "m"}, {"path": None, "clientKey": "m"},
])
def test_request_body_shape_422(client, body):
    allow(client)
    assert client.post(URL, json=body, headers=A).status_code == 422


def test_other_bodies_reject_extra_and_bad_fields_422(client):
    allow(client)
    folder = ask(client)
    adm = {**A, **ADMIN}
    for path, body, headers in [
        ("/withdraw", {"id": folder["id"], "x": 1}, A), ("/withdraw", {}, A), ("/withdraw", {"id": ""}, A),
        ("/decision", {"id": folder["id"]}, adm), ("/decision", {"decision": "approved"}, adm),
        ("/decision", {"id": folder["id"], "decision": "pending"}, adm),
        ("/decision", {"id": folder["id"], "decision": "withdrawn"}, adm),
        ("/decision", {"id": folder["id"], "decision": "approved", "x": 1}, adm),
    ]:
        assert client.post(URL + path, json=body, headers=headers).status_code == 422, (path, body)
    assert listing(client)["folders"][0]["status"] == "pending"


@pytest.mark.parametrize("value", [1, 0, "true", "false", None, [], {}, "yes"])
def test_allowed_must_be_a_strict_boolean(client, value):
    resp = client.put(f"{URL}/allowed", json={"allowed": value}, headers={**A, **ADMIN})
    assert resp.status_code == 422
    assert listing(client)["allowed"] is False


def test_allowed_body_rejects_missing_and_extra(client):
    adm = {**A, **ADMIN}
    assert client.put(f"{URL}/allowed", json={}, headers=adm).status_code == 422
    assert client.put(f"{URL}/allowed", json={"allowed": True, "x": 1}, headers=adm).status_code == 422
    assert listing(client)["allowed"] is False


# ---------------------------------------------------------------- 50 项

def test_fifty_entries_limit_withdrawn_do_not_count(client):
    allow(client)
    ids = [ask(client, f"/p{i}")["id"] for i in range(50)]
    ask(client, "/p50", expect=422)
    ask(client, "/p3", expect=200)  # 已有的原样回，不算新增
    withdraw(client, ids[0])
    assert ask(client, "/p50")["status"] == "pending"  # 撤回的让出位置
    ask(client, "/p51", expect=422)
    ask(client, "/p0", expect=422)  # 撤回的回到 pending 也要占位置
    decide(client, ids[1], "rejected")
    assert ask(client, "/p1", expect=200)["status"] == "pending"  # rejected 本来就占着位置，回 pending 不超
    assert len(listing(client)["folders"]) == 51


def test_hard_cap_of_200_entries_counts_withdrawn_and_never_blocks_existing(client):
    from app.repo import get_db  # noqa: PLC0415

    allow(client)
    first = ask(client, "/p0")
    withdraw(client, first["id"])
    docs = [{"user": "ch_aaaa", "id": f"x{i}", "path": f"/x{i}", "clientKey": "m1", "status": "withdrawn",
             "requestedAt": "2026-01-01T00:00:00+00:00", "decidedAt": None} for i in range(199)]
    get_db()["agent_private_folders"].insert_many(docs)  # 共 200 项，全是撤回的（不占 50 的位置）
    ask(client, "/new", expect=422)  # 第 201 个新建
    assert ask(client, "/p0", expect=200)["status"] == "pending"  # 已有的照常（撤回的重新申请）
    ask(client, "/p0", expect=200)
    ask(client, "/new", tenant={"X-Nexus-Tenant": "ch_bbbb"}, expect=403)  # 别的租户不受影响（它没开关）
