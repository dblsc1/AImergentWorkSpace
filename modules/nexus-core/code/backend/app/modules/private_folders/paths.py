"""私人文件夹路径的规整与校验（契约 v2.66）：纯函数，不碰库。

只做两件事：去掉末尾分隔符（只剩根时留着）、拒绝不合格的。**不**折叠大小写、**不**解析 ``..``：
管理员要看到员工填的原样，同一个文件夹的两种写法就是两项。
"""

from __future__ import annotations

import re
import unicodedata

from ..planner.errors import UnprocessableError

MAX_PATH_CHARS = 1024
#: 管理员是照着显示出来的字批准的，所以看不见的、看着像空白的一律不收：
#: 控制（Cc，含 C0 / DEL / C1）、格式（Cf：零宽、软连字符、双向控制符、标签字符……）、代理（Cs）、私用（Co）、
#: 未分配与非字符（Cn）、行 / 段分隔符（Zl / Zp）、普通空格之外的空格（Zs）。
_UNSEEN_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
#: 类别不在上面、但显示成空白的：组合用字形连接符、变体选择符、谚文填充符、盲文空格。
_BLANK_LOOKING = re.compile("[\u034f\u115f\u1160\u2800\u3164\uffa0\ufe00-\ufe0f\U000e0100-\U000e01ef]")
_DRIVE_ROOT = re.compile(r"[A-Za-z]:[\\/]")
_SEPARATORS = re.compile(r"[\\/]")


def has_forbidden_char(text: str) -> bool:
    if _BLANK_LOOKING.search(text):
        return True
    return any(c != " " and (cat in _UNSEEN_CATEGORIES or cat == "Zs") for c in text for cat in (unicodedata.category(c),))


def normalize(raw: str) -> str:
    if not 1 <= len(raw) <= MAX_PATH_CHARS:
        raise UnprocessableError(f"path 要 1–{MAX_PATH_CHARS} 个字符")
    if has_forbidden_char(raw):
        raise UnprocessableError("path 含看不见的字符（控制、格式、双向控制符、普通空格之外的空白）")
    if any(part != part.strip(" ") for part in _SEPARATORS.split(raw)):
        raise UnprocessableError("path 里有一段开头或结尾是空格")
    stripped = raw.rstrip("/\\")
    if raw.startswith("/"):
        return stripped or "/"
    if _DRIVE_ROOT.match(raw):
        return stripped + raw[2] if len(stripped) == 2 else stripped
    if raw.startswith("\\\\") and len(stripped) > 2:
        return stripped
    raise UnprocessableError("path 要是那台机器上的绝对路径（/…、盘符加 :\\ 或 :/、\\\\ 开头的网络路径）")
