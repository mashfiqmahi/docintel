import hashlib
import logging
import os
from datetime import timedelta
from django.utils import timezone
from pipeline import embeddings
from .models import Embedding
from celery import shared_task, chord

from pipeline import pdf_reader, spreadsheet, ocr, extractor, llm, prompts, validator, reconcile
from pipeline.errors import ProcessingError
from .models import Document, DocumentPage, ProcessingEvent, ExtractionResult, ValidationIssue, Reconciliation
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
    set_stage(doc, "TEXT_EXTRACTED", 40)
    if doc.kind == "spreadsheet":   # ledgers are reconciled in step 5, not sent to the LLM
        index_document.delay(str(doc.id))
        set_stage(doc, "COMPLETED", 100, Document.Status.COMPLETED)
    else:
        extract_document.delay(str(doc.id))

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
    Document.objects.filter(pk=doc_id).update(progress=10 + int(30 * done / max(doc.page_count, 1)))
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
        
def _as_res(row):
    return {"data": row.data, "overall_confidence": row.overall_confidence,
            "needs_review": row.needs_review, "review_reasons": row.review_reasons}


@shared_task
def extract_document(doc_id):
    doc = Document.objects.get(pk=doc_id)
    Document.objects.filter(pk=doc_id).update(error_code="", error_message="")
    try:
        set_stage(doc, "EXTRACTION", 45, Document.Status.PROCESSING)
        pages = list(doc.pages.exclude(text="").order_by("page_no").values_list("page_no", "text"))
        segs = extractor.segment(pages)
        if not segs:
            raise ProcessingError("OCR_EMPTY", "No text to extract from")
        doc.results.filter(segment__gte=len(segs)).delete()   # drop stale segments on reprocess
        chord([extract_segment.s(doc_id, s["idx"], s["start"], s["end"], len(segs)) for s in segs])(
            finalize_extraction.s(doc_id))
    except ProcessingError as e:
        fail(doc, e.code, e)
    except Exception as e:
        log.exception("extract_document failed")
        fail(doc, "INTERNAL", e)


@shared_task(bind=True, max_retries=4)
def extract_segment(self, doc_id, idx, start, end, total):
    rows = (DocumentPage.objects.filter(document_id=doc_id, page_no__gte=start, page_no__lte=end)
            .exclude(text="").order_by("page_no").values_list("page_no", "text"))
    text = "\n\n".join(f"[page {n}]\n{t}" for n, t in rows)
    h = hashlib.sha256((prompts.VERSION + text).encode()).hexdigest()
    res, error = None, ""
    try:
        cached = ExtractionResult.objects.filter(source_hash=h, is_corrected=False, error="").first()
        res = _as_res(cached) if cached else extractor.extract(text)
    except llm.LLMTransientError as e:
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e, countdown=min(5 * 2 ** self.request.retries, 120))
        error = f"LLM_UNAVAILABLE: {e}"
    except llm.LLMNotConfigured:
        error = "LLM_NOT_CONFIGURED"
    except Exception as e:   # a segment must never leave the chord hanging
        log.exception("extract_segment failed")
        error = f"{type(e).__name__}: {e}"[:300]
    ExtractionResult.objects.update_or_create(
        document_id=doc_id, segment=idx,
        defaults={"page_start": start, "page_end": end, "source_hash": h,
                  "prompt_version": prompts.VERSION, "model": os.environ.get("LLM_MODEL", ""),
                  "data": res["data"] if res else {},
                  "overall_confidence": res["overall_confidence"] if res else 0,
                  "needs_review": res["needs_review"] if res else True,
                  "review_reasons": res["review_reasons"] if res else [error[:200]],
                  "error": error, "is_corrected": False})
    done = ExtractionResult.objects.filter(document_id=doc_id).count()
    Document.objects.filter(pk=doc_id).update(progress=45 + int(50 * done / max(total, 1)))
    return idx


def validate_result(r):
    g = lambda k: (r.data.get(k) or {}).get("value")
    r.supplier_key, r.number_key = validator.norm_key(g("supplier_name"))[:120], validator.norm_key(g("invoice_number"))[:80]
    issues = validator.validate(r.data) if not r.error else []
    if r.supplier_key and r.number_key:
        dup = (ExtractionResult.objects.filter(supplier_key=r.supplier_key, number_key=r.number_key,
                                               document__owner=r.document.owner)
               .exclude(pk=r.pk).exclude(document=r.document).select_related("document").first())
        if dup:
            issues.append({"code": "DUPLICATE_INVOICE", "severity": "error", "field": "invoice_number",
                           "message": f"same supplier and invoice number already in {dup.document.filename}"})
        same = ExtractionResult.objects.filter(document=r.document, supplier_key=r.supplier_key,
                                               number_key=r.number_key).exclude(pk=r.pk).exists()
        if same and r.segment > 0:
            issues.append({"code": "DUPLICATE_INVOICE", "severity": "error", "field": "invoice_number",
                           "message": "invoice number repeated inside this file"})
    r.issues.all().delete()
    ValidationIssue.objects.bulk_create([ValidationIssue(result=r, **i) for i in issues])
    reasons = [f"{i['code']}: {i['message']}" for i in issues if i["severity"] == "error"]
    r.review_reasons = reasons + [x for x in r.review_reasons if x not in reasons]
    r.needs_review = bool(r.error) or any(i["severity"] == "error" for i in issues) or \
        any(i["code"] == "LOW_CONFIDENCE" for i in issues) or bool(r.review_reasons)
    r.save()


def reconcile_document(doc):
    ledgers = Document.objects.filter(kind="spreadsheet", status="COMPLETED", owner=doc.owner)
    rows = []
    for L in ledgers:
        rows += reconcile.ledger_rows(p.data for p in L.pages.all() if p.data)
    for r in doc.results.exclude(error=""):
        continue
    for r in doc.results.filter(error=""):
        r.recons.all().delete()
        if rows:
            st, diffs = reconcile.compare_to_ledger(r, rows)
            Reconciliation.objects.create(kind="PDF_EXCEL", result=r, status=st, differences=diffs)
            if st in ("MISMATCH", "MISSING_IN_LEDGER"):
                ValidationIssue.objects.create(result=r, code=f"LEDGER_{st}", severity="warning",
                                               field="ledger", message="; ".join(str(d) for d in diffs)[:500])
        if r.number_key:
            for o in ExtractionResult.objects.filter(number_key=r.number_key, document__owner=doc.owner).exclude(document=doc)[:3]:
                if o.supplier_key == r.supplier_key or not o.supplier_key:
                    st, diffs = reconcile.compare_invoices(r, o)
                    Reconciliation.objects.create(kind="PDF_PDF", result=r, other=o, status=st, differences=diffs)


@shared_task
def finalize_extraction(results, doc_id):
    doc = Document.objects.get(pk=doc_id)
    qs = doc.results.all()
    total, errs = qs.count(), qs.exclude(error="").count()
    if total and errs == total:
        code = "LLM_NOT_CONFIGURED" if qs.filter(error="LLM_NOT_CONFIGURED").exists() else "LLM_ERROR"
        return fail(doc, code, qs.first().error)
    set_stage(doc, "VALIDATION", 97)
    for r in doc.results.all():
        validate_result(r)
    reconcile_document(doc)
    set_stage(doc, "EXTRACTED", 99)
    flagged = doc.results.filter(needs_review=True).exists() or \
        ValidationIssue.objects.filter(result__document=doc, severity="error").exists()
    status = Document.Status.NEEDS_REVIEW if flagged else Document.Status.COMPLETED
    index_document.delay(str(doc.id))
    set_stage(doc, "COMPLETED", 100, status)


@shared_task
def revalidate_all():
    for doc in Document.objects.exclude(kind="spreadsheet").filter(results__isnull=False).distinct():
        for r in doc.results.all():
            validate_result(r)
        reconcile_document(doc)
        flagged = doc.results.filter(needs_review=True).exists()
        Document.objects.filter(pk=doc.pk).update(
            status=Document.Status.NEEDS_REVIEW if flagged else Document.Status.COMPLETED)





@shared_task
def index_document(doc_id):
    doc = Document.objects.get(pk=doc_id)
    doc.embeddings.all().delete()
    text = "\n".join(doc.pages.exclude(text="").order_by("page_no").values_list("text", flat=True))
    parts = embeddings.chunks(text)
    if not parts:
        return
    try:
        vecs = embeddings.embed(parts)
    except Exception:
        log.exception("embedding failed")   # search degrades to keyword only
        return
    Embedding.objects.bulk_create([Embedding(document=doc, chunk_no=i, text=t, vector=v)
                                   for i, (t, v) in enumerate(zip(parts, vecs))])


@shared_task
def sweep_stuck():
    cutoff = timezone.now() - timedelta(minutes=20)
    for d in Document.objects.filter(status="PROCESSING", updated_at__lt=cutoff):
        fail(d, "TIMEOUT", "Processing did not finish, use reprocess")