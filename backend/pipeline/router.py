import os
import magic

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

def detect_kind(head: bytes, filename: str):
    """Return (mime, kind) where kind is pdf|image|spreadsheet, or None if unsupported."""
    mime = magic.from_buffer(head, mime=True)
    ext = os.path.splitext(filename)[1].lower()
    if mime == "application/pdf":
        return mime, "pdf"
    if mime in ("image/jpeg", "image/png", "image/tiff"):
        return mime, "image"
    if ext == ".xlsx" and mime in (XLSX, "application/zip", "application/octet-stream"):
        return XLSX, "spreadsheet"
    if ext == ".xls" and mime in ("application/vnd.ms-excel", "application/CDFV2", "application/x-ole-storage"):
        return "application/vnd.ms-excel", "spreadsheet"
    if ext == ".csv" and (mime.startswith("text/") or "csv" in mime):
        return "text/csv", "spreadsheet"
    return mime, None
