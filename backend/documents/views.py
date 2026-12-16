import hashlib
from django.conf import settings
from django.core.files.base import ContentFile
from rest_framework import viewsets, status
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny
from django.contrib.auth.models import User
from django.contrib.postgres.search import SearchVector, SearchQuery, SearchRank
from django.db.models import Count, Avg, F
from pgvector.django import CosineDistance

from pipeline import embeddings, validator
from pipeline.router import detect_kind
from .models import Document, DocumentPage, ExtractionResult, CorrectionLog, Embedding, ValidationIssue
from .serializers import DocumentSerializer
from .tasks import process_document, validate_result, index_document
from rest_framework.parsers import MultiPartParser, JSONParser


def validator_fields():
    return ["invoice_number", "invoice_date", "supplier_name", "customer_name",
            "subtotal", "tax", "total", "currency"]


class DocumentViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Document.objects.all()
    serializer_class = DocumentSerializer
    parser_classes = [MultiPartParser, JSONParser]

    @action(detail=True, methods=["get"])
    def pages(self, request, pk=None):
        doc = self.get_object()
        return Response([{"page_no": p.page_no, "method": p.method, "chars": len(p.text),
                          "preview": p.text[:200], "error": p.error} for p in doc.pages.all()])

    @action(detail=True, methods=["get", "patch"])
    def result(self, request, pk=None):
        doc = self.get_object()
        if request.method == "PATCH":
            r = doc.results.get(segment=int(request.data.get("segment", 0)))
            for field, new in (request.data.get("fields") or {}).items():
                old = (r.data.get(field) or {}).get("value")
                if field not in validator_fields():
                    continue
                r.data[field] = {"value": new, "confidence": 1.0, "evidence": "manual correction", "flag": None}
                CorrectionLog.objects.create(result=r, field=field, old_value=str(old or ""),
                                             new_value=str(new or ""), user=request.user)
            if "line_items" in request.data:
                r.data["line_items"] = request.data["line_items"]
            r.is_corrected, r.version, r.error = True, r.version + 1, ""
            r.review_reasons, r.needs_review = [], False
            r.save()
            validate_result(r)
            flagged = doc.results.filter(needs_review=True).exists()
            doc.status = "NEEDS_REVIEW" if flagged else "COMPLETED"
            doc.save(update_fields=["status", "updated_at"])
        return Response([{
            "segment": r.segment, "pages": [r.page_start, r.page_end], "version": r.version,
            "is_corrected": r.is_corrected, "overall_confidence": r.overall_confidence,
            "needs_review": r.needs_review, "review_reasons": r.review_reasons, "error": r.error, "data": r.data,
            "issues": [{"code": i.code, "severity": i.severity, "field": i.field, "message": i.message}
                       for i in r.issues.all()],
            "reconciliation": [{"kind": c.kind, "status": c.status, "differences": c.differences}
                               for c in r.recons.all()],
            "corrections": [{"field": c.field, "old": c.old_value, "new": c.new_value,
                             "at": c.created_at} for c in r.corrections.all()],
        } for r in doc.results.all()])

    def get_queryset(self):
        qs = Document.objects.filter(owner=self.request.user)
        p = self.request.query_params
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        if p.get("q"):
            qs = qs.filter(filename__icontains=p["q"])
        return qs

    def create(self, request):
        files = request.FILES.getlist("files")
        if not files:
            return Response({"error": "No files provided (field name: files)"}, status=400)
        results = []
        for f in files:
            if f.size == 0 or f.size > settings.MAX_UPLOAD_BYTES:
                results.append({"filename": f.name, "error": "EMPTY_OR_TOO_LARGE"})
                continue
            data = f.read()
            mime, kind = detect_kind(data[:4096], f.name)
            if not kind:
                results.append({"filename": f.name, "error": f"UNSUPPORTED_TYPE ({mime})"})
                continue
            digest = hashlib.sha256(data).hexdigest()
            dup = Document.objects.filter(owner=request.user, file_hash=digest).first()
            if dup:
                results.append({"filename": f.name, "duplicate_of": str(dup.id)})
                continue
            safe_name = f.name.replace("/", "_").replace("\\", "_")[:200]
            doc = Document(owner=request.user, filename=safe_name, file_hash=digest, mime=mime, kind=kind, size=len(data))
            doc.file.save(f"{digest[:16]}_{safe_name}", ContentFile(data), save=True)
            process_document.delay(str(doc.id))
            results.append({"filename": f.name, "id": str(doc.id), "status": doc.status})
        return Response({"results": results}, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=["post"])
    def reprocess(self, request, pk=None):
        doc = self.get_object()
        if doc.status != Document.Status.FAILED:
            return Response({"error": "Only FAILED documents can be reprocessed"}, status=400)
        doc.status, doc.progress = Document.Status.UPLOADED, 0
        doc.save(update_fields=["status", "progress"])
        process_document.delay(str(doc.id))
        return Response({"id": str(doc.id), "status": doc.status}, status=202)


@api_view(["POST"])
@permission_classes([AllowAny])
def register(request):
    u, p = request.data.get("username", ""), request.data.get("password", "")
    if len(u) < 3 or len(p) < 8 or User.objects.filter(username=u).exists():
        return Response({"error": "username >= 3 chars, password >= 8 chars, username must be free"}, status=400)
    user = User.objects.create_user(u, password=p)
    return Response({"token": Token.objects.create(user=user).key}, status=201)


@api_view(["POST"])
@permission_classes([AllowAny])
def login(request):
    from django.contrib.auth import authenticate
    user = authenticate(username=request.data.get("username"), password=request.data.get("password"))
    if not user:
        return Response({"error": "invalid credentials"}, status=400)
    return Response({"token": Token.objects.get_or_create(user=user)[0].key})


@api_view(["GET"])
def search(request):
    q, mode = request.query_params.get("q", "").strip(), request.query_params.get("mode", "hybrid")
    if not q:
        return Response({"error": "q is required"}, status=400)
    docs = Document.objects.filter(owner=request.user)
    kw, sem = [], []
    if mode in ("keyword", "hybrid"):
        qs = (DocumentPage.objects.filter(document__in=docs)
              .annotate(rank=SearchRank(SearchVector("text"), SearchQuery(q)))
              .filter(rank__gt=0).order_by("-rank")[:30])
        for p in qs:
            if p.document_id not in kw:
                kw.append(p.document_id)
    if mode in ("semantic", "hybrid"):
        try:
            qv = embeddings.embed([q])[0]
            es = (Embedding.objects.filter(document__in=docs)
                  .annotate(d=CosineDistance("vector", qv)).order_by("d")[:30])
            for e in es:
                if e.document_id not in sem:
                    sem.append(e.document_id)
        except Exception:
            sem = []
    score = {}
    for lst in (kw, sem):  # reciprocal rank fusion
        for rank, did in enumerate(lst):
            score[did] = score.get(did, 0) + 1 / (60 + rank)
    ids = sorted(score, key=score.get, reverse=True)[:20]
    by = {d.id: d for d in docs.filter(id__in=ids)}
    return Response({"mode": mode, "results": [
        {"id": str(i), "filename": by[i].filename, "status": by[i].status, "score": round(score[i], 4)}
        for i in ids if i in by]})


@api_view(["GET"])
def metrics(request):
    qs = Document.objects.filter(owner=request.user)
    total = qs.count()
    by = {r["status"]: r["n"] for r in qs.values("status").annotate(n=Count("id"))}
    ok = by.get("COMPLETED", 0) + by.get("NEEDS_REVIEW", 0)
    return Response({"total": total, "by_status": by,
                     "success_rate": round(ok / total, 3) if total else None,
                     "failure_rate": round(by.get("FAILED", 0) / total, 3) if total else None})