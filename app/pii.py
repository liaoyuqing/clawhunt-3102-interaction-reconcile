from __future__ import annotations

import re
import unicodedata

# 只识别常见四类个人信息；命中后用固定标记替换，报告只输出类型与行号。
PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ID_CARD", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")),
    ("BANK_CARD", re.compile(r"(?<!\d)\d{19}(?!\d)")),
    ("MOBILE", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
    # 邮箱同样加首尾边界：左侧不许接在标识符字符上、右侧不许再接域名片段，
    # 否则 /path/user@host.com.txt 这类字串会被当成邮箱而误脱敏（破坏合法文本）。
    (
        "EMAIL",
        re.compile(
            r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![A-Za-z0-9.-])"
        ),
    ),
]

PII_MASKS: dict[str, str] = {
    "ID_CARD": "[身份证号]",
    "BANK_CARD": "[银行卡号]",
    "MOBILE": "[手机号]",
    "EMAIL": "[邮箱]",
}


# --- 防漏检：分离符/全角变体的二次扫描 -------------------------------------
# 严格模式只认连续字符；下面把「数字之间夹空白或连字符」的写法也当成同一串数字。
# 只对「数字在前、后面**恰好是空白或连字符**、再跟着数字」的位置触发；
# 全角逗号等标点经 NFKC 后会变成半角标点，绝不能当成数字分隔符去掉——
# 否则「手机 139…，邮箱 …」被缝成一条假号码，正常行会被误判为变体。
_SEP = r"[\s\u00a0\-\u2010-\u2015]*"
_SEP_BETWEEN_DIGITS = re.compile(r"(?<=\d)" + _SEP + r"(?=\d)")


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


# 允许数字间夹分隔符的「整串」规则：与严格规则一一对应，顺序同为「先长后短」。
# 用它做整体替换，split 写法会被一次性吃掉，不会留下 013 8000 这类碎片。
def _joined(prefix: str, rest: list[str]) -> re.Pattern[str]:
    """把「首段 + 后续字符类」拼成允许中间夹分隔符的整串规则。

    prefix 是首段正则（如 `1[3-9]`、`\d`），rest 是后续每个位置的字符类；
    相邻两段之间允许 0 个或多个分隔符，两端各加 (?!\d)/(?<!\d) 防止截取长串。
    """
    body = prefix + "".join(_SEP + part for part in rest)
    return re.compile(r"(?<!\d)" + body + r"(?!\d)")


_SEPARATED_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ID_CARD", _joined(r"\d", [r"\d"] * 16 + [r"[\dXx]"])),
    ("BANK_CARD", _joined(r"\d", [r"\d"] * 18)),
    ("MOBILE", _joined(r"1[3-9]", [r"\d"] * 9)),
]

# --- 兜底：脱敏后仍残留「像 PII 但不是四类白名单」的串 --------------------
# 白名单只认四类；任何未被识别的长数字串或邮箱串一律当变体拒收（fail-closed），
# 避免「正则没覆盖到的号段/卡 BIN」把原文漏进库。
_UNCLASSIFIED_DIGITS = re.compile(r"(?<!\d)\d{11,}(?!\d)")
# 纯日期/时间戳（YYYYMMDD、YYYYMMDDhhmmss）是业务字段而非 PII：命中这些形状不判残留，
# 否则合法的对账基准日、跟进时间会被 fail-closed 误拒。
_DATE_LIKE = re.compile(r"^(?:19|20)\d{6}(?:\d{6})?$")
_UNCLASSIFIED_EMAIL = re.compile(
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
)
# 固话/座机（区号 0 开头 + 7~8 位）：不在四类白名单里，但同样是联系方式，按残留拒收。
_UNCLASSIFIED_LANDLINE = re.compile(r"(?<!\d)0\d{2,3}[-\s]?\d{7,8}(?!\d)")


def residual_pii(text: str | None) -> list[str]:
    """脱敏后再扫一遍：返回仍残留的疑似 PII 类别（空列表表示干净）。"""
    value = unicodedata.normalize("NFKC", text or "")
    found: list[str] = []
    if any(not _DATE_LIKE.match(m.group(0)) for m in _UNCLASSIFIED_DIGITS.finditer(value)):
        found.append("UNCLASSIFIED_DIGITS")
    if _UNCLASSIFIED_EMAIL.search(value):
        found.append("UNCLASSIFIED_EMAIL")
    if _UNCLASSIFIED_LANDLINE.search(value):
        found.append("UNCLASSIFIED_LANDLINE")
    return found


# 单段文本上限：超过即拒收，不进入解析与写库（防止超大 csv_text 撑爆内存）
MAX_TEXT_LEN = 200_000


def scrub_text(text: str | None) -> tuple[str, list[str]]:
    """替换 PII 为固定标记，返回 (脱敏文本, 命中类型)。

    先跑「允许分隔符」的整串规则（长号在前），再跑严格规则：这样
    `138 0013 8000` 会被整体替换成一个标记，而不是先被吃掉一段留下 `013 8000`。
    """
    value = text or ""
    hits: list[str] = []
    for code, pattern in _SEPARATED_PATTERNS:
        value, replaced = pattern.subn(PII_MASKS[code], value)
        if replaced and code not in hits:
            hits.append(code)
    for code, pattern in PII_PATTERNS:
        value, replaced = pattern.subn(PII_MASKS[code], value)
        if replaced and code not in hits:
            hits.append(code)
    return value, hits
