"""私人文件夹测试的共用常量与小工具。"""

from __future__ import annotations

import json

URL = "/api/core/agents/private-folders"
A = {"X-Nexus-Tenant": "ch_aaaa"}
B = {"X-Nexus-Tenant": "ch_bbbb"}
ADMIN = {"X-Nexus-Port": "admin"}
WRITE = {"X-Nexus-Scope": "write", "Authorization": "Bearer t"}
READ = {"X-Nexus-Scope": "read", "Authorization": "Bearer t"}
REPORT = {"X-Nexus-Scope": "report", "Authorization": "Bearer t"}
ANON = {"X-Nexus-Scope": "report", "X-Nexus-Anonymous": "1"}
PATH = "/home/a/x"


def allow(client, tenant=A, value=True):
    resp = client.put(f"{URL}/allowed", json={"allowed": value}, headers={**tenant, **ADMIN})
    assert resp.status_code == 200, resp.text
    return resp.json()


def ask(client, path=PATH, key="m1", tenant=A, expect=201):
    # 手写 JSON（ensure_ascii）：孤立代理码点只能以 \\udXXX 转义的形式上线
    raw = json.dumps({"path": path, "clientKey": key})
    resp = client.post(URL, content=raw, headers={**tenant, "Content-Type": "application/json"})
    assert resp.status_code == expect, resp.text
    return resp.json()


def decide(client, folder_id, decision, tenant=A, expect=200):
    resp = client.post(f"{URL}/decision", json={"id": folder_id, "decision": decision}, headers={**tenant, **ADMIN})
    assert resp.status_code == expect, resp.text
    return resp.json()


def withdraw(client, folder_id, tenant=A, expect=200):
    resp = client.post(f"{URL}/withdraw", json={"id": folder_id}, headers=tenant)
    assert resp.status_code == expect, resp.text
    return resp.json()


def listing(client, tenant=A):
    resp = client.get(URL, headers=tenant)
    assert resp.status_code == 200, resp.text
    return resp.json()


def approved(client, path=PATH, key="m1", tenant=A):
    allow(client, tenant)
    folder = ask(client, path, key, tenant)
    return decide(client, folder["id"], "approved", tenant)
