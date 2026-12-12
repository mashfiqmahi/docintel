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

print("Created:", sorted(os.listdir(d)))
