"""私人文件夹路径的规整与校验（契约 v2.66）：纯函数，不碰库。

只做两件事：去掉末尾分隔符（只剩根时留着）、拒绝不合格的。**不**折叠大小写、**不**解析 ``..``：
管理员要看到员工填的原样，同一个文件夹的两种写法就是两项。
"""

from __future__ import annotations

import re

from ..planner.errors import UnprocessableError

MAX_PATH_CHARS = 1024
#: C0、DEL、C1、行/段分隔符、双向控制符、孤立代理码点。
_FORBIDDEN = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029\u200e\u200f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
_DRIVE_ROOT = re.compile(r"[A-Za-z]:[\\/]")


def has_forbidden_char(text: str) -> bool:
    return _FORBIDDEN.search(text) is not None


def normalize(raw: str) -> str:
    if not 1 <= len(raw) <= MAX_PATH_CHARS:
        raise UnprocessableError(f"path 要 1–{MAX_PATH_CHARS} 个字符")
    if has_forbidden_char(raw):
        raise UnprocessableError("path 含控制字符、双向控制符或行分隔符")
    stripped = raw.rstrip("/\\")
    if raw.startswith("/"):
        return stripped or "/"
    if _DRIVE_ROOT.match(raw):
        return stripped + raw[2] if len(stripped) == 2 else stripped
    if raw.startswith("\\\\") and len(stripped) > 2:
        return stripped
    raise UnprocessableError("path 要是那台机器上的绝对路径（/…、盘符加 :\\ 或 :/、\\\\ 开头的网络路径）")
