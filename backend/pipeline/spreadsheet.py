import csv
import io
from datetime import datetime, time

import chardet
import pandas as pd

from .errors import ProcessingError

ROWS_PER_PAGE = 200
OLE_SIG = b"\xd0\xcf\x11\xe0"  # an encrypted .xlsx is an OLE container, not a zip


def _clean(v):
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return None
    if isinstance(v, datetime):
        s = v.date().isoformat() if v.time() == time(0) else v.isoformat(sep=" ")
    elif isinstance(v, float) and v.is_integer():
        s = str(int(v))
    else:
        s = str(v).strip()
    return s or None


def _is_num(s):
    try:
        float(s.replace(",", ""))
        return True
    except ValueError:
        return False


def _find_header(df):
    """First of the top 20 rows that is mostly filled and mostly non-numeric."""
    width = df.shape[1]
    for i in range(min(len(df), 20)):
        vals = [v for v in df.iloc[i] if isinstance(v, str)]
        if len(vals) >= max(2, width * 0.5) and sum(_is_num(v) for v in vals) <= 0.3 * len(vals):
            return i
    return 0


def _headers(row):
    seen, out = {}, []
    for j, v in enumerate(row):
        name = v if v is not None else f"col_{j + 1}"
        seen[name] = seen.get(name, 0) + 1
        out.append(name if seen[name] == 1 else f"{name}_{seen[name]}")
    return out


def _read_csv(path):
    raw = open(path, "rb").read()
    if not raw.strip():
        raise ProcessingError("EMPTY", "CSV file is empty")
    enc = chardet.detect(raw[:100_000])["encoding"] or "utf-8"
    try:
        text = raw.decode(enc)
    except (UnicodeDecodeError, LookupError):
        text = raw.decode("latin-1")
    lines = [l for l in text.splitlines()[:50] if l.strip()]
    sep = max(",;\t|", key=lambda d: sum(l.count(d) for l in lines))
    rows = list(csv.reader(io.StringIO(text), delimiter=sep))
    width = max((len(r) for r in rows), default=0)
    return {"Sheet1": pd.DataFrame([r + [None] * (width - len(r)) for r in rows], dtype=object)}


def _read_excel(path, ext):
    with open(path, "rb") as f:
        if ext == "xlsx" and f.read(4) == OLE_SIG:
            raise ProcessingError("PASSWORD_PROTECTED", "Workbook is encrypted")
    try:
        return pd.read_excel(path, sheet_name=None, header=None, dtype=object,
                             engine="xlrd" if ext == "xls" else "openpyxl")
    except Exception as e:
        if "encrypt" in str(e).lower() or "password" in str(e).lower():
            raise ProcessingError("PASSWORD_PROTECTED", "Workbook is encrypted")
        raise ProcessingError("CORRUPTED", f"Cannot read workbook: {e}"[:300])


def parse(path, filename):
    """Return (pages, warnings). Each page = {'text': str, 'data': {...}} (<=200 rows)."""
    ext = filename.lower().rsplit(".", 1)[-1]
    frames = _read_csv(path) if ext == "csv" else _read_excel(path, ext)
    pages, warnings = [], []
    for name, df in frames.items():
        df = df.apply(lambda col: col.map(_clean)).astype(object)
        df = df.where(df.notna(), None)
        df = df.dropna(how="all").dropna(axis=1, how="all").reset_index(drop=True)
        if df.empty:
            warnings.append(f"Sheet '{name}' is empty and was skipped")
            continue
        h = _find_header(df)
        headers = _headers(df.iloc[h])
        preamble = [" ".join(v for v in df.iloc[i] if isinstance(v, str)) for i in range(h)]
        records = [dict(zip(headers, r)) for r in df.iloc[h + 1:].itertuples(index=False)]
        if not records:
            warnings.append(f"Sheet '{name}' has a header but no data rows")
        for i in range(0, max(len(records), 1), ROWS_PER_PAGE):
            chunk = records[i:i + ROWS_PER_PAGE]
            lines = [" | ".join(f"{k}: {v}" for k, v in r.items() if v is not None) for r in chunk]
            pages.append({
                "text": f"[Sheet: {name} | rows {i + 1}-{i + len(chunk)}]\n" + "\n".join(lines),
                "data": {"sheet": name, "headers": headers, "rows": chunk, "preamble": preamble},
            })
    if not pages:
        raise ProcessingError("EMPTY", "No readable data in file")
    return pages, warnings
