"""HTTP 层（v2.68）：管理员看、恢复、清除员工删掉的分区、项目、任务。**不许有业务判断。**

哪一边能调用依赖挡在请求体校验之前：从错的一边试探的人拿不到体的格式。
路由必须先于 ``unified_router`` 的 ``/{type}`` 兜底注册（见 main.py）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from . import deleted, guard

router = APIRouter(prefix="/planner/deleted", tags=["planner-deleted"], dependencies=[Depends(deleted.require_admin_port)])


class DeletedRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objectType: str = Field(min_length=1, max_length=32)  # 不认识的类型是 404，不是 422
    objectId: str = Field(min_length=1, max_length=128)


@router.get("")
def list_deleted() -> dict:
    return deleted.listing()


@router.post("/restore")
def restore_deleted(body: DeletedRef, request: Request) -> dict:
    return deleted.restore(body.objectType, body.objectId, guard.resolve_source(request.headers))


@router.post("/purge", status_code=204)
def purge_deleted(body: DeletedRef, request: Request) -> Response:
    deleted.purge(body.objectType, body.objectId, guard.resolve_source(request.headers))
    return Response(status_code=204)
