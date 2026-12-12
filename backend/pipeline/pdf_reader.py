import fitz  # PyMuPDF
from .errors import ProcessingError

MIN_CHARS = 50  # fewer characters than this on a page => treat as scanned


def page_count(path):
    try:
        pdf = fitz.open(path)
    except Exception as e:
        raise ProcessingError("CORRUPTED", f"Cannot open PDF: {e}")
    with pdf:
        if pdf.needs_pass:
            raise ProcessingError("PASSWORD_PROTECTED", "PDF is encrypted")
        if pdf.page_count == 0:
            raise ProcessingError("CORRUPTED", "PDF has no readable pages")
        return pdf.page_count


def extract_pages(path, start, end):
    """Return [(page_no, text, method, ocr_conf, error)] for 1-based pages start..end.
    A bad page never kills the chunk: it is recorded with method='error'."""
    out = []
    with fitz.open(path) as pdf:
        for n in range(start, end + 1):
            try:
                text = pdf[n - 1].get_text("text").strip()
                method = "digital" if len(text) >= MIN_CHARS else "scan"  # Step 3: OCR "scan" pages here
                out.append((n, text, method, None, ""))
            except Exception as e:
                out.append((n, "", "error", None, str(e)[:300]))
    return out
