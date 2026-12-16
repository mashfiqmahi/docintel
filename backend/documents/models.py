import uuid
from django.db import models
from pgvector.django import VectorField

class Document(models.Model):
    class Status(models.TextChoices):
        UPLOADED = "UPLOADED"
        PROCESSING = "PROCESSING"
        COMPLETED = "COMPLETED"
        NEEDS_REVIEW = "NEEDS_REVIEW"
        FAILED = "FAILED"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    filename = models.CharField(max_length=255)
    file = models.FileField(upload_to="%Y/%m/")
    file_hash = models.CharField(max_length=64, db_index=True)
    mime = models.CharField(max_length=100)
    kind = models.CharField(max_length=20)
    size = models.BigIntegerField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.UPLOADED, db_index=True)
    stage = models.CharField(max_length=30, default="UPLOADED")
    progress = models.PositiveSmallIntegerField(default=0)
    error_code = models.CharField(max_length=30, blank=True)
    error_message = models.TextField(blank=True)
    page_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    warnings = models.JSONField(default=list, blank=True)
    owner = models.ForeignKey("auth.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="documents")

    class Meta:
        ordering = ["-created_at"]


class DocumentPage(models.Model):
    document = models.ForeignKey(Document, related_name="pages", on_delete=models.CASCADE)
    page_no = models.PositiveIntegerField()
    text = models.TextField(blank=True)
    method = models.CharField(max_length=10, default="digital")  # digital | ocr | sheet
    ocr_confidence = models.FloatField(null=True, blank=True)
    error = models.TextField(blank=True)
    data = models.JSONField(null=True, blank=True)   # structured rows for sheet pages

    class Meta:
        unique_together = ("document", "page_no")
        ordering = ["page_no"]


class ProcessingEvent(models.Model):
    document = models.ForeignKey(Document, related_name="events", on_delete=models.CASCADE)
    stage = models.CharField(max_length=30)
    status = models.CharField(max_length=20)  # started | ok | error
    duration_ms = models.PositiveIntegerField(default=0)
    detail = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
class ExtractionResult(models.Model):
    supplier_key = models.CharField(max_length=120, db_index=True, blank=True)
    number_key = models.CharField(max_length=80, db_index=True, blank=True)
    document = models.ForeignKey(Document, related_name="results", on_delete=models.CASCADE)
    segment = models.PositiveIntegerField(default=0)
    page_start = models.PositiveIntegerField(default=1)
    page_end = models.PositiveIntegerField(default=1)
    data = models.JSONField(default=dict)
    overall_confidence = models.FloatField(default=0)
    needs_review = models.BooleanField(default=True)
    review_reasons = models.JSONField(default=list)
    error = models.TextField(blank=True)
    model = models.CharField(max_length=100, blank=True)
    prompt_version = models.CharField(max_length=10, blank=True)
    source_hash = models.CharField(max_length=64, db_index=True, blank=True)
    is_corrected = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("document", "segment")
        ordering = ["segment"]
        
        
class ValidationIssue(models.Model):
    result = models.ForeignKey(ExtractionResult, related_name="issues", on_delete=models.CASCADE)
    code = models.CharField(max_length=40, db_index=True)
    severity = models.CharField(max_length=10)   # error | warning
    field = models.CharField(max_length=60, blank=True)
    message = models.TextField()
    resolved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-severity", "id"]


class Reconciliation(models.Model):
    kind = models.CharField(max_length=20)   # PDF_EXCEL | PDF_PDF
    result = models.ForeignKey(ExtractionResult, related_name="recons", on_delete=models.CASCADE)
    ledger = models.ForeignKey(Document, null=True, blank=True, related_name="+", on_delete=models.CASCADE)
    other = models.ForeignKey(ExtractionResult, null=True, blank=True, related_name="+", on_delete=models.CASCADE)
    status = models.CharField(max_length=20)
    differences = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

class CorrectionLog(models.Model):
    result = models.ForeignKey(ExtractionResult, related_name="corrections", on_delete=models.CASCADE)
    field = models.CharField(max_length=60)
    old_value = models.TextField(blank=True)
    new_value = models.TextField(blank=True)
    user = models.ForeignKey("auth.User", null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)


class Embedding(models.Model):
    document = models.ForeignKey(Document, related_name="embeddings", on_delete=models.CASCADE)
    chunk_no = models.PositiveIntegerField(default=0)
    text = models.TextField()
    vector = VectorField(dimensions=768)