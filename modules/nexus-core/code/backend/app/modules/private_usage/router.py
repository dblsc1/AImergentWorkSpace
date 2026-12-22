"""HTTP 层（v2.66）：路径、入参。**不许有业务判断。**

自成一个路由、带完整前缀：``timer/router.agents_router`` 挂着匿名上报的依赖，这里不能沾。
范围（write 才能写、read 才能读）由 ``app/scope.py`` 的放行表挡：这条路径不在上报面里。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from ..timer.router import TokenCounts
from ..private_folders.service import require_employee_side
from . import service

PATH = "/agents/private-usage"
_DAY = r"^\d{4}-\d{2}-\d{2}$"

router = APIRouter(tags=["agents"])


class PrivateUsageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: str = Field(pattern=_DAY)
    clientKey: str = Field(min_length=1, max_length=128)
    tokens: TokenCounts | None = None


@router.post(PATH, dependencies=[Depends(require_employee_side)])
def report_private_usage(body: PrivateUsageIn) -> dict:
    tokens = body.tokens.model_dump() if body.tokens else dict.fromkeys(service.repo.TOKEN_FIELDS, 0)
    return service.report(body.date, body.clientKey, tokens)


@router.get(PATH)
def read_private_usage(
    from_: str | None = Query(None, alias="from", pattern=_DAY),
    to: str | None = Query(None, pattern=_DAY),
) -> dict:
    return service.read(from_, to)
