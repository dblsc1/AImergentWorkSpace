"""tools/shard_test_files.py：每个测试文件恰好落进一块，分法只看文件内容。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import shard_test_files

HERE = Path(__file__).resolve().parent
HIVE_PAGE_TESTS = HERE.parent / "modules/hive/code/frontend/tests"
SCRIPT = HERE / "shard_test_files.py"


def _files(tmp_path: Path, sizes: dict[str, int]) -> Path:
    for name, tests in sizes.items():
        (tmp_path / name).write_text("".join(f"def test_{i}():\n    pass\n\n" for i in range(tests)), encoding="utf-8")
    (tmp_path / "helper.py").write_text("def test_not_a_test_file():\n    pass\n", encoding="utf-8")
    return tmp_path


def test_every_file_lands_in_exactly_one_shard_and_the_big_one_is_alone(tmp_path):
    d = _files(tmp_path, {"test_a.py": 74, "test_b.py": 30, "test_c.py": 22, "test_d.py": 21, "test_e.py": 1, "test_f.py": 0})
    parts = shard_test_files.shards(d, 3)
    flat = [n for part in parts for n in part]
    assert sorted(flat) == ["test_a.py", "test_b.py", "test_c.py", "test_d.py", "test_e.py", "test_f.py"]   # 不丢、不重、不带 helper.py
    assert ["test_a.py"] in parts                                                                          # 最重的文件自己一块
    assert parts == shard_test_files.shards(d, 3)                                                          # 再分一次一样


def test_the_real_hive_page_tests_split_four_ways_without_an_empty_or_lopsided_shard():
    parts = shard_test_files.shards(HIVE_PAGE_TESTS, 4)
    assert sorted(n for part in parts for n in part) == sorted(f.name for f in HIVE_PAGE_TESTS.glob("test_*.py"))
    counts = [sum(len(shard_test_files.TEST_DEF.findall((HIVE_PAGE_TESTS / n).read_text(encoding="utf-8"))) for n in part) for part in parts]
    assert min(counts) > 0 and max(counts) <= 1.5 * sum(counts) / 4, counts   # ci.yml 里就是分 4 块；哪块重过头了就该多分一块


def test_command_line_prints_one_shard_and_refuses_an_empty_one(tmp_path):
    d = _files(tmp_path, {"test_a.py": 2, "test_b.py": 1})
    run = lambda *a: subprocess.run([sys.executable, str(SCRIPT), str(d), *a], capture_output=True, text=True)  # noqa: E731
    assert (run("1", "2").stdout.split(), run("2", "2").stdout.split()) == ([str(d / "test_a.py")], [str(d / "test_b.py")])   # 带上给的目录
    assert run("3", "3").returncode == 1 and run("3", "3").stdout == ""   # 空块：不许悄悄变成「全跑」
    assert run("0", "2").returncode == 2 and run("3", "2").returncode == 2
