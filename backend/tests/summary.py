from documents.models import Document


def g(r, k):
    return (r.data.get(k) or {}).get("value")


for d in Document.objects.exclude(kind="spreadsheet").order_by("filename"):
    print(f"{d.filename:26} {d.status:13} {d.error_code} {d.error_message[:60]}")
    for r in d.results.all()[:5]:
        print("   ", [g(r, k) for k in ("invoice_number", "invoice_date", "supplier_name", "total", "currency")],
              r.overall_confidence, r.review_reasons, r.error[:80])
