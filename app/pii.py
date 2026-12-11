from __future__ import annotations

import re
import unicodedata

# 数字之间允许出现的分隔符（空白/不间断空格/连字符/破折号），用于识别分组写法。
_SEP = r"[\s\u00a0\-\u2010-\u2015]*"

# 只识别常见四类个人信息；命中后用固定标记替换，报告只输出类型与行号。
PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ID_CARD", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")),
    # 借记卡 19 位、信用卡 16 位都常见：16–19 位连续数字按卡号处理。
    # 18 位连续数字会先被上面的 ID_CARD 命中，两者不会互相吞掉整串。
    ("BANK_CARD", re.compile(r"(?<!\d)\d{16,19}(?!\d)")),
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


_LEGACY_ID = re.compile(r"(?<!\d)\d{15}(?!\d)")
_LEGACY_ID_DATE = re.compile(r"^\d{6}(\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\d{3}$")


def _is_legacy_id(digits: str) -> bool:
    """15 位旧身份证（1999 年前签发）：中段必须是合法月日。

    只按长度认定会把 15 位业务编号和 15 位 Amex 卡号一起吞掉，
    因此用 YYMMDD 的月/日范围做形状校验。
    """
    match = _LEGACY_ID_DATE.match(digits)
    if not match:
        return False
    month = int(match.group(2))
    day = int(match.group(3))
    return 1 <= month <= 12 and 1 <= day <= 31


def detect_pii(text: str | None) -> list[str]:
    """返回命中的 PII 类型（按规则顺序去重）。"""
    value = text or ""
    hits: list[str] = []
    for code, pattern in PII_PATTERNS:
        if pattern.search(value) and code not in hits:
            hits.append(code)
    # 15 位旧身份证单独判：正则只负责切出候选，形状校验放在函数里。
    if "ID_CARD" not in hits and any(
        _is_legacy_id(match.group(0)) for match in _LEGACY_ID.finditer(value)
    ):
        hits.append("ID_CARD")
    return hits


# 允许数字间夹分隔符的「整串」规则：与严格规则一一对应，顺序同为「先长后短」。
# 用它做整体替换，split 写法会被一次性吃掉，不会留下 013 8000 这类碎片。
def _joined(prefix: str, rest: list[str]) -> re.Pattern[str]:
    r"""把「首段 + 后续字符类」拼成允许中间夹分隔符的整串规则。

    prefix 是首段正则（如 `1[3-9]`、`\d`），rest 是后续每个位置的字符类；
    相邻两段之间允许 0 个或多个分隔符，两端各加 (?!\d)/(?<!\d) 防止截取长串。
    """
    body = prefix + "".join(_SEP + part for part in rest)
    return re.compile(r"(?<!\d)" + body + r"(?!\d)")


_SEPARATED_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ID_CARD", _joined(r"\d", [r"\d"] * 16 + [r"[\dXx]"])),
    ("BANK_CARD", _joined(r"\d", [r"\d"] * 18)),
    ("BANK_CARD", _joined(r"\d", [r"\d"] * 17)),
    ("BANK_CARD", _joined(r"\d", [r"\d"] * 16)),
    ("BANK_CARD", _joined(r"\d", [r"\d"] * 15)),
    ("MOBILE", _joined(r"1[3-9]", [r"\d"] * 9)),
]

# --- 兜底：脱敏后仍残留「像 PII 但不是四类白名单」的串 --------------------
# 白名单只认四类；未被识别的长数字串按形状判定后再决定拒收还是放行：
#   卡号形状（15~19 位且过 Luhn）→ 拒收；11 位手机形状 → 拒收；
#   其余长数字串（客户号、合同号、批次号等业务编号）→ 放行，避免 fail-closed 误伤业务数据。
_UNCLASSIFIED_DIGITS = re.compile(r"(?<!\d)\d{11,}(?!\d)")
# 纯日期/时间戳（YYYYMMDD、YYYYMMDDhhmmss）是业务字段而非 PII：命中这些形状不判残留，
# 否则合法的对账基准日、跟进时间会被 fail-closed 误拒。
_DATE_LIKE = re.compile(r"^(?:19|20)\d{6}(?:\d{6})?$")
_UNCLASSIFIED_EMAIL = re.compile(
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
)
# 固话/座机（区号 0 开头 + 7~8 位）：不在四类白名单里，但同样是联系方式，按残留拒收。
_UNCLASSIFIED_LANDLINE = re.compile(r"(?<!\d)0\d{2,3}[-\s]?\d{7,8}(?!\d)")


def _luhn_ok(digits: str) -> bool:
    """Luhn 校验：真卡号必过，任意业务编号大概率不过。"""
    total, parity = 0, len(digits) % 2
    for index, char in enumerate(digits):
        value = int(char)
        if index % 2 == parity:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _pii_shaped(digits: str) -> bool:
    """长数字串是否具备 PII 形状：卡号（Luhn）或手机号段。

    业务编号（客户号、合同号、批次号）形状与真卡号/手机号不同，放行以免误拒。
    """
    length = len(digits)
    if length == 11 and digits[0] == "1" and digits[1] in "3456789":
        return True
    # 15 位：旧身份证（中段是月日）或 15 位 Amex 卡号（过 Luhn），两者都按 PII 拒收；
    # 15 位业务编号两种形状都不满足，放行。
    if length == 15 and (_is_legacy_id(digits) or _luhn_ok(digits)):
        return True
    if 16 <= length <= 19 and _luhn_ok(digits):
        return True
    return False


def residual_pii(text: str | None) -> list[str]:
    """脱敏后再扫一遍：返回仍残留的疑似 PII 类别（空列表表示干净）。"""
    value = unicodedata.normalize("NFKC", text or "")
    # 同时扫「去掉数字间分隔符」的形态：6222 0200 0000 0000 这类分组卡号
    # 单看任一段都只有 4 位，只有拼起来才够长，漏掉这一形态等于放过真卡号。
    compact = _SEP_BETWEEN_DIGITS.sub("", value)
    found: list[str] = []
    for form in (value, compact):
        landline = bool(_UNCLASSIFIED_LANDLINE.search(form))
        # 紧凑形态里 01012345678 既是「11 位数字」又是座机：按座机归因，
        # 否则同一串会被记成两类，报告里出现无法解释的重复命中。
        digits = False if (form is compact and landline) else any(
            not _DATE_LIKE.match(m.group(0)) and _pii_shaped(m.group(0))
            for m in _UNCLASSIFIED_DIGITS.finditer(form)
        )
        if digits and "UNCLASSIFIED_DIGITS" not in found:
            found.append("UNCLASSIFIED_DIGITS")
        if _UNCLASSIFIED_EMAIL.search(form) and "UNCLASSIFIED_EMAIL" not in found:
            found.append("UNCLASSIFIED_EMAIL")
        if landline and "UNCLASSIFIED_LANDLINE" not in found:
            found.append("UNCLASSIFIED_LANDLINE")
    return found


# 单段文本上限：超过即拒收，不进入解析与写库（防止超大 csv_text 撑爆内存）
MAX_TEXT_LEN = 200_000


# 15 位旧身份证的候选串（含分组写法）；是否真命中由 _is_legacy_id 逐条判定。
_LEGACY_ID_ANY = re.compile(r"(?<!\d)\d{6}" + _SEP + r"\d{6}" + _SEP + r"\d{3}(?!\d)")


def _replace_legacy_ids(value: str, hits: list[str]) -> tuple[str, bool]:
    """替换 15 位旧身份证（含 110101 900101 001 这类分组写法）。"""

    def _sub(match: re.Match[str]) -> str:
        compact = _SEP_BETWEEN_DIGITS.sub("", match.group(0))
        if not _is_legacy_id(compact):
            return match.group(0)
        if "ID_CARD" not in hits:
            hits.append("ID_CARD")
        return PII_MASKS["ID_CARD"]

    replaced = _LEGACY_ID_ANY.subn(_sub, value)
    return replaced[0], replaced[1] > 0


def scrub_text(text: str | None) -> tuple[str, list[str]]:
    """替换 PII 为固定标记，返回 (脱敏文本, 命中类型)。

    先跑「允许分隔符」的整串规则（长号在前），再跑严格规则：这样
    `138 0013 8000` 会被整体替换成一个标记，而不是先被吃掉一段留下 `013 8000`。
    """
    value = text or ""
    hits: list[str] = []
    # 嵌套/重叠：长数字串里可能套着短号段（如 19 位串含 18 位身份证）。
    # 单轮替换后拼出的新串仍可能构成另一条规则，故反复扫到不再变化（最多 4 轮），
    # 保证不留下「被吃了一段」的残片；掩码本身不含数字与 @，不会无限循环。
    for _ in range(4):
        changed = False
        for code, pattern in _SEPARATED_PATTERNS:
            value, replaced = pattern.subn(PII_MASKS[code], value)
            if replaced:
                changed = True
                if code not in hits:
                    hits.append(code)
        for code, pattern in PII_PATTERNS:
            value, replaced = pattern.subn(PII_MASKS[code], value)
            if replaced:
                changed = True
                if code not in hits:
                    hits.append(code)
        value, legacy_replaced = _replace_legacy_ids(value, hits)
        if legacy_replaced:
            changed = True
        if not changed:
            break
    return value, hits