from __future__ import annotations

import re
import unicodedata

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


# --- 防漏检：分离符/全角变体的二次扫描 -------------------------------------
# 严格模式只认连续字符；这里把空白与连字符从数字串中间去掉后再扫一遍，
# 用于发现「138 0013 8000」「１３９…」这类绕过严格模式的写法。
# 只对「数字在前、后面**恰好是空白或连字符**、再跟着数字」的位置触发；
# 全角逗号等标点经 NFKC 后会变成半角标点，绝不能当成数字分隔符去掉——
# 否则「手机 139…，邮箱 …」被缝成一条假号码，正常行会被误判为变体。
_SEP_BETWEEN_DIGITS = re.compile(r"(?<=\d)(?:[\s\u00a0]+|[-\u2010-\u2015])(?=\d)")


def normalize_for_scan(text: str | None) -> str:
    """只用于扫描的归一化：NFKC + 去掉数字之间的分隔符，不用于入库文本。"""
    value = unicodedata.normalize("NFKC", text or "")
    return _SEP_BETWEEN_DIGITS.sub("", value)


def suspect_pii(text: str | None) -> list[str]:
    """返回「严格模式识别不出、但归一化后能识别出」的 PII 类型。

    只有严格模式漏掉时才算变体；正常连续写法（如 13900000001）严格模式自己就命中，
    这里返回空列表，不会把普通 PII 行整行拒收。
    """
    strict = set(detect_pii(text))
    normalized = set(detect_pii(normalize_for_scan(text)))
    return sorted(normalized - strict)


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
