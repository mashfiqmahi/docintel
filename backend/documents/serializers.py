from rest_framework import serializers
from .models import Document


class DocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Document
        fields = ["id", "filename", "kind", "mime", "size", "status", "stage", "progress",
                  "error_code", "error_message", "page_count", "created_at", "updated_at", "warnings"]
