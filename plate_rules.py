"""
plate_rules.py — Iranian plate grammar & plate-type rules.

Used as a *safety net* around the neural readers: anything that does not match
the Iranian plate grammar (2 digits + 1 letter + 3 digits + 2-digit province
code, personal letters only) never becomes "allowed" on its own.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Two-digit province codes (کد ایران). A code can be shared by neighbouring
# provinces; the letter disambiguates the city. New codes are allocated over
# time, so an unknown code is a *warning*, not a hard rejection.
PROVINCE_CODES: dict[str, str] = {
    "11": "تهران", "22": "تهران", "33": "تهران", "44": "تهران", "55": "تهران",
    "66": "تهران", "77": "تهران", "88": "تهران", "99": "تهران", "10": "تهران",
    "20": "تهران", "40": "تهران", "30": "تهران/البرز", "21": "تهران/البرز",
    "38": "تهران/البرز",
    "68": "البرز", "78": "البرز",
    "12": "خراسان رضوی", "42": "خراسان رضوی", "36": "خراسان رضوی", "74": "خراسان رضوی",
    "32": "خراسان (رضوی/شمالی/جنوبی)",
    "26": "خراسان شمالی", "52": "خراسان جنوبی",
    "13": "اصفهان", "23": "اصفهان", "43": "اصفهان", "53": "اصفهان", "67": "اصفهان",
    "63": "فارس", "73": "فارس", "83": "فارس", "93": "فارس",
    "14": "خوزستان", "24": "خوزستان", "34": "خوزستان",
    "15": "آذربایجان شرقی", "25": "آذربایجان شرقی", "35": "آذربایجان شرقی",
    "17": "آذربایجان غربی", "27": "آذربایجان غربی", "37": "آذربایجان غربی",
    "45": "کرمان", "65": "کرمان", "75": "کرمان",
    "46": "گیلان", "56": "گیلان", "76": "گیلان",
    "18": "همدان", "28": "همدان",
    "62": "مازندران", "72": "مازندران", "82": "مازندران", "92": "مازندران",
    "54": "یزد", "64": "یزد",
    "84": "هرمزگان", "94": "هرمزگان",
    "85": "سیستان و بلوچستان", "95": "سیستان و بلوچستان",
    "51": "کردستان", "61": "کردستان",
    "48": "بوشهر", "58": "بوشهر",
    "59": "گلستان", "69": "گلستان",
    "71": "چهارمحال و بختیاری", "81": "چهارمحال و بختیاری",
    "79": "قزوین", "89": "قزوین",
    "87": "زنجان", "97": "زنجان",
    "91": "اردبیل",
    "31": "لرستان", "41": "لرستان",
    "98": "ایلام",
    "49": "کهگیلویه و بویراحمد",
    "86": "سمنان", "96": "سمنان",
    "47": "مرکزی", "57": "مرکزی",
    "16": "قم",
}

# 13 letters used on ordinary private (white) plates
PERSONAL_LETTERS = {"ب", "ج", "د", "س", "ص", "ط", "ق", "ل", "م", "ن", "و", "ه", "ی"}

# special letters -> (plate type, colour, usually allowed in a residential garage?)
SPECIAL_LETTERS: dict[str, tuple[str, str, bool]] = {
    "الف": ("دولتی", "قرمز", False),
    "ا": ("دولتی", "قرمز", False),
    "ت": ("تاکسی", "زرد", False),
    "ع": ("عمومی / حمل بار و مسافر", "زرد", False),
    "پ": ("پلیس (فراجا)", "یشمی", False),
    "ث": ("سپاه", "یشمی", False),
    "ک": ("کشاورزی", "زرد", False),
    "ژ": ("معلولین و جانبازان", "سفید", True),
    "گ": ("گذر موقت", "سفید", False),
    "ز": ("نیروهای مسلح", "یشمی", False),
    "ش": ("سازمانی", None, False),
}

ALPHABET = set("ابپتثجچحخدذرزژسشصضطظعغفقکگلمنوهی")


@dataclass
class PlateCheck:
    ok: bool
    canonical: str = ""
    plate_type: str = "شخصی"
    province: str | None = None
    code_known: bool = True
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    parts: dict[str, str] = field(default_factory=dict)


# «الف» روی پلاک‌های دولتی ممکن است به شکل «ا» یا «الف» خوانده شود
_ALEF_FORMS = {"ا", "الف", "الفـ"}


def check(key: str, allowed_types: tuple[str, ...] = ("شخصی", "معلولین و جانبازان")) -> PlateCheck:
    """Validate a canonical key such as '28-ی-689-23' against the grammar."""
    m = re.fullmatch(r"(\d{2})-([^\d\-]{1,4})-(\d{3})-(\d{2})", (key or "").strip())
    if not m:
        return PlateCheck(ok=False, canonical=key, errors=["قالب پلاک نامعتبر است"])
    a, letter, c, code = m.groups()
    res = PlateCheck(ok=True, canonical=key, parts={"a": a, "letter": letter, "c": c, "code": code})

    if letter in _ALEF_FORMS:
        res.plate_type = "دولتی"
    elif letter in PERSONAL_LETTERS:
        res.plate_type = "شخصی"
    elif letter in SPECIAL_LETTERS:
        res.plate_type = SPECIAL_LETTERS[letter][0]
    else:
        res.ok = False
        res.errors.append(f"حرف «{letter}» در پلاک‌های ایران مجاز نیست")
        return res

    res.province = PROVINCE_CODES.get(code)
    if res.province is None:
        res.code_known = False
        res.warnings.append(f"کد استان «{code}» در فهرست شناخته‌شده نیست")
    if res.plate_type not in allowed_types:
        res.ok = False
        res.errors.append(f"نوع پلاک «{res.plate_type}» در این سامانه پذیرفته نمی‌شود")
    return res
