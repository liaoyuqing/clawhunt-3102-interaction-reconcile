from __future__ import annotations

import re

# 只识别常见四类个人信息；命中后用固定标记替换，报告只输出类型与行号。
PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ID_CARD", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")),
    ("BANK_CARD", re.compile(r"(?<!\d)\d{19}(?!\d)")),
    ("MOBILE", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
]

PII_MASKS: dict[str, str] = {
    "ID_CARD": "[身份证号]",
    "BANK_CARD": "[银行卡号]",
    "MOBILE": "[手机号]",
    "EMAIL": "[邮箱]",
}


def detect_pii(text: str | None) -> list[str]:
    """返回命中的 PII 类型（按规则顺序去重）。"""
    value = text or ""
    hits: list[str] = []
    for code, pattern in PII_PATTERNS:
        if pattern.search(value) and code not in hits:
            hits.append(code)
    return hits


def scrub_text(text: str | None) -> tuple[str, list[str]]:
    """替换 PII 为固定标记，返回 (脱敏文本, 命中类型)。"""
    value = text or ""
    hits: list[str] = []
    for code, pattern in PII_PATTERNS:
        value, replaced = pattern.subn(PII_MASKS[code], value)
        if replaced and code not in hits:
            hits.append(code)
    return value, hits
