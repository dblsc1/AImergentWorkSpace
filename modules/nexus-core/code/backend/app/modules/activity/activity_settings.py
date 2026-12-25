"""账号设置 ``activity_settings``（契约 v2.38「六、账号设置」）与第一次打开 ``tiers`` 时的旧规则迁移。

没有文档 = 缺省（``version: 0``，``tiers: false``，``tiersSince: null``，``agentDirect`` 全 false）。``PUT`` 整份替换（严格校验在 HTTP 层，422），
只许人，须带 ``If-Match: "<version>"``（缺 428、不符 412，同 detector 规则）；``tiersSince`` 与 ``version`` 由服务端写，客户端给的忽略。
``tiers`` 从关到开：``tiersSince`` = 此刻。``tiers`` 开着时 ``auto_entry`` 不再自动记录、``service.confirm`` 回 409（见 ``tiers_on``），并按契约「四」对账（``reconcile.py``）。

迁移（第一次打开，幂等，按旧规则 id）：每条生效的旧式规则（``enabled`` 不为 false、带 ``taskId`` / ``projectId``、``mode`` 不是 ai、还没 ``migrated``）
紧挨着它后面插一条第一级规则（``kind: "block"``，同 ``app`` / ``title``，``block`` = ``note`` 截到 64 字符，没有就用「旧规则 <id>」，重名加「 (2)」「 (3)」；
规则 id 由旧规则 id 派生，重跑不会重复）；``confidence ≥ 0.9`` 的再写一条第二级规则（该块名 → 原目标，``via: "migration"``，同块名已有就不动）；
旧规则原地标 ``migrated: true``。经 detector 规则仓库整套替换写入，``version`` +1；没有要迁的就不写。迁移后总数超过 500 → 整个 PUT 409，什么都不改。
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from ...tenant import current as current_tenant
from . import block_rules, blocks_repo
from .proposals import ConflictError

DEFAULT_THRESHOLD = 80
MAX_DOMAINS = 200
AGENT_OFF = {"enabled": False, "windowsClassify": False, "honeycombRecords": False, "honeycombCreate": False}
AGENT_FRESH = {"enabled": True, "windowsClassify": True, "honeycombRecords": False, "honeycombCreate": False}
DEFAULT_PACKS = {"claude-code": "claude", "codex": "gpt", "gemini-cli": "gemini", "*": "deepseek"}
_DOMAIN = re.compile(r"^(\*\.)?[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$")


def clean_domains(items: list[str]) -> list[str] | None:
    """onboarding.v1「六」：转小写、去重保序；任何一条不合格 → None。"""
    out: list[str] = []
    for raw in items:
        d = raw.lower()
        if not 1 <= len(d) <= 253 or not _DOMAIN.match(d):
            return None
        if d not in out:
            out.append(d)
    return out


def add_domain(domain: str) -> None:
    """onboarding.v1「六」：人对浏览器块 assign / split / claim 后自动加；已在规则里或已满 200 条就不加（不报错）。"""
    from . import block_display  # noqa: PLC0415

    user = current_tenant()
    domain = (clean_domains([domain]) or [""])[0]
    for _ in range(3):
        cur = get()
        rules = cur["browserDomains"]
        if not domain or block_display._allowed(domain, rules) or len(rules) >= MAX_DOMAINS:  # noqa: SLF001
            return
        if blocks_repo.put_settings(user, cur["version"], {"browserDomains": [*rules, domain]}):
            return


def _fresh_install(user: str) -> dict | None:
    """onboarding.v1「七」：没文档、规则版本 0、租户没有任何事件 → upsert 建一份（并发只建一份）。"""
    from ...repo import get_db  # noqa: PLC0415
    from ..detector import repo as detector_repo  # noqa: PLC0415

    if (detector_repo.get_rules(user) or {}).get("version", 0) or get_db()["events"].find_one({"user": user}, {"_id": 1}):
        return None
    now = datetime.now(timezone.utc)
    blocks_repo.insert_settings_if_absent(user, {"tiers": True, "tiersSince": now, "agentDirect": AGENT_FRESH,
                                                 "updatedAt": now, "migratedAt": now})
    return blocks_repo.get_settings(user)


def get() -> dict:
    user = current_tenant()
    doc = blocks_repo.get_settings(user) or _fresh_install(user) or {}
    return {"version": doc.get("version", 0), "tiers": doc.get("tiers", False), "tiersSince": doc.get("tiersSince"),
            "agentDirect": {**AGENT_OFF, **doc.get("agentDirect", {})},
            "highConfidenceThresholdPercent": doc.get("highConfidenceThresholdPercent", DEFAULT_THRESHOLD),
            "liveAskMinutes": doc.get("liveAskMinutes", 5), "liveAskEnabled": doc.get("liveAskEnabled", True),
            "browserDomains": doc.get("browserDomains", []), "onboardingDoneAt": doc.get("onboardingDoneAt"),
            "pet": doc.get("pet", {"packsByTool": DEFAULT_PACKS})}


def onboarding_done() -> dict:
    """``onboardingDoneAt`` = 此刻（已有就不变，也不动 version）。"""
    user = current_tenant()
    for _ in range(5):
        cur = get()
        if cur["onboardingDoneAt"]:
            return cur
        if blocks_repo.put_settings(user, cur["version"], {"onboardingDoneAt": datetime.now(timezone.utc)}):
            return get()
    raise ConflictError("设置一直在被改，没写进去，请重试")


def tiers_on() -> bool:
    """当前租户打开了三级分类吗（契约「六」）。"""
    return bool((blocks_repo.get_settings(current_tenant()) or {}).get("tiers"))


def put(if_match: str | None, tiers: bool, agent_direct: dict, threshold: int | None = None, extra: dict | None = None, request=None) -> dict:
    from ..detector.rules import RulesError, _if_match  # noqa: PLC0415 —— detector 反过来 import activity，顶层 import 成环

    expected = _if_match(if_match)
    user, now = current_tenant(), datetime.now(timezone.utc)
    doc = blocks_repo.get_settings(user) or {}
    old_direct = {**AGENT_OFF, **doc.get("agentDirect", {})}
    agent_direct = {**old_direct, **agent_direct}  # v2.74：请求里没给的分开关（老客户端不知道 honeycombCreate）保留原值
    fields = {"tiers": tiers, "agentDirect": agent_direct, "updatedAt": now,
              "tiersSince": now if tiers and not doc.get("tiers") else doc.get("tiersSince")}
    if threshold is not None:  # 省了保留原值
        fields["highConfidenceThresholdPercent"] = threshold
    fields.update(extra or {})  # liveAskMinutes / liveAskEnabled / browserDomains / pet：只含请求里给了的
    if doc.get("version", 0) != expected:
        raise RulesError(412, f"设置已被改过（你基于 v{expected}，现在是 v{doc.get('version', 0)}）：请重新读取后再改", currentVersion=doc.get("version", 0))
    if tiers and not doc.get("migratedAt"):
        # 版本已核对（412 的请求到不了这里，没有副作用）；迁移失败（含 409）就整个 PUT 失败：设置不变。
        # 已知窗口：核对到下面的设置 CAS 之间若别处也改了设置，PUT 报 412，但迁移（幂等）已做完；重试时 migratedAt 还没有，会再跑一遍什么也不改。
        migrate(user)
        fields["migratedAt"] = now
    if not blocks_repo.put_settings(user, expected, fields):
        raise RulesError(412, "设置刚被别处改过：请重新读取后再改", currentVersion=(blocks_repo.get_settings(user) or {}).get("version", 0))
    from . import decision_audit, reconcile  # noqa: PLC0415 —— 对账 import 的东西多，放到用时

    changed = {k: v for k, v in agent_direct.items() if v != old_direct.get(k)}
    if changed:  # v2.74「五」：开关的改动进改动记录
        decision_audit.record_settings_change(request, changed, {k: old_direct.get(k) for k in changed})

    reconcile.kick()  # 契约「四」：tiers 变化 → 尽快对账（关着 / 刚关掉什么都不做）
    return get()


def _unique(name: str, taken: set[str]) -> str:
    out, n = name, 1
    while out in taken:
        n += 1
        suffix = f" ({n})"
        out = name[:64 - len(suffix)] + suffix
    taken.add(out)
    return out


def migrate(user: str) -> int:
    """返回迁了几条旧规则。顺序：预检上限 → 规则集 CAS 写入 → 第二级规则（按 rid 幂等；也补上之前崩在 CAS 与此之间留下的）。"""
    from ..detector import repo as detector_repo  # noqa: PLC0415
    from ..detector import rules as detector_rules  # noqa: PLC0415
    from ..detector import window_rules  # noqa: PLC0415

    for _ in range(window_rules._TRIES):  # noqa: SLF001
        doc = detector_repo.get_rules(user) or {}
        old = doc.get("rules", [])
        todo = [r for r in old if not r.get("kind") and not r.get("migrated") and r.get("enabled") is not False
                and r.get("mode") != "ai" and (r.get("taskId") or r.get("projectId"))]
        if len(old) + len(todo) > detector_rules.MAX_RULES:
            raise ConflictError(f"迁移后规则会有 {len(old) + len(todo)} 条，超过 {detector_rules.MAX_RULES} 条上限 "
                                f"{len(old) + len(todo) - detector_rules.MAX_RULES} 条：请先删掉一些规则再打开三级分类")
        by_id = {r["id"]: r for r in old}
        taken = {r["block"] for r in old if r.get("kind") == "block"}
        rules, pairs = [], []  # pairs：要有第二级规则的 (块名, 旧规则)
        for r in old:
            rid = "rm_" + hashlib.sha256(r["id"].encode()).hexdigest()[:12]
            if r not in todo:
                rules.append(r)
                if r.get("migrated") and rid in by_id:  # 之前迁过的：第二级规则可能没写成，补
                    pairs.append((by_id[rid]["block"], r))
                continue
            name = _unique((r.get("note") or "").strip()[:64].strip() or f"旧规则 {r['id']}"[:64].strip(), taken)
            rules.append({**r, "migrated": True})
            if rid not in by_id:
                rules.append(detector_rules._validate([{"id": rid, "kind": "block", "app": r.get("app"), "title": r.get("title"),  # noqa: SLF001
                                                        "block": name, "enabled": True}])[0])
            pairs.append((name, r))
        pairs = [(n, r) for n, r in pairs if r.get("confidence", 0.9) >= 0.9]
        fresh = len(pairs) - len(blocks_repo.rules_by_keys(user, [n for n, _ in pairs]))
        if blocks_repo.rule_count(user) + fresh > blocks_repo.MAX_RULES:
            raise ConflictError(f"迁移会让第二级规则超过 {blocks_repo.MAX_RULES} 条上限：请先删掉一些第二级规则再打开三级分类")
        if todo and detector_repo.replace_rules(user, doc.get("version", 0), rules, datetime.now(timezone.utc)) is None:
            continue  # 撞版本：重读重来
        for name, r in pairs:  # CAS 之后再写（同块名已有的不动）
            block_rules.create(name, r.get("taskId"), r.get("projectId"), via="migration",
                               author="ai" if r.get("author") == "assistant" else "human", keep_existing=True)
        return len(todo)
    raise RuntimeError("分类规则一直被别处改动，迁移没写成；请重试")
