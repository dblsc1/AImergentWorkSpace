"""代理运行的 token 用量（契约 v2.63「代理的 token 用量」，唯一事实源）。

适配器每轮结束报一次「这条运行开始以来的累计值」（``agent.lane.v1``「用量」）。在跑时是 ``agent_runs``
文档上的 ``usage`` 数组，结束时随那一条 ``agent.run.completed`` 落账（``agents.snapshot_data``）。

- **每次上报原样存、按 at 排**，同相位（``agent_phases.py``）。按天怎么分是读方的事。
- **运行的用量 = 各次上报里每个数的最大值**（``agents.usage_totals``）：累计值本来只增不减；适配器重启后
  从小数报起也不会把总数报小。
- 写入同相位：乐观锁 + 「未关闭」条件的单文档更新，关闭标记一打就落空。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from ..planner.errors import NotFoundError, UnprocessableError
from . import agents, repo
from .agent_phases import _CAS_RETRIES, CLOCK_SKEW, _insert_sorted

#: 上报条数上限。到了上限，新的一条并进按 at 排最后的那条（每个数取大、时刻取晚），总数不受影响。
MAX_USAGE = 2000


def _closed_out(user: str, run_id: str, run: dict | None) -> dict:
    if run is None:
        stored = agents.events_service.find_by_dedupe(user, agents.SOURCE, agents._dedupe_key(run_id))
        if stored is None:
            raise NotFoundError(f"代理运行不存在：{run_id!r}")
        tokens = (stored.get("data") or {}).get("tokens")
    else:
        tokens = agents.usage_totals(run.get("usage"))
    return {"runId": run_id, "applied": False, "reason": "closed", "tokens": tokens}


def record(
    run_id: str, at_raw: str, model: str | None, tokens: dict[str, int], user: str,
    *, now: Callable[[], datetime],
) -> dict:
    right_now = now()
    at = agents.ts(at_raw)  # 入口已校验带偏移
    if at > right_now + CLOCK_SKEW:
        raise UnprocessableError(f"at 超前服务端时钟 300 秒以上：{at_raw!r}")
    agents._expire(user, right_now)  # 写端点：先收超时，超时的运行下面回 closed
    model = agents.clean(model)

    for _ in range(_CAS_RETRIES):
        run = repo.get_agent_run(user, run_id)
        if run is None or "closing" in run:
            return _closed_out(user, run_id, run)
        started = agents.ts(run["startedAt"])
        at_str = run["startedAt"] if at < started else at_raw  # 早于起点钳到起点
        at_eff = max(at, started)
        points = list(run.get("usage") or [])

        duplicate = any(
            agents.ts(p["at"]) == at_eff and all(p.get(f) == tokens[f] for f in agents.USAGE_FIELDS) for p in points
        )
        if not duplicate:
            entry = {"at": at_str, **tokens, **({"model": model} if model else {})}
            if len(points) >= MAX_USAGE:
                last = points[-1]
                later = entry if agents.ts(entry["at"]) >= agents.ts(last["at"]) else last
                points[-1] = {**later, **{f: max(last.get(f) or 0, tokens[f]) for f in agents.USAGE_FIELDS}}
            else:
                _insert_sorted(points, entry)
            if not repo.cas_agent_run(user, run_id, run.get("v"), {"usage": points}, right_now.isoformat()):
                continue  # 并发写抢先或刚被关闭：重读重算
        elif not repo.touch_agent_run(user, run_id, right_now.isoformat()):  # 重复的上报也是一次信号
            return _closed_out(user, run_id, repo.get_agent_run(user, run_id))
        return {"runId": run_id, "applied": not duplicate, "reason": "duplicate" if duplicate else None,
                "tokens": agents.usage_totals(points)}
    raise RuntimeError(f"用量写入争用未决：{run_id!r}")
