import os
import fitz
import openpyxl

d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def inv(path, number, sub, tax, total, items):
    pg = fitz.open()
    p = pg.new_page()
    lines = [f"INVOICE", f"Invoice No: {number}", "Date: 2026-03-15", "Supplier: Acme Trading Ltd",
             "Customer: Beta Corp", "Description  Qty  Unit Price  Amount"]
    lines += [f"{n}  {q}  {u}  {a}" for n, q, u, a in items]
    lines += [f"Subtotal: {sub}", f"Tax: {tax}", f"Total: {total} USD"]
    p.insert_text((72, 72), "\n".join(lines))
    pg.save(os.path.join(d, path))


items = [("Widget", 2, "400.00", "800.00"), ("Gadget", 1, "200.00", "200.00")]
inv("inv_good.pdf", "INV-3001", "1000.00", "180.00", "1180.00", items)
inv("inv_bad_total.pdf", "INV-3002", "1000.00", "180.00", "1250.00", items)
inv("inv_bad_line.pdf", "INV-3003", "1000.00", "180.00", "1180.00",
    [("Widget", 2, "400.00", "900.00"), ("Gadget", 1, "200.00", "200.00")])
inv("inv_dup.pdf", "INV-3001", "1000.00", "180.00", "1180.00", items)  # same number as inv_good

wb = openpyxl.Workbook()
ws = wb.active
ws.title = "Ledger"
ws.append(["Invoice No", "Supplier", "Amount", "Date"])
ws.append(["INV-3001", "Acme Trading Ltd", 1180.00, "2026-03-15"])
ws.append(["INV-3002", "Acme Trading Ltd", 1180.00, "2026-03-15"])   # ledger says 1180, invoice says 1250
ws.append(["INV-3003", "Acme Trading Ltd", 1180.00, "2026-03-15"])
wb.save(os.path.join(d, "ledger_step5.xlsx"))
print("ok")
