from io import BytesIO
import fitz
import pandas as pd
from PIL import Image, ImageDraw
import pytest

from app.pipeline.detect import UnsupportedFileError, detect_file_type
from app.pipeline.pdf import PDFProcessingError, extract_pdf_pages
from app.pipeline.splitter import split_pages_into_invoices
from app.pipeline.spreadsheet import parse_spreadsheet, rows_to_invoice_dicts


def _make_pdf_bytes(texts: list[str]) -> bytes:
    doc = fitz.open()
    for t in texts:
        page = doc.new_page()
        page.insert_text((72, 72), t, fontsize=12)
    buf = doc.tobytes()
    doc.close()
    return buf


def test_detect_file_types():
    pdf_bytes = _make_pdf_bytes(["Hello Invoice 123456789012345678901234567890"])
    assert detect_file_type(pdf_bytes, "inv.pdf") == "pdf"

    img = Image.new("RGB", (100, 50), color="white")
    png_buf = BytesIO()
    img.save(png_buf, format="PNG")
    assert detect_file_type(png_buf.getvalue(), "receipt.png") == "image"

    csv_bytes = b"invoice_number,supplier,total\nINV-1,Acme,100.00\n"
    assert detect_file_type(csv_bytes, "data.csv") == "csv"

    with pytest.raises(UnsupportedFileError):
        detect_file_type(b"", "empty.pdf")

    with pytest.raises(UnsupportedFileError):
        detect_file_type(b"\x00\x01\x02\x03\x04", "malware.exe")


def test_pdf_digital_extraction_and_corrupt():
    pdf_bytes = _make_pdf_bytes(
        [
            "Acme Corp\nInvoice No: INV-1001\nDate: 2026-10-01\nTotal: 150.00 USD",
            "Page 1 of 1\nInvoice No: INV-1002\nBeta Ltd\nTotal: 250.00 USD",
        ]
    )
    pages = extract_pdf_pages(pdf_bytes)
    assert len(pages) == 2
    assert pages[0].method == "digital"
    assert "INV-1001" in pages[0].text

    groups = split_pages_into_invoices(pages)
    assert len(groups) == 2
    assert groups[0].page_start == 1
    assert groups[1].page_start == 2

    with pytest.raises(PDFProcessingError):
        extract_pdf_pages(b"%PDF-1.4\ncorrupted-garbage")


def test_spreadsheet_xlsx_and_csv():
    # CSV with semicolon delimiter and title row
    csv_data = (
        "Monthly Report\n"
        "Inv No;Vendor;Date;Total;Currency\n"
        "INV-10;Acme Corp;2026-11-01;120.50;USD\n"
        "INV-11;Beta LLC;2026-11-02;200.00;EUR\n"
    ).encode("utf-8")
    sheets = parse_spreadsheet(csv_data, "csv")
    assert len(sheets) == 1
    assert "invoice_number" in sheets[0].headers
    assert "supplier_name" in sheets[0].headers
    invs = rows_to_invoice_dicts(sheets[0].rows)
    assert len(invs) == 2
    assert invs[0]["invoice_number"] == "INV-10"

    # XLSX multi-sheet
    xlsx_buf = BytesIO()
    with pd.ExcelWriter(xlsx_buf, engine="openpyxl") as writer:
        pd.DataFrame(
            [{"Invoice #": "INV-20", "Supplier": "Gamma Inc", "Total": 300}]
        ).to_excel(writer, sheet_name="Summary", index=False)
        pd.DataFrame(
            [
                {"Invoice #": "INV-20", "Description": "Widget", "Qty": 2, "Unit Price": 150, "Line Total": 300}
            ]
        ).to_excel(writer, sheet_name="Lines", index=False)

    xlsx_sheets = parse_spreadsheet(xlsx_buf.getvalue(), "xlsx")
    assert len(xlsx_sheets) == 2
    line_invs = rows_to_invoice_dicts(xlsx_sheets[1].rows)
    assert len(line_invs) == 1
    assert len(line_invs[0]["line_items"]) == 1
