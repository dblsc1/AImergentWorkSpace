#!/usr/bin/env python3
"""CI 按改动范围决定跑哪些 job：标准输入给改动的文件（一行一个），标准输出给 ``<组>=true|false``。

    gh api repos/<仓>/pulls/<N>/files --paginate --jq '.[].filename' | python tools/ci_changed_areas.py >> "$GITHUB_OUTPUT"

一个 job 属于一个组，组为 true 才跑（.github/workflows/ci.yml 里每个 job 的 ``if:``）。
拿不准就全跑：认不出的路径、空的清单、动了 .github/ —— 每个组都是 true。
只对 PR 用；合并之后分支上的那一轮照旧全跑，那是兜底。
"""

from __future__ import annotations

import sys
from pathlib import PurePosixPath

AREAS = ("nexus", "mcp", "agent", "pages", "ai_detector", "installer", "assembly")

#: 前端几个模块互相借静态文件（顶栏、共享的泳道脚本、宠物清单、设计 tokens），所以一起跑「页面」。
#: 安装器的测试核对这些目录里的文件在不在；组装冒烟核对页面引用的每个静态文件取得到——两组都带上
#: （页面测试本来就要三分多钟，带上起容器的那几个 job 不多等）。
FRONTEND = {"pages", "installer", "assembly"}

#: 目录前缀 → 组，从上往下取第一个对上的。
MODULE_AREAS = {
    "modules/nexus-core/": {"nexus"},
    "modules/mcp/": {"mcp"},
    "modules/agent/": {"agent"},
    "modules/ai-detector/": {"ai_detector", "mcp"},   # mcp 的测试读 ai-detector/health.go
    "modules/hive/": FRONTEND,
    "modules/ring/": FRONTEND,
    "modules/assistant/": FRONTEND,
    "modules/desktop-pet/": FRONTEND,
    "modules/nginx-docker/": FRONTEND,
    "contracts/design": FRONTEND,                     # 设计 tokens（.md 与 .css）：「ring 令牌兜底」读它
    "contracts/auth.gate.v1/stub/admin/": FRONTEND,     # 管理页
    "contracts/auth.gate.v1/stub/web/": FRONTEND,       # 登录页；两页的浏览器测试都在「assistant 页面测试」里跑
    "contracts/auth.gate.v1/tests/test_admin_page.py": FRONTEND,
    "contracts/auth.gate.v1/tests/test_login_page.py": FRONTEND,
    "contracts/": {"installer", "assembly"},
    "tools/": {"installer", "assembly"},
    "deploy/": {"installer", "assembly", "agent"},
    "release/": {"installer", "assembly", "agent"},
}

#: GitHub 的「PR 改动文件」接口最多给 3000 个：到了这个数清单可能不全，全跑。
FILE_LIST_CAP = 3000

#: 这些文件决定镜像怎么构建、组装怎么生成：在哪个模块里都要把组装、安装器那几个 job 带上。
BUILD_FILES = {"Dockerfile", "requirements.txt", "package.json", "package-lock.json", "go.mod", "go.sum", "module.yaml", "pyproject.toml"}


def areas_of(path: str) -> set[str] | None:
    """这个文件牵涉哪些组；空集 = 只是文档，不用跑；None = 认不出，全跑。"""
    name = PurePosixPath(path).name
    at_root = "/" not in path
    if path.startswith("docs/") or (at_root and (name.endswith(".md") or name in ("LICENSE", ".gitignore"))):
        return set()  # 只有根目录的 .md 与 docs/ 算纯文档：别处的 .md 有测试在读（模块的契约文本、contracts/ 的契约）
    module = next((areas for prefix, areas in MODULE_AREAS.items() if path.startswith(prefix)), None)
    if module is None:
        return None
    if name.endswith(".md") and path.startswith("contracts/") and not path.startswith("contracts/design"):
        return {"installer"}  # 契约文本：tools/install.py 从里面读 provides / consumes，tools 的测试也读
    found = set(module)
    if name in BUILD_FILES or name.endswith(".Dockerfile") or name.startswith("docker-compose"):
        found |= {"installer", "assembly"}
    return found


def areas(paths: list[str]) -> dict[str, bool]:
    if len(paths) >= FILE_LIST_CAP:
        return dict.fromkeys(AREAS, True)
    wanted: set[str] = set()
    for path in paths:
        found = areas_of(path)
        if found is None:
            return dict.fromkeys(AREAS, True)
        wanted |= found
    return {area: (area in wanted) for area in AREAS} if paths else dict.fromkeys(AREAS, True)


def main() -> int:
    paths = [line.strip() for line in sys.stdin if line.strip()]
    for area, wanted in areas(paths).items():
        print(f"{area}={'true' if wanted else 'false'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
