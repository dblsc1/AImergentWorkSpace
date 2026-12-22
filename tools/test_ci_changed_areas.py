"""tools/ci_changed_areas.py：改动的文件 → 该跑哪些组。拿不准一律全跑。"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import ci_changed_areas as changed

HERE = Path(__file__).resolve().parent
CI = (HERE.parent / ".github/workflows/ci.yml").read_text(encoding="utf-8")


def _on(*paths: str) -> set[str]:
    return {area for area, wanted in changed.areas(list(paths)).items() if wanted}


def test_documents_alone_run_nothing():
    assert _on("README.zh-CN.md", "README.md", "docs/notes/a.png", "LICENSE") == set()


def test_markdown_that_tests_read_is_not_a_document():
    assert _on("contracts/agent.lane.v1/contract.md") == {"installer"}           # tools/install.py 与 tools 的测试读契约文本
    assert _on("contracts/design-tokens-v1.md") == {"pages", "installer", "assembly"}   # 「ring 令牌兜底」读它
    assert _on("release/NOTES.md") == {"installer", "assembly", "agent"}
    assert _on("modules/nexus-core/module_docs/contract.md") == {"nexus"}


def test_one_module_runs_only_its_own_group():
    assert _on("modules/nexus-core/code/backend/app/modules/timer/agents.py") == {"nexus"}
    assert _on("modules/agent/code/backend/app.py") == {"agent"}
    assert _on("modules/ai-detector/main.go") == {"ai_detector", "mcp"}          # mcp 的测试读 ai-detector/health.go
    assert _on("modules/mcp/code/server/app.py", "README.md") == {"mcp"}


def test_build_files_and_assembly_paths_bring_the_container_jobs_along():
    assert _on("modules/nexus-core/code/backend/requirements.txt") == {"nexus", "installer", "assembly"}
    assert _on("modules/nexus-core/code/backend/Dockerfile") == {"nexus", "installer", "assembly"}
    assert _on("release/web.Dockerfile") == {"installer", "assembly", "agent"}
    assert _on("deploy/nginx/templates/default.conf.template") == {"installer", "assembly", "agent"}
    assert _on("contracts/auth.gate.v1/stub/auth_stub.py") == {"installer", "assembly"}
    for frontend in ("contracts/auth.gate.v1/stub/admin/index.html", "contracts/auth.gate.v1/tests/test_admin_page.py",
                     "contracts/auth.gate.v1/stub/web/login.js", "contracts/auth.gate.v1/tests/test_login_page.py",
                     "modules/nginx-docker/static/navbar.js", "modules/hive/code/frontend/mini.html", "modules/ring/x.js",
                     "modules/assistant/code/frontend/auto.html", "modules/desktop-pet/manifest.json", "contracts/design/tokens.css"):
        assert _on(frontend) == {"pages", "installer", "assembly"}, frontend


def test_anything_unknown_runs_everything():
    everything = set(changed.AREAS)
    assert _on() == everything                                       # 空清单
    assert _on(".github/workflows/ci.yml") == everything
    assert _on("modules/some-new-module/a.py") == everything
    assert _on("Makefile") == everything
    assert _on("README.md", "<<push：全跑>>") == everything
    assert _on("install.sh") == everything and _on("notes/a.md") == everything
    assert _on(*["README.md"] * changed.FILE_LIST_CAP) == everything   # 接口给到上限：清单可能不全


def test_command_line_prints_one_line_per_group():
    out = subprocess.run([sys.executable, str(HERE / "ci_changed_areas.py")], input="modules/mcp/a.py\n", capture_output=True, text=True)
    assert out.returncode == 0
    assert out.stdout.splitlines() == [f"{a}={'true' if a == 'mcp' else 'false'}" for a in changed.AREAS]


def test_every_ci_job_is_gated_by_a_group_this_script_prints():
    """ci.yml 里每个 job（除了算范围的那个和密钥扫描）都要有 if，且只引用脚本会输出的组；「改了哪些」的 outputs 一个不少。"""
    parts = re.split(r"^  ([a-z0-9-]+):\n", CI.split("\njobs:\n", 1)[1], flags=re.M)
    jobs = dict(zip(parts[1::2], parts[2::2]))
    assert len(jobs) >= 17
    for name, body in jobs.items():
        if name in ("changed-areas", "gitleaks"):
            continue
        assert "    needs: changed-areas\n" in body, name
        used = re.findall(r"needs\.changed-areas\.outputs\.([a-z_]+) == 'true'", re.search(r"^    if: (.*)$", body, re.M).group(1))
        assert used and set(used) <= set(changed.AREAS), name
    declared = re.findall(r"^      ([a-z_]+): \$\{\{ steps\.areas\.outputs\.\1 \}\}$", CI, re.M)
    assert sorted(declared) == sorted(changed.AREAS)
