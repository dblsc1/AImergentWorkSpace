"""HTTP 层（v2.66 私人文件夹清单）：路径、入参。**不许有业务判断。**

哪一边能调（管理端口 / 员工一边）用依赖挡在请求体校验之前：从错的一边试探的人拿不到体的格式。

自成一个路由、带完整前缀（同 ``private_usage``）；范围由 ``app/scope.py`` 的放行表挡：这些路径不在上报面里。
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ...tenant import PATTERN
from . import service

PATH = "/agents/private-folders"

router = APIRouter(tags=["agents"])


class FolderRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=1024)
    clientKey: str = Field(min_length=1, max_length=128)


class FolderWithdrawIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=128)


class FolderDecisionIn(FolderWithdrawIn):
    decision: Literal["approved", "rejected"]


class FoldersAllowedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed: StrictBool


@router.get(PATH)
def read_private_folders() -> dict:
    return service.read()


@router.post(PATH, dependencies=[Depends(service.require_employee_side)])
def request_private_folder(body: FolderRequestIn, response: Response) -> dict:
    folder, created = service.request_folder(body.path, body.clientKey)
    response.status_code = 201 if created else 200
    return folder


@router.post(f"{PATH}/withdraw", dependencies=[Depends(service.require_employee_side)])
def withdraw_private_folder(body: FolderWithdrawIn) -> dict:
    return service.withdraw(body.id)


@router.post(f"{PATH}/decision", dependencies=[Depends(service.require_admin_port)])
def decide_private_folder(body: FolderDecisionIn) -> dict:
    return service.decide(body.id, body.decision)


@router.put(f"{PATH}/allowed", dependencies=[Depends(service.require_admin_port)])
def allow_private_folders(body: FoldersAllowedIn) -> dict:
    return service.set_allowed(body.allowed)


TEAM_PATH = "/team/private-folders"


class TeamFolderDecisionIn(FolderDecisionIn):
    user: str = Field(pattern=PATTERN.pattern)  # 租户 id 的格式同 X-Nexus-Tenant


@router.get(TEAM_PATH, dependencies=[Depends(service.require_admin_port)])
def list_pending_private_folders_of_all_employees() -> dict:
    return service.list_pending_across_tenants()


@router.post(f"{TEAM_PATH}/decision", dependencies=[Depends(service.require_admin_port)])
def decide_private_folder_of_an_employee(body: TeamFolderDecisionIn) -> dict:
    return service.decide_in_tenant(body.user, body.id, body.decision)
