"""
Generate a synthetic labeled dataset of 60 documents for evaluation:
- 25 digital PDFs (clean, varied suppliers/currencies)
- 15 scanned/degraded PNGs (rotated/blurred)
- 10 spreadsheets (XLSX & CSV)
- 5 duplicates
- 5 error-injected / corrupt files (wrong total, missing fields, corrupt PDF)
"""
from io import BytesIO
import json
from pathlib import Path
import random
import fitz
import pandas as pd
from PIL import Image, ImageDraw, ImageFilter

OUT_DIR = Path(__file__).resolve().parent / "dataset"


def make_digital_pdf(path: Path, text: str) -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((60, 60), text, fontsize=11)
    doc.save(path)
    doc.close()


def make_scanned_png(path: Path, text: str, blur: bool = False, rotate: float = 0.0) -> None:
    img = Image.new("RGB", (900, 700), color="white")
    draw = ImageDraw.Draw(img)
    y = 50
    for line in text.splitlines():
        draw.text((50, y), line, fill="black")
        y += 30
    if rotate:
        img = img.rotate(rotate, fillcolor="white")
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(radius=0.8))
    img.save(path, format="PNG")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rng = random.Random(42)
    suppliers = ["Acme Supplies Ltd", "Nova Tech Corp", "Dhaka Logistics", "Apex Office Co", "Beacon Hardware"]
    currencies = ["USD", "EUR", "BDT", "GBP"]

    manifest: list[dict] = []

    # 25 digital PDFs
    for i in range(1, 26):
        inv_no = f"INV-2026-{1000 + i}"
        sup = suppliers[i % len(suppliers)]
        curr = currencies[i % len(currencies)]
        sub = round(100.0 + i * 17.5, 2)
        tax = round(sub * 0.10, 2)
        tot = round(sub + tax, 2)
        dt = f"2026-10-{(i % 28) + 1:02d}"
        text = (
            f"{sup}\n"
            f"Invoice No: {inv_no}\n"
            f"Date: {dt}\n"
            f"Customer: Careguide Inc\n"
            f"Subtotal: {sub:.2f}\n"
            f"Tax: {tax:.2f}\n"
            f"Total: {tot:.2f} {curr}\n"
        )
        fname = f"digital_{i:02d}.pdf"
        make_digital_pdf(OUT_DIR / fname, text)
        manifest.append(
            {
                "filename": fname,
                "category": "digital_pdf",
                "expect_fail": False,
                "expect_needs_review": False,
                "ground_truth": {
                    "invoice_number": inv_no,
                    "invoice_date": dt,
                    "supplier_name": sup,
                    "subtotal": sub,
                    "tax": tax,
                    "total": tot,
                    "currency": curr,
                },
            }
        )

    # 15 scanned PNGs
    for i in range(1, 16):
        inv_no = f"SCN-2026-{2000 + i}"
        sup = suppliers[i % len(suppliers)]
        curr = "USD"
        sub = round(80.0 + i * 12.0, 2)
        tax = round(sub * 0.05, 2)
        tot = round(sub + tax, 2)
        dt = f"2026-11-{(i % 28) + 1:02d}"
        text = (
            f"{sup}\n"
            f"Invoice No: {inv_no}\n"
            f"Date: {dt}\n"
            f"Subtotal: {sub:.2f}\n"
            f"Tax: {tax:.2f}\n"
            f"Total: {tot:.2f} {curr}\n"
        )
        fname = f"scan_{i:02d}.png"
        make_scanned_png(OUT_DIR / fname, text, blur=(i % 3 == 0), rotate=(1.5 if i % 2 == 0 else 0.0))
        manifest.append(
            {
                "filename": fname,
                "category": "scanned_image",
                "expect_fail": False,
                "expect_needs_review": False,
                "ground_truth": {
                    "invoice_number": inv_no,
                    "invoice_date": dt,
                    "supplier_name": sup,
                    "subtotal": sub,
                    "tax": tax,
                    "total": tot,
                    "currency": curr,
                },
            }
        )

    # 10 spreadsheets (5 CSV + 5 XLSX)
    for i in range(1, 6):
        inv_no = f"CSV-2026-{3000 + i}"
        sup = suppliers[i % len(suppliers)]
        tot = round(250.0 + i * 25.0, 2)
        dt = f"2026-09-{10 + i:02d}"
        csv_name = f"sheet_{i:02d}.csv"
        (OUT_DIR / csv_name).write_text(
            f"Inv No,Supplier,Date,Subtotal,Tax,Total,Currency\n"
            f"{inv_no},{sup},{dt},{tot:.2f},0.00,{tot:.2f},USD\n",
            encoding="utf-8",
        )
        manifest.append(
            {
                "filename": csv_name,
                "category": "csv",
                "expect_fail": False,
                "expect_needs_review": False,
                "ground_truth": {
                    "invoice_number": inv_no,
                    "invoice_date": dt,
                    "supplier_name": sup,
                    "total": tot,
                    "currency": "USD",
                },
            }
        )

        xlsx_name = f"sheet_{i:02d}.xlsx"
        df = pd.DataFrame(
            [
                {
                    "Invoice #": f"XLS-2026-{4000 + i}",
                    "Vendor": sup,
                    "Date": dt,
                    "Subtotal": tot,
                    "Tax": 0.0,
                    "Total": tot,
                    "Currency": "EUR",
                }
            ]
        )
        df.to_excel(OUT_DIR / xlsx_name, index=False)
        manifest.append(
            {
                "filename": xlsx_name,
                "category": "xlsx",
                "expect_fail": False,
                "expect_needs_review": False,
                "ground_truth": {
                    "invoice_number": f"XLS-2026-{4000 + i}",
                    "invoice_date": dt,
                    "supplier_name": sup,
                    "total": tot,
                    "currency": "EUR",
                },
            }
        )

    # 5 duplicates (copy of digital_01)
    for i in range(1, 6):
        fname = f"dup_{i:02d}.pdf"
        (OUT_DIR / fname).write_bytes((OUT_DIR / "digital_01.pdf").read_bytes())
        manifest.append(
            {
                "filename": fname,
                "category": "duplicate",
                "expect_fail": False,
                "expect_needs_review": True,
                "ground_truth": manifest[0]["ground_truth"],
            }
        )

    # 5 error-injected / corrupt files
    for i in range(1, 4):
        fname = f"bad_math_{i:02d}.pdf"
        make_digital_pdf(
            OUT_DIR / fname,
            f"Acme Supplies Ltd\nInvoice No: BAD-{i}\nDate: 2026-10-01\nSubtotal: 100.00\nTax: 10.00\nTotal: 999.00 USD\n",
        )
        manifest.append(
            {
                "filename": fname,
                "category": "bad_math",
                "expect_fail": False,
                "expect_needs_review": True,
                "ground_truth": {"invoice_number": f"BAD-{i}", "total": 999.0},
            }
        )

    for i in range(1, 3):
        fname = f"corrupt_{i:02d}.pdf"
        (OUT_DIR / fname).write_bytes(b"%PDF-1.4\nnot-a-valid-pdf-stream")
        manifest.append(
            {
                "filename": fname,
                "category": "corrupt",
                "expect_fail": True,
                "expect_needs_review": False,
                "ground_truth": {},
            }
        )

    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Generated {len(manifest)} evaluation documents in {OUT_DIR}")


if __name__ == "__main__":
    main()
