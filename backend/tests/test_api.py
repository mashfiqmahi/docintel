import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from documents.models import Document

pytestmark = pytest.mark.django_db


@pytest.fixture
def client(django_user_model):
    u = django_user_model.objects.create_user("t1", password="password123")
    c = APIClient()
    c.force_authenticate(u)
    c.user = u
    return c


def up(client, name, content):
    return client.post("/api/documents/", {"files": SimpleUploadedFile(name, content)}, format="multipart")


def test_requires_auth():
    assert APIClient().get("/api/documents/").status_code == 401


def test_register_and_login():
    c = APIClient()
    assert c.post("/api/auth/register/", {"username": "bob", "password": "password123"}, format="json").status_code == 201
    assert c.post("/api/auth/login/", {"username": "bob", "password": "password123"}, format="json").status_code == 200
    assert c.post("/api/auth/login/", {"username": "bob", "password": "wrong"}, format="json").status_code == 400


def test_upload_rejects_unsupported(client):
    r = up(client, "evil.pdf", b"MZ\x90\x00" + b"\x00" * 200)
    assert r.status_code == 202 and "UNSUPPORTED_TYPE" in r.json()["results"][0]["error"]


def test_upload_rejects_empty(client):
    assert "EMPTY_OR_TOO_LARGE" in up(client, "a.pdf", b"").json()["results"][0]["error"]


def test_upload_no_files(client):
    assert client.post("/api/documents/", {}, format="multipart").status_code == 400


def test_corrupt_pdf_fails_with_code(client, fx):
    up(client, "c.pdf", open(fx("corrupt.pdf"), "rb").read())
    d = Document.objects.get(filename="c.pdf")
    assert d.status == "FAILED" and d.error_code == "CORRUPTED"


def test_duplicate_upload_detected(client, fx):
    raw = open(fx("corrupt.pdf"), "rb").read()
    up(client, "c.pdf", raw)
    assert "duplicate_of" in up(client, "c2.pdf", raw).json()["results"][0]


def test_reprocess_only_failed(client, fx):
    up(client, "ok.csv", open(fx("ledger.csv"), "rb").read())
    d = Document.objects.get(filename="ok.csv")
    assert client.post(f"/api/documents/{d.id}/reprocess/").status_code == 400


def test_user_isolation(client, django_user_model, fx):
    up(client, "ok.csv", open(fx("ledger.csv"), "rb").read())
    other = APIClient()
    other.force_authenticate(django_user_model.objects.create_user("t2", password="password123"))
    assert other.get("/api/documents/").json()["count"] == 0


def test_correction_creates_audit_log_and_revalidates(client, monkeypatch, fx):
    from documents.models import ExtractionResult
    d = Document.objects.create(filename="x.pdf", file="x.pdf", file_hash="h", mime="application/pdf",
                                kind="pdf", size=1, status="NEEDS_REVIEW", owner=client.user)
    f = lambda v: {"value": v, "confidence": 0.9, "evidence": "e", "flag": None}
    ExtractionResult.objects.create(document=d, segment=0, data={
        "invoice_number": f("INV-9"), "invoice_date": f("2026-01-01"), "supplier_name": f("S"),
        "subtotal": f("100.00"), "tax": f("10.00"), "total": f("150.00"), "currency": f("USD"),
        "customer_name": f("C"), "line_items": []})
    r = client.patch(f"/api/documents/{d.id}/result/", {"segment": 0, "fields": {"total": "110.00"}}, format="json")
    seg = r.json()[0]
    assert seg["corrections"][0]["old"] == "150.00" and seg["corrections"][0]["new"] == "110.00"
    assert not [i for i in seg["issues"] if i["code"] == "TOTAL_MISMATCH"]


def test_search_requires_query(client):
    assert client.get("/api/search/").status_code == 400
