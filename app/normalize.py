from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime

METHOD_LABELS: dict[str, str] = {
    "visit": "拜访",
    "call": "电话",
    "wechat": "微信",
    "email": "邮件",
    "event": "活动",
}

METHOD_ALIASES: dict[str, str] = {label: code for code, label in METHOD_LABELS.items()}

_SPACE_RE = re.compile(r"\s+")
_METHOD_SPLIT_RE = re.compile(r"[+＋、/,，]")


def normalize_name(value: str | None) -> str:
    """企业名/人名归一化：NFKC、去空白、忽略大小写。"""
    text = unicodedata.normalize("NFKC", value or "").strip()
    text = _SPACE_RE.sub("", text)
    return text.casefold()


def split_method_parts(raw: str | None) -> list[str]:
    return [part.strip() for part in _METHOD_SPLIT_RE.split(raw or "") if part.strip()]


def normalize_methods(raw: str | None) -> tuple[list[str], list[str]]:
    """返回 (规范化方法列表, 未识别方法列表)；一个源行可以拆成多个方法。"""
    methods: list[str] = []
    unknown: list[str] = []
    for part in split_method_parts(raw):
        code = METHOD_ALIASES.get(part)
        if code is None:
            if part not in unknown:
                unknown.append(part)
        elif code not in methods:
            methods.append(code)
    return methods, unknown


def parse_follow_up_date(raw: str | None) -> date | None:
    try:
        return datetime.strptime((raw or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def month_key(value: date) -> str:
    return value.strftime("%Y-%m")
