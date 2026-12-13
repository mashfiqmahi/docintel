import json
import re
from datetime import datetime

from . import llm, prompts
from .numbers import numbers_in, parse_amount

FIELDS = prompts.FIELDS
CRITICAL = ("invoice_number", "invoice_date", "supplier_name", "total")
AMOUNTS = ("subtotal", "tax", "total")
TEXT = ("invoice_number", "supplier_name", "customer_name")
MIN_CONF = 0.7
MAX_CHARS = 15000
NUM = re.compile(r"\binv(?:oice)?\b\s*(?:no\.?|number|num\.?|#)?\s*[:#]?\s*([A-Za-z]*[-/]?\d{2,})", re.I)


def norm(s):
    return re.sub(r"\s+", " ", str(s)).casefold().strip()


def segment(pages):
    """pages: [(page_no, text)] -> [{'idx','start','end'}].
    A page whose header shows an invoice number starts a new invoice unless it repeats the current number."""
    segs, cur = [], None
    for no, text in pages:
        m = NUM.search(text[:600])
        number = norm(m.group(1)) if m else None
        if cur is None or (number and number != cur["number"]):
            cur = {"idx": len(segs), "start": no, "end": no, "number": number}
            segs.append(cur)
        else:
            cur["end"] = no
    return [{"idx": s["idx"], "start": s["start"], "end": s["end"]} for s in segs]


def parse_json(raw):
    s = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j < i:
        raise ValueError("no JSON object in reply")
    data = json.loads(s[i:j + 1])
    if not isinstance(data, dict):
        raise ValueError("reply is not a JSON object")
    return data


def extract(text):
    # totals sit at the end of an invoice, so when truncating keep the head AND the tail
    source = text if len(text) <= MAX_CHARS else text[:6000] + "\n[...]\n" + text[-9000:]
    last = None
    for attempt in range(2):
        raw = llm.complete(prompts.SYSTEM, prompts.user_prompt(source, strict=attempt > 0))
        try:
            return ground(parse_json(raw), source)
        except ValueError as e:   # includes JSONDecodeError
            last = e
    raise ValueError(f"LLM returned invalid JSON twice: {last}")


def _field(name, raw, src, nums):
    raw = raw if isinstance(raw, dict) else {}
    empty = {"value": None, "confidence": 0.0, "evidence": None, "flag": None}
    value = raw.get("value")
    if value is None or str(value).strip().lower() in ("", "null", "none", "n/a"):
        return empty
    value, ev = str(value).strip(), str(raw.get("evidence") or "")
    try:
        conf = max(0.0, min(1.0, float(raw.get("confidence"))))
    except (TypeError, ValueError):
        conf = 0.0
    bad = {**empty, "llm_value": value}   # value is dropped, kept only for the reviewer
    if not ev or norm(ev) not in src:
        return {**bad, "flag": "evidence not found in document"}
    if name in TEXT and norm(value) not in norm(ev):
        return {**bad, "flag": "value not in evidence"}
    if name in AMOUNTS:
        d = parse_amount(value)
        if d is None or d not in nums:
            return {**bad, "flag": "amount not found in document"}
        value = str(d)
    elif name == "invoice_date":
        try:
            datetime.strptime(value, "%Y-%m-%d")
        except ValueError:
            return {**bad, "flag": "invalid date"}
        if value[:4] not in ev and value[2:4] not in ev:
            return {**bad, "flag": "date not in evidence"}
    elif name == "currency":
        value = value.upper()
        if not re.fullmatch(r"[A-Z]{3}", value):
            return {**bad, "flag": "invalid currency code"}
    return {"value": value, "confidence": round(conf, 2), "evidence": ev[:200], "flag": None}


def _item(it, src, nums):
    it = it if isinstance(it, dict) else {}
    out = {"description": None, "qty": None, "unit_price": None, "amount": None, "flags": []}
    desc = str(it.get("description") or "").strip()
    if desc:
        if norm(desc) in src:
            out["description"] = desc
        else:
            out["flags"].append("description not in document")
    for k in ("qty", "unit_price", "amount"):
        v = it.get(k)
        if v is None or str(v).strip() == "":
            continue
        d = parse_amount(v)
        if d is None or d not in nums:
            out["flags"].append(f"{k} not in document")
        else:
            out[k] = str(d)
    return out


def ground(data, source):
    src, nums = norm(source), numbers_in(source)
    out = {f: _field(f, data.get(f), src, nums) for f in FIELDS}
    li = data.get("line_items")
    out["line_items"] = [_item(it, src, nums) for it in (li if isinstance(li, list) else [])[:500]]
    reasons = [f"{f}: {out[f]['flag']}" for f in FIELDS if out[f]["flag"]]
    for f in CRITICAL:
        if out[f]["value"] is None and not out[f]["flag"]:
            reasons.append(f"{f}: missing")
        elif out[f]["value"] is not None and out[f]["confidence"] < MIN_CONF:
            reasons.append(f"{f}: low confidence")
    bad = sum(1 for it in out["line_items"] if it["flags"])
    if bad:
        reasons.append(f"{bad} line items not grounded in the text")
    overall = round(sum(out[f]["confidence"] for f in CRITICAL) / len(CRITICAL), 3)
    return {"data": out, "overall_confidence": overall,
            "needs_review": bool(reasons), "review_reasons": reasons}
