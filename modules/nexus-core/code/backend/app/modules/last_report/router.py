"""HTTP 层（v2.70）：``GET /api/core/agents/last-report``。**不许有业务判断。**

自成一个路由、带完整前缀（同 ``private_usage``）：``timer/router.agents_router`` 的 ``/{runId}/…`` 与匿名上报依赖都不沾。
读要 ``read`` 范围：由 ``app/scope.py`` 的放行表挡（GET 不在上报面里）。
"""

from __future__ import annotations

from fastapi import APIRouter

from ...tenant import current
from . import repo

router = APIRouter(tags=["agents"])


@router.get("/agents/last-report")
def read_last_report() -> dict:
    return {"at": repo.latest(current())}
