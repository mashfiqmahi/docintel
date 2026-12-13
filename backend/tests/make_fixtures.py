import os
import fitz  # PyMuPDF
import openpyxl

d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
os.makedirs(d, exist_ok=True)

# 45-page digital PDF
pdf = fitz.open()
for i in range(1, 46):
    pdf.new_page().insert_text(
        (72, 72),
        f"Invoice INV-{1000+i}\nSupplier: Acme Ltd\nTotal: {i*10}.00 USD\n" + "Line item text " * 10)
pdf.save(f"{d}/digital_45p.pdf")

# 3 blank pages = "scanned"
pdf = fitz.open()
for _ in range(3):
    pdf.new_page()
pdf.save(f"{d}/blank_scan.pdf")

# corrupted PDF
open(f"{d}/corrupt.pdf", "wb").write(b"%PDF-1.4\nthis is not a real pdf\x00\x01")

# latin-1 CSV, semicolons, title rows above header
open(f"{d}/ledger.csv", "wb").write(
    "Company Ledger 2026\n\nInvoice No;Supplier;Amount;Date\n"
    "INV-1001;Café Ltd;120,50;2026-01-05\nINV-1002;Acme;300,00;2026-01-07\n".encode("latin-1"))

# 2 sheets: one with a title row, one empty
wb = openpyxl.Workbook()
ws = wb.active
ws.title = "Jan"
ws.append(["Monthly report"])
ws.append(["Invoice No", "Supplier", "Amount"])
ws.append(["INV-1001", "Acme", 120.5])
ws.append(["INV-1002", "Beta", 300])
wb.create_sheet("Empty")
wb.save(f"{d}/multi.xlsx")

# ---- OCR fixtures ----
from PIL import Image, ImageDraw, ImageFont
import random

def invoice_img(w=1400, h=1000, skew=0, noise=0, scale=1.0):
    img = Image.new("RGB", (w, h), "white")
    dr = ImageDraw.Draw(img)
    try:
        f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 34)
    except OSError:
        f = ImageFont.load_default()
    for i, line in enumerate(["INVOICE", "Invoice No: INV-2041", "Date: 2026-03-15",
                              "Supplier: Acme Trading Ltd", "Customer: Beta Corp",
                              "Subtotal: 1000.00", "Tax: 180.00", "Total: 1180.00 USD"]):
        dr.text((80, 80 + i * 90), line, fill="black", font=f)
    if skew:
        img = img.rotate(skew, expand=True, fillcolor="white")
    if noise:
        px = img.load()
        for _ in range(w * h // 40):
            px[random.randrange(img.width), random.randrange(img.height)] = (random.randint(0, 255),) * 3
    if scale != 1.0:
        img = img.resize((int(img.width * scale), int(img.height * scale)))
    return img

invoice_img().save(f"{d}/invoice_clean.png")
invoice_img(skew=4, noise=1).save(f"{d}/invoice_skew_noisy.jpg", quality=40)
invoice_img(scale=0.4).save(f"{d}/invoice_lowres.png")
invoice_img().save(f"{d}/invoice_multi.tiff", save_all=True, append_images=[invoice_img(skew=2)])
open(f"{d}/corrupt.png", "wb").write(b"\x89PNG\r\n\x1a\n" + b"garbage" * 50)
Image.new("RGB", (800, 600), "white").save(f"{d}/blank.png")

# scanned PDF: invoice image embedded as a page
src = fitz.open()
pg = src.new_page(width=595, height=842)
invoice_img().save(f"{d}/_tmp.png")
pg.insert_image(pg.rect, filename=f"{d}/_tmp.png")
src.save(f"{d}/scanned_invoice.pdf")
os.remove(f"{d}/_tmp.png")

print("Created:", sorted(os.listdir(d)))
