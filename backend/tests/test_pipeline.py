from decimal import Decimal

import pytest

from pipeline import extractor, numbers, pdf_reader, router, spreadsheet, validator
from pipeline.errors import ProcessingError

SRC = "Invoice No: INV-1\nDate: 2026-03-15\nSupplier: Acme Ltd\nSubtotal: 1000.00\nTax: 180.00\nTotal: 1180.00 USD"


def F(v, ev, c=0.95):
    return {"value": v, "confidence": c, "evidence": ev}


GOOD = {"invoice_number": F("INV-1", "Invoice No: INV-1"), "invoice_date": F("2026-03-15", "Date: 2026-03-15"),
        "supplier_name": F("Acme Ltd", "Supplier: Acme Ltd"), "subtotal": F("1000.00", "Subtotal: 1000.00"),
        "tax": F("180.00", "Tax: 180.00"), "total": F("1180.00", "Total: 1180.00 USD"),
        "currency": F("USD", "1180.00 USD"), "line_items": []}


# ---- numbers
@pytest.mark.parametrize("s,exp", [("1,180.00", "1180.00"), ("1.180,00", "1180.00"), ("120,50", "120.50"),
                                   ("(45.00)", "-45.00"), ("$ 99", "99"), ("1,180", "1180")])
def test_parse_amount(s, exp):
    assert numbers.parse_amount(s) == Decimal(exp)


def test_parse_amount_garbage():
    assert numbers.parse_amount("abc") is None and numbers.parse_amount(None) is None


# ---- router
def test_router_detects_pdf_by_content_not_extension():
    assert router.detect_kind(b"%PDF-1.4\n1 0 obj", "x.txt")[1] == "pdf"


def test_router_rejects_executable_named_pdf():
    assert router.detect_kind(b"MZ\x90\x00\x03" + b"\x00" * 100, "evil.pdf")[1] is None


# ---- PDF
def test_digital_pdf_pages(fx):
    assert pdf_reader.page_count(fx("digital_45p.pdf")) == 45
    rows = pdf_reader.extract_pages(fx("digital_45p.pdf"), 1, 3)
    assert len(rows) == 3 and all(r[2] == "digital" and "Invoice INV-" in r[1] for r in rows)


def test_corrupt_pdf(fx):
    with pytest.raises(ProcessingError) as e:
        pdf_reader.page_count(fx("corrupt.pdf"))
    assert e.value.code == "CORRUPTED"


def test_blank_pdf_pages_are_blank_not_ocr(fx):
    assert pdf_reader.extract_pages(fx("blank_scan.pdf"), 1, 1)[0][2] == "blank"


# ---- OCR
def test_ocr_clean_image(fx):
    from pipeline import ocr
    text = ocr.ocr_image_file(fx("invoice_clean.png"))[0][1]
    assert "INV-2041" in text and "1180.00" in text


def test_ocr_tiff_has_two_frames(fx):
    from pipeline import ocr
    assert len(ocr.ocr_image_file(fx("invoice_multi.tiff"))) == 2


def test_ocr_corrupt_image(fx):
    from pipeline import ocr
    with pytest.raises(ProcessingError) as e:
        ocr.ocr_image_file(fx("corrupt.png"))
    assert e.value.code == "CORRUPTED"


def test_ocr_blank_image_has_no_text(fx):
    from pipeline import ocr
    assert ocr.ocr_image_file(fx("blank.png"))[0][1].strip() == ""


# ---- spreadsheets
def test_csv_latin1_semicolon_and_title_rows(fx):
    pages, _ = spreadsheet.parse(fx("ledger.csv"), "ledger.csv")
    d = pages[0]["data"]
    assert d["headers"][:2] == ["Invoice No", "Supplier"] and d["rows"][0]["Supplier"] == "Café Ltd"


def test_xlsx_skips_empty_sheet(fx):
    pages, warnings = spreadsheet.parse(fx("multi.xlsx"), "multi.xlsx")
    assert len(pages) == 1 and any("Empty" in w for w in warnings)


def test_empty_csv(tmp_path):
    p = tmp_path / "e.csv"
    p.write_bytes(b"")
    with pytest.raises(ProcessingError) as e:
        spreadsheet.parse(str(p), "e.csv")
    assert e.value.code == "EMPTY"


def test_corrupt_xlsx(tmp_path):
    p = tmp_path / "x.xlsx"
    p.write_bytes(b"PK\x03\x04 not really a workbook")
    with pytest.raises(ProcessingError) as e:
        spreadsheet.parse(str(p), "x.xlsx")
    assert e.value.code == "CORRUPTED"


# ---- extraction grounding (no LLM call)
def test_grounding_keeps_supported_values():
    r = extractor.ground(dict(GOOD), SRC)
    assert r["data"]["total"]["value"] == "1180.00" and not r["needs_review"]


def test_grounding_drops_invented_evidence():
    bad = {**GOOD, "supplier_name": F("Globex", "Supplier: Globex")}
    r = extractor.ground(bad, SRC)
    assert r["data"]["supplier_name"]["value"] is None and r["needs_review"]


def test_grounding_drops_number_not_in_text():
    bad = {**GOOD, "total": F("9999.00", "Total: 1180.00 USD")}
    assert extractor.ground(bad, SRC)["data"]["total"]["value"] is None


def test_grounding_missing_date_is_not_invented():
    bad = {**GOOD, "invoice_date": {"value": None, "confidence": 0, "evidence": None}}
    r = extractor.ground(bad, SRC)
    assert r["data"]["invoice_date"]["value"] is None and r["needs_review"]


def test_segmentation_splits_on_new_invoice_number():
    pages = [(1, "Invoice No: INV-101\nx"), (2, "continued"), (3, "Invoice No: INV-102\ny")]
    assert [(s["start"], s["end"]) for s in extractor.segment(pages)] == [(1, 2), (3, 3)]

def test_segmentation_ignores_page_x_of_y_header():
    pages = [(1, "Invoice No: INV-101\nx"), (2, "Invoice 2 of 3\ncontinued")]
    assert len(extractor.segment(pages)) == 1


def test_extract_with_mocked_llm(monkeypatch):
    import json
    monkeypatch.setattr("pipeline.llm.complete", lambda *a, **k: json.dumps(GOOD))
    assert extractor.extract(SRC)["data"]["invoice_number"]["value"] == "INV-1"


def test_extract_retries_invalid_json(monkeypatch):
    import json
    replies = iter(["not json", json.dumps(GOOD)])
    monkeypatch.setattr("pipeline.llm.complete", lambda *a, **k: next(replies))
    assert extractor.extract(SRC)["data"]["total"]["value"] == "1180.00"


def test_extract_gives_up_after_two_bad_replies(monkeypatch):
    monkeypatch.setattr("pipeline.llm.complete", lambda *a, **k: "nope")
    with pytest.raises(ValueError):
        extractor.extract(SRC)


# ---- validation rules
def data(**over):
    d = {k: {"value": v["value"], "confidence": 0.95, "flag": None} for k, v in GOOD.items() if k != "line_items"}
    d["line_items"] = []
    for k, v in over.items():
        d[k] = {"value": v, "confidence": 0.95, "flag": None} if k != "line_items" else v
    return d


def codes(d):
    return {i["code"] for i in validator.validate(d)}


def test_valid_invoice_has_no_errors():
    assert not [i for i in validator.validate(data()) if i["severity"] == "error"]


def test_total_mismatch():
    assert "TOTAL_MISMATCH" in codes(data(total="1250.00"))


def test_missing_fields():
    assert "MISSING_FIELD" in codes(data(invoice_number=None))


def test_line_math_and_sum():
    items = [{"qty": "2", "unit_price": "400.00", "amount": "900.00"}]
    c = codes(data(line_items=items))
    assert "LINE_MATH" in c and "LINE_SUM_MISMATCH" in c


def test_future_date():
    assert "FUTURE_DATE" in codes(data(invoice_date="2099-01-01"))


def test_unknown_currency_and_negative():
    assert "UNKNOWN_CURRENCY" in codes(data(currency="ZZZ"))
    assert "NEGATIVE_AMOUNT" in codes(data(subtotal="-5.00", total="-5.00", tax="0"))
