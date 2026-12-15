import re
from difflib import SequenceMatcher
from decimal import Decimal

from .numbers import parse_amount
from .validator import norm_key

TOL = Decimal("0.02")
HEAD = ("invoice no", "invoice number", "invoice #", "inv no", "inv", "invoice")
AMT = ("total", "amount", "grand total", "invoice amount", "gross")
SUP = ("supplier", "vendor", "seller", "company")
DAT = ("date", "invoice date")


def _col(headers, names):
    low = {h: h.lower() for h in headers}
    for n in names:                                   # exact match first, then substring
        for h, l in low.items():
            if l == n:
                return h
    for n in names:
        for h, l in low.items():
            if n in l:
                return h
    return None


def ledger_rows(sheet_pages):
    """sheet_pages: iterable of DocumentPage.data dicts -> normalized ledger rows."""
    out = []
    for p in sheet_pages:
        h = p.get("headers", [])
        ci, ca, cs, cd = _col(h, HEAD), _col(h, AMT), _col(h, SUP), _col(h, DAT)
        if not (ci and ca):
            continue
        for r in p.get("rows", []):
            out.append({"number": r.get(ci), "key": norm_key(r.get(ci)), "amount": parse_amount(r.get(ca)),
                        "supplier": r.get(cs) if cs else None, "date": r.get(cd) if cd else None,
                        "sheet": p.get("sheet")})
    return out


def _sim(a, b):
    return SequenceMatcher(None, norm_key(a), norm_key(b)).ratio() if a and b else 0


def _flat(res):
    g = lambda k: (res.data.get(k) or {}).get("value")
    return {"number": g("invoice_number"), "key": norm_key(g("invoice_number")),
            "supplier": g("supplier_name"), "total": parse_amount(g("total")), "date": g("invoice_date")}


def compare_to_ledger(res, rows):
    """Compare one invoice result against ledger rows. Returns (status, differences)."""
    inv = _flat(res)
    if not inv["key"]:
        return "UNMATCHED", [{"field": "invoice_number", "issue": "invoice has no number to match on"}]
    m = [r for r in rows if r["key"] == inv["key"]]
    if not m and inv["total"] is not None:   # fuzzy fallback: similar number AND same amount
        m = [r for r in rows if r["amount"] is not None and abs(r["amount"] - inv["total"]) <= TOL
             and _sim(r["number"], inv["number"]) >= 0.8]
    if not m:
        return "MISSING_IN_LEDGER", [{"field": "invoice_number", "issue": f"{inv['number']} not found in ledger"}]
    r, diffs = m[0], []
    if len(m) > 1:
        diffs.append({"field": "invoice_number", "issue": f"{len(m)} ledger rows share this number"})
    if inv["total"] is not None and r["amount"] is not None and abs(inv["total"] - r["amount"]) > TOL:
        diffs.append({"field": "total", "invoice": str(inv["total"]), "ledger": str(r["amount"])})
    if inv["supplier"] and r["supplier"] and _sim(inv["supplier"], r["supplier"]) < 0.75:
        diffs.append({"field": "supplier", "invoice": inv["supplier"], "ledger": r["supplier"]})
    if inv["date"] and r["date"] and not re.sub(r"\D", "", str(r["date"])).startswith(inv["date"].replace("-", "")):
        diffs.append({"field": "date", "invoice": inv["date"], "ledger": str(r["date"])})
    return ("MISMATCH" if diffs else "MATCHED"), diffs


def compare_invoices(a, b):
    """PDF vs PDF: same invoice number seen in two documents."""
    x, y, diffs = _flat(a), _flat(b), []
    if x["total"] is not None and y["total"] is not None and abs(x["total"] - y["total"]) > TOL:
        diffs.append({"field": "total", "a": str(x["total"]), "b": str(y["total"])})
    if x["supplier"] and y["supplier"] and _sim(x["supplier"], y["supplier"]) < 0.75:
        diffs.append({"field": "supplier", "a": x["supplier"], "b": y["supplier"]})
    if x["date"] and y["date"] and x["date"] != y["date"]:
        diffs.append({"field": "date", "a": x["date"], "b": y["date"]})
    return ("MISMATCH" if diffs else "MATCHED"), diffs
