import re
from decimal import Decimal, InvalidOperation

_NUM = re.compile(r"\d[\d.,]*\d|\d")


def parse_amount(s):
    """'1,180.00' '1.180,00' '120,50' '(45.00)' -> Decimal, or None. Never uses float."""
    if s is None:
        return None
    s = re.sub(r"[^\d.,\-()]", "", str(s))
    neg = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.strip("-()")
    if not any(c.isdigit() for c in s):
        return None
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        thou = "." if dec == "," else ","
        s = s.replace(thou, "").replace(dec, ".")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        if len(tail) == 3 and head not in ("", "0"):
            s = s.replace(",", "")           # 1,180 -> thousands
        else:
            s = head.replace(",", "") + "." + tail   # 120,50 -> decimal comma
    elif s.count(".") > 1:
        s = s.replace(".", "")               # 1.234.567
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None
    return -d if neg else d


def numbers_in(text):
    return {d for m in _NUM.findall(text) if (d := parse_amount(m)) is not None}
