import fitz  # PyMuPDF
from .errors import ProcessingError
from . import ocr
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
                page = pdf[n - 1]
                text = page.get_text("text").strip()
                if len(text) >= MIN_CHARS:
                    out.append((n, text, "digital", None, ""))
                    continue
                if not page.get_images() and not page.get_drawings() and not text:
                    out.append((n, "", "blank", None, ""))  # truly empty page, skip OCR
                    continue
                ocr_text, conf = ocr.ocr_pdf_page(page)
                out.append((n, ocr_text or text, "ocr", conf, ""))
            except Exception as e:
                out.append((n, "", "error", None, str(e)[:300]))
    return out
