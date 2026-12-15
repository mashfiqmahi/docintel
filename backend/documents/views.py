import hashlib
from django.conf import settings
from django.core.files.base import ContentFile
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser

from pipeline.router import detect_kind
from .models import Document
from .serializers import DocumentSerializer
from .tasks import process_document


class DocumentViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Document.objects.all()
    serializer_class = DocumentSerializer
    parser_classes = [MultiPartParser]
    
    @action(detail=True, methods=["get"])
    def pages(self, request, pk=None):
        doc = self.get_object()
        return Response([{"page_no": p.page_no, "method": p.method, "chars": len(p.text),
                          "preview": p.text[:200], "error": p.error} for p in doc.pages.all()])
                          
    
    @action(detail=True, methods=["get"])
    def result(self, request, pk=None):
        doc = self.get_object()
        return Response([{
            "segment": r.segment,
            "pages": [r.page_start, r.page_end],
            "overall_confidence": r.overall_confidence,
            "needs_review": r.needs_review,
            "review_reasons": r.review_reasons,
            "error": r.error,
            "data": r.data,
            "issues": [
                {"code": i.code, "severity": i.severity, "field": i.field, "message": i.message}
                for i in r.issues.all()
            ],
            "reconciliation": [
                {"kind": c.kind, "status": c.status, "differences": c.differences}
                for c in r.recons.all()
            ],
        } for r in doc.results.all()])
    
    def get_queryset(self):
        qs = super().get_queryset()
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
            dup = Document.objects.filter(file_hash=digest).first()
            if dup:
                results.append({"filename": f.name, "duplicate_of": str(dup.id)})
                continue
            safe_name = f.name.replace("/", "_").replace("\\", "_")[:200]
            doc = Document(filename=safe_name, file_hash=digest, mime=mime, kind=kind, size=len(data))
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

# Create your views here.
