import re
from datetime import date, datetime
from decimal import Decimal

from .numbers import parse_amount

TOL = Decimal("0.02")
TAX_MAX = Decimal("0.40")
ISO = {"USD", "EUR", "GBP", "BDT", "INR", "JPY", "CNY", "AUD", "CAD", "CHF", "SGD", "AED", "SAR",
       "MYR", "PKR", "NZD", "SEK", "NOK", "DKK", "HKD", "ZAR", "BRL", "MXN", "KRW", "THB", "TRY", "RUB"}


def norm_key(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def D(x):
    return parse_amount(x) if x not in (None, "") else None


def validate(data):
    """data = grounded extraction dict. Returns [{code, severity, field, message}]."""
    issues = []

    def add(code, sev, field, msg):
        issues.append({"code": code, "severity": sev, "field": field, "message": msg})

    v = lambda k: (data.get(k) or {}).get("value")
    for f in ("invoice_number", "invoice_date", "supplier_name", "total"):
        if v(f) is None:
            add("MISSING_FIELD", "error", f, f"{f} is missing")
    for f in ("customer_name", "currency", "subtotal", "tax"):
        if v(f) is None:
            add("MISSING_FIELD", "warning", f, f"{f} is missing")
    for f, fd in data.items():
        if isinstance(fd, dict) and fd.get("flag"):
            add("UNGROUNDED_VALUE", "warning", f, f"{f}: {fd['flag']} (model said {fd.get('llm_value')!r})")
        elif isinstance(fd, dict) and fd.get("value") is not None and fd.get("confidence", 1) < 0.7:
            add("LOW_CONFIDENCE", "warning", f, f"{f} confidence {fd['confidence']}")

    sub, tax, total = D(v("subtotal")), D(v("tax")), D(v("total"))
    for f, x in (("subtotal", sub), ("tax", tax), ("total", total)):
        if x is not None and x < 0:
            add("NEGATIVE_AMOUNT", "warning", f, f"{f} is negative ({x}), check if this is a credit note")
    if total is not None and total == 0:
        add("ZERO_TOTAL", "warning", "total", "total is zero")

    if sub is not None and total is not None:
        t = tax if tax is not None else Decimal(0)
        if abs(sub + t - total) > TOL:
            add("TOTAL_MISMATCH", "error", "total",
                f"subtotal {sub} + tax {t} = {sub + t}, but total is {total}")
    if sub is not None and tax is not None and sub > 0 and tax / sub > TAX_MAX:
        add("TAX_IMPLAUSIBLE", "warning", "tax", f"tax is {tax / sub:.0%} of subtotal")

    amounts = []
    for i, it in enumerate(data.get("line_items") or [], 1):
        qty, unit, amt = D(it.get("qty")), D(it.get("unit_price")), D(it.get("amount"))
        if qty is not None and unit is not None and amt is not None and abs(qty * unit - amt) > TOL:
            add("LINE_MATH", "error", f"line_items[{i}]", f"{qty} x {unit} = {qty * unit}, but amount is {amt}")
        if amt is not None:
            amounts.append(amt)
    if amounts:
        s = sum(amounts)
        ref, name = (sub, "subtotal") if sub is not None else (total - (tax or 0), "total minus tax") \
            if total is not None else (None, "")
        if ref is not None and abs(s - ref) > TOL:
            add("LINE_SUM_MISMATCH", "error", "line_items", f"line items sum to {s}, but {name} is {ref}")

    d = v("invoice_date")
    if d:
        try:
            if datetime.strptime(d, "%Y-%m-%d").date() > date.today():
                add("FUTURE_DATE", "error", "invoice_date", f"date {d} is in the future")
        except ValueError:
            add("INVALID_DATE", "error", "invoice_date", f"{d} is not a valid date")
    c = v("currency")
    if c and c not in ISO:
        add("UNKNOWN_CURRENCY", "warning", "currency", f"{c} is not in the supported currency list")
    return issues
