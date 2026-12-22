#!/usr/bin/env python3
"""把一个目录下的 test_*.py 分成 N 块，打印第 K 块的文件（带上给的目录；CI 用：一套测试分几台机器并行跑）。

    python tools/shard_test_files.py <目录> <第几块，从 1 起> <共几块>

按每个文件里 ``def test_`` 的个数从多到少排，依次放进当前最轻的那一块。只看文件内容，
同一份代码在哪台机器上分出来的都一样；每个文件恰好落进一块。分到空块退出码 1：
pytest 不带文件名会把整个目录都跑一遍，那是悄悄地白分。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

TEST_DEF = re.compile(r"^(?:async\s+)?def test_", re.M)


def shards(directory: Path, count: int) -> list[list[str]]:
    weights = {f.name: max(1, len(TEST_DEF.findall(f.read_text(encoding="utf-8")))) for f in directory.glob("test_*.py")}
    out: list[list[str]] = [[] for _ in range(count)]
    load = [0] * count
    for name in sorted(weights, key=lambda n: (-weights[n], n)):
        lightest = load.index(min(load))
        out[lightest].append(name)
        load[lightest] += weights[name]
    return [sorted(names) for names in out]


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    directory, index, count = Path(argv[0]), int(argv[1]), int(argv[2])
    if not 1 <= index <= count:
        print(f"第几块要在 1..{count} 之间：{index}", file=sys.stderr)
        return 2
    names = shards(directory, count)[index - 1]
    if not names:
        print(f"第 {index}/{count} 块是空的：{directory} 下的测试文件比块数少", file=sys.stderr)
        return 1
    print(" ".join(str(directory / name) for name in names))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
