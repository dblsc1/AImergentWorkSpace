"""人点「批准」「不要」留一条审计（契约 v2.69）：对一条提议、一份 AI 报告（整份，或其中一项）。

路由只调这里：先记下决定之前的状态，调原来的批准 / 不要，**办成了**才记一条；没办成（抛错、没有从待办变成已决定）不记。
批准带出来的建对象、改对象、删对象照旧各有自己的一条（planner 的写入口记的）。
"""

from __future__ import annotations

import logging

from ...tenant import current as current_tenant
from ..planner import audit, guard
from . import new_items, reports, reports_repo

_WINDOW_NAME_FALLBACK = "这些窗口"
log = logging.getLogger("uvicorn.error")


def _source(request) -> str:
    """来源认不出按 ``unverified`` 记——批准 / 不要 / 改设置本来不看这个凭据头，不能因为要留痕多出一道 403。"""
    try:
        return guard.resolve_source(request.headers)
    except Exception:  # noqa: BLE001
        return guard.SOURCE_UNVERIFIED


def record_settings_change(request, changes: dict, before: dict) -> None:
    """v2.74「五」：``PUT activity/settings`` 改了 ``agentDirect`` 的键。设置已经写进去了：这一条记不上只留日志，不许把办成的 PUT 变成 500。"""
    try:
        audit.record(actor="human", source=_source(request), op=audit.OP_UPDATE, object_type="settings", object_id="agentDirect",
                     high_risk=False, outcome=audit.OUTCOME_APPLIED, changes=changes, before=before)
    except Exception:  # noqa: BLE001
        log.exception("设置改动的审计没记上：agentDirect")


def _record(request, op: str, object_type: str, object_id: str, kind: str, name_of, before_status: str) -> None:
    """决定已经办成了才到这里：这一条记不上（取名、认来源、写库出错）只留日志，不许把办成的决定变成 500。"""
    try:
        audit.record(actor="human", source=_source(request), op=op, object_type=object_type, object_id=object_id,
                     high_risk=False, outcome=audit.OUTCOME_APPLIED,
                     changes={"kind": kind, "name": name_of()}, before={"status": before_status})
    except Exception:  # noqa: BLE001
        log.exception("批准 / 不要的审计没记上：%s %s/%s", op, object_type, object_id)


# ------------------------------------------------ 提议

def _proposal_name(d: dict) -> str:
    """提议在页面上的名字：新项目 / 新任务是它的名字，改动是被改的那个对象，其余是窗口 / 块 / 规则。"""
    kind = d["kind"]
    if kind == "change":
        return d.get("snapName") or d.get("name") or d["targetId"]
    if kind == "ignore":
        return d["app"]
    if kind == "windowRule":
        return d["rule"].get("app") or "窗口规则"
    if kind in ("blockRule", "blockAction"):
        return d["blockKey"]
    if kind == "sessionChange":
        return "日程改动"
    return d["name"]


def approve_proposal(item_id: str, request, edit: dict | None) -> dict:
    before = new_items._get(current_tenant(), item_id)  # noqa: SLF001
    out = new_items.approve(item_id, request, True, edit)
    if before is not None and before["status"] == "pending" and out["status"] == "accepted":
        _record(request, audit.OP_APPROVE, "proposals", item_id, before["kind"], lambda: _proposal_name(before), "pending")
    return out


def reject_proposal(item_id: str, request) -> dict:
    before = new_items._get(current_tenant(), item_id)  # noqa: SLF001
    out = new_items.reject(item_id, True)
    if before is not None and before["status"] == "pending" and out["status"] == "rejected":
        _record(request, audit.OP_REJECT, "proposals", item_id, before["kind"], lambda: _proposal_name(before), "pending")
    return out


# ------------------------------------------------ 报告

def _item_name(user: str, item: dict) -> str:
    """同蜂巢页卡片上的名字：先是窗口名（时间最长的那段的标题，没有标题用应用名；不止一个窗口加「（等 N 个窗口）」），没有再是新任务名。"""
    docs = reports_repo.suggestions(user, item["suggestionIds"])
    sugs = [docs[s] for s in item["suggestionIds"] if s in docs]
    if sugs:
        best = max(sugs, key=lambda s: s["durationSeconds"])
        name = best.get("title") or best.get("app") or ""
        distinct = len({s.get("title") or s.get("app") or "" for s in sugs})
        if name:
            return f"{name}（等 {distinct} 个窗口）" if distinct > 1 else name
    if item.get("newTask"):
        return item["newTask"]["name"]
    return _WINDOW_NAME_FALLBACK if item["kind"] == "dismiss" else item["reason"]


def _item_before(report_id: str, item_id: str) -> dict | None:
    doc = reports_repo.get(current_tenant(), report_id)
    return next((i for i in doc["items"] if i["id"] == item_id), None) if doc else None


def approve_report(report_id: str, request) -> dict:
    before = reports_repo.get(current_tenant(), report_id)
    out = reports.approve_all(report_id, request)
    if before is not None and out["applied"] > 0:
        _record(request, audit.OP_APPROVE, "reports", report_id, "report", lambda: before["summary"], before["status"])
    return out


def reject_report(report_id: str, request) -> dict:
    before = reports_repo.get(current_tenant(), report_id)
    out = reports.reject_report(report_id)
    if before is not None and before["status"] == "pending" and out["status"] == "rejected":
        _record(request, audit.OP_REJECT, "reports", report_id, "report", lambda: before["summary"], "pending")
    return out


def approve_report_item(report_id: str, item_id: str, task_id: str | None, project_id: str | None, request) -> dict:
    before = _item_before(report_id, item_id)
    out = reports.approve_item(report_id, item_id, task_id, project_id, request)
    if before is not None and before["status"] in reports_repo.OPEN and out["status"] == "applied":
        _record(request, audit.OP_APPROVE, "reports", f"{report_id}/{item_id}", before["kind"],
                lambda: _item_name(current_tenant(), before), before["status"])
    return out


def reject_report_item(report_id: str, item_id: str, request) -> dict:
    before = _item_before(report_id, item_id)
    out = reports.reject_item(report_id, item_id)
    if before is not None and before["status"] != "rejected" and out["status"] == "rejected":
        _record(request, audit.OP_REJECT, "reports", f"{report_id}/{item_id}", before["kind"],
                lambda: _item_name(current_tenant(), before), before["status"])
    return out
