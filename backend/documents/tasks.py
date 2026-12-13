import logging
from celery import shared_task, chord

from pipeline import pdf_reader, spreadsheet, ocr
from pipeline.errors import ProcessingError
from .models import Document, DocumentPage, ProcessingEvent

log = logging.getLogger(__name__)
CHUNK_PAGES = 20


def set_stage(doc, stage, progress, status=None):
    doc.stage, doc.progress = stage, progress
    if status:
        doc.status = status
    doc.save(update_fields=["stage", "progress", "status", "updated_at"])
    ProcessingEvent.objects.create(document=doc, stage=stage, status="ok")


def fail(doc, code, message):
    doc.status, doc.error_code, doc.error_message = Document.Status.FAILED, code, str(message)[:500]
    doc.save(update_fields=["status", "error_code", "error_message", "updated_at"])
    ProcessingEvent.objects.create(document=doc, stage=doc.stage, status="error",
                                   detail=f"{code}: {message}"[:500])


def finish_text_stage(doc, warnings):
    doc.warnings = warnings
    doc.save(update_fields=["warnings", "updated_at"])
    set_stage(doc, "TEXT_EXTRACTED", 90)
    # Step 4 will enqueue LLM extraction here instead of completing.
    set_stage(doc, "COMPLETED", 100, Document.Status.COMPLETED)


def finalize_ocr_text(doc):
    pages = doc.pages.all()
    warnings = []
    errors = pages.filter(method="error").count()
    if errors:
        warnings.append(f"{errors} pages failed to read")
    low = pages.filter(ocr_confidence__lt=ocr.LOW_CONF).exclude(text="").count()
    if low:
        warnings.append(f"{low} pages have low OCR confidence (<{int(ocr.LOW_CONF)}%), review needed")
    if errors == pages.count():
        raise ProcessingError("CORRUPTED", "No page could be read")
    if not pages.exclude(text="").exists():
        raise ProcessingError("OCR_EMPTY", "No text could be recognized")
    finish_text_stage(doc, warnings)


@shared_task(bind=True, autoretry_for=(ConnectionError, TimeoutError), retry_backoff=True, max_retries=3)
def process_document(self, doc_id):
    doc = Document.objects.get(pk=doc_id)
    doc.pages.all().delete()  # idempotent: safe for retries and reprocess
    doc.error_code = doc.error_message = ""
    doc.warnings, doc.page_count = [], 0
    doc.save(update_fields=["error_code", "error_message", "warnings", "page_count", "updated_at"])
    try:
        set_stage(doc, "TYPE_DETECTED", 5, Document.Status.PROCESSING)
        path = doc.file.path
        if doc.kind == "pdf":
            n = pdf_reader.page_count(path)
            doc.page_count = n
            doc.save(update_fields=["page_count", "updated_at"])
            set_stage(doc, "TEXT_EXTRACTION", 10)
            ranges = [(s, min(s + CHUNK_PAGES - 1, n)) for s in range(1, n + 1, CHUNK_PAGES)]
            chord([extract_pdf_chunk.s(doc_id, a, b) for a, b in ranges])(finalize_pdf.s(doc_id))
        elif doc.kind == "spreadsheet":
            set_stage(doc, "TEXT_EXTRACTION", 10)
            pages, warnings = spreadsheet.parse(path, doc.filename)
            DocumentPage.objects.bulk_create([
                DocumentPage(document=doc, page_no=i, text=p["text"], method="sheet", data=p["data"])
                for i, p in enumerate(pages, 1)])
            doc.page_count = len(pages)
            doc.save(update_fields=["page_count", "updated_at"])
            finish_text_stage(doc, warnings)
        elif doc.kind == "image":
            set_stage(doc, "OCR", 10)
            rows = ocr.ocr_image_file(path)
            DocumentPage.objects.bulk_create([
                DocumentPage(document=doc, page_no=n, text=t, method=m, ocr_confidence=c, error=err)
                for n, t, m, c, err in rows])
            doc.page_count = len(rows)
            doc.save(update_fields=["page_count", "updated_at"])
            finalize_ocr_text(doc)
    except ProcessingError as e:
        fail(doc, e.code, e)
    except (ConnectionError, TimeoutError):
        raise  # let Celery retry with backoff
    except Exception as e:
        log.exception("process_document failed")
        fail(doc, "INTERNAL", e)


@shared_task(bind=True, autoretry_for=(OSError,), retry_backoff=True, max_retries=2, soft_time_limit=600)
def extract_pdf_chunk(self, doc_id, start, end):
    doc = Document.objects.get(pk=doc_id)
    rows = pdf_reader.extract_pages(doc.file.path, start, end)
    DocumentPage.objects.bulk_create(
        [DocumentPage(document_id=doc_id, page_no=n, text=t, method=m, ocr_confidence=c, error=err)
         for n, t, m, c, err in rows],
        ignore_conflicts=True)
    done = DocumentPage.objects.filter(document_id=doc_id).count()
    Document.objects.filter(pk=doc_id).update(progress=10 + int(80 * done / max(doc.page_count, 1)))
    return len(rows)


@shared_task
def finalize_pdf(results, doc_id):
    doc = Document.objects.get(pk=doc_id)
    try:
        got, total = doc.pages.count(), doc.page_count
        if got < total:
            doc.warnings = [f"{total - got} pages were not processed"]
            doc.save(update_fields=["warnings", "updated_at"])
        finalize_ocr_text(doc)
        if got < total:  # finish_text_stage overwrote warnings, restore it
            doc.warnings = [f"{total - got} pages were not processed"] + doc.warnings
            doc.save(update_fields=["warnings", "updated_at"])
    except ProcessingError as e:
        fail(doc, e.code, e)
    except Exception as e:
        log.exception("finalize_pdf failed")
        fail(doc, "INTERNAL", e)
