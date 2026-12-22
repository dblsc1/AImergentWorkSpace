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

#: 模块目录 → 组。前端几个模块互相借静态文件（顶栏、共享的泳道脚本、宠物清单），所以归同一组「页面」。
MODULE_AREAS = {
    "modules/nexus-core/": {"nexus"},
    "modules/mcp/": {"mcp"},
    "modules/agent/": {"agent"},
    "modules/ai-detector/": {"ai_detector"},
    "modules/hive/": {"pages"},
    "modules/ring/": {"pages"},
    "modules/assistant/": {"pages"},
    "modules/desktop-pet/": {"pages", "installer"},
    "modules/nginx-docker/": {"pages", "installer", "assembly"},
    "contracts/": {"installer", "assembly"},
    "tools/": {"installer", "assembly"},
    "deploy/": {"installer", "assembly", "agent"},
    "release/": {"installer", "assembly", "agent"},
}

#: 这些文件决定镜像怎么构建、组装怎么生成：在哪个模块里都要把组装、安装器那几个 job 带上。
BUILD_FILES = {"Dockerfile", "requirements.txt", "package.json", "package-lock.json", "go.mod", "go.sum", "module.yaml", "pyproject.toml"}


def areas_of(path: str) -> set[str] | None:
    """这个文件牵涉哪些组；空集 = 只是文档，不用跑；None = 认不出，全跑。"""
    name = PurePosixPath(path).name
    module = next((areas for prefix, areas in MODULE_AREAS.items() if path.startswith(prefix)), None)
    in_module = path.startswith("modules/")
    if path.startswith("docs/") or name in ("LICENSE", ".gitignore") or (name.endswith(".md") and not in_module):
        return set()  # 模块目录里的 .md 不算：有的测试会读模块自己的契约文本
    if module is None:
        return None
    found = set(module)
    if name in BUILD_FILES or name.endswith(".Dockerfile") or name.startswith("docker-compose"):
        found |= {"installer", "assembly"}
    return found


def areas(paths: list[str]) -> dict[str, bool]:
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
