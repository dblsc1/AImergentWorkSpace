"""上报被收下就推进「最近一次上报」（契约 v2.70）：六个上报端点回 2xx 的才算，4xx 不算。

放在一处而不是六个端点各抄一份：哪些路径算上报只看 ``scope.REPORT`` 加私人用量，新加上报端点只改那一处。
必须是最里层的中间件（先于租户中间件加进 app），这样响应开始时租户还在。
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from starlette.concurrency import run_in_threadpool

from ...scope import REPORT
from ...tenant import current
from . import repo

PRIVATE_USAGE = "/api/core/agents/private-usage"
log = logging.getLogger("uvicorn.error")


def _counts(method: str, path: str) -> bool:
    return method == "POST" and (path == PRIVATE_USAGE or REPORT.fullmatch(path) is not None)


class LastReportMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope_, receive, send):
        if scope_["type"] != "http" or not _counts(scope_["method"], scope_["path"]):
            await self.app(scope_, receive, send)
            return

        async def touch_on_success(message):
            if message["type"] == "http.response.start" and 200 <= message["status"] < 300:
                try:
                    await run_in_threadpool(repo.advance, current(), datetime.now(timezone.utc))
                except Exception:  # noqa: BLE001 —— 记不上时刻不许把已经办成的上报变成 500
                    log.exception("推进最近一次上报的时刻失败")
            await send(message)

        await self.app(scope_, receive, touch_on_success)
