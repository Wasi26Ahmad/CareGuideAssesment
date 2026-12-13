from datetime import date
import json

from app.pipeline.crosscheck import run_cross_checks
from app.pipeline.extractor import extract_invoice_fields
from app.pipeline.validator import validate_invoice


def test_extractor_evidence_prevents_hallucination():
    source_text = (
        "Acme Supplies Ltd\n"
        "Invoice No: INV-2026-009\n"
        "Date: 2026-11-10\n"
        "Subtotal: 100.00\n"
        "Tax: 10.00\n"
        "Total: 110.00 USD\n"
    )

    def mock_llm(_prompt: str) -> str:
        return json.dumps(
            {
                "invoice_number": "INV-2026-009",
                "invoice_date": "2026-11-10",
                "supplier_name": "Acme Supplies Ltd",
                "customer_name": "Hallucinated Customer Corp",
                "subtotal": 100.0,
                "tax": 10.0,
                "total": 110.0,
                "currency": "USD",
                "line_items": [],
                "field_confidence": {
                    "invoice_number": 0.99,
                    "customer_name": 0.95,
                    "total": 0.98,
                },
                "evidence": {
                    "invoice_number": "Invoice No: INV-2026-009",
                    "customer_name": "Hallucinated Customer Corp",
                    "total": "Total: 110.00 USD",
                },
            }
        )

    res = extract_invoice_fields(source_text, llm_callable=mock_llm)
    assert res["invoice_number"] == "INV-2026-009"
    # Hallucinated customer_name must be nulled out by evidence check
    assert res["customer_name"] is None
    assert res["field_confidence"]["customer_name"] == 0.0


def test_extractor_retries_on_invalid_json():
    source_text = "Unique Vendor Co\nInvoice No: INV-777\nTotal: 50.00 USD\n"
    calls = {"n": 0}

    def flaky_llm(_prompt: str) -> str:
        calls["n"] += 1
        if calls["n"] == 1:
            return "{not valid json"
        return json.dumps(
            {
                "invoice_number": "INV-777",
                "total": 50.0,
                "currency": "USD",
                "evidence": {"invoice_number": "Invoice No: INV-777", "total": "Total: 50.00 USD"},
                "field_confidence": {"invoice_number": 0.9, "total": 0.9},
            }
        )

    res = extract_invoice_fields(source_text, llm_callable=flaky_llm)
    assert calls["n"] == 2
    assert res["invoice_number"] == "INV-777"


def test_validation_rules_and_decimal_math():
    bad_invoice = {
        "invoice_number": "INV-1",
        "invoice_date": "2099-01-01",  # future -> BAD_DATE
        "supplier_name": "Acme Corp",
        "subtotal": "100.00",
        "tax": "50.00",  # 50% -> TAX_RATE_ODD
        "total": "140.00",  # 100+50 != 140 -> TOTAL_MISMATCH
        "currency": None,  # CURRENCY_MISSING
        "field_confidence": {"total": 0.4},  # LOW_CONFIDENCE
    }
    line_items = [
        {"description": "A", "quantity": "2", "unit_price": "40.00", "line_total": "90.00"}  # LINE_MATH & LINE_SUM_MISMATCH
    ]
    issues, needs_review = validate_invoice(
        bad_invoice,
        line_items=line_items,
        existing_exact_hash_match=True,
        existing_invoices=[{"invoice_number": "INV-1", "supplier_name": "Acme Corp"}],
        today=date(2026, 12, 13),
    )
    codes = {i.rule_code for i in issues}
    assert "BAD_DATE" in codes
    assert "TAX_RATE_ODD" in codes
    assert "TOTAL_MISMATCH" in codes
    assert "CURRENCY_MISSING" in codes
    assert "LOW_CONFIDENCE" in codes
    assert "LINE_MATH" in codes
    assert "LINE_SUM_MISMATCH" in codes
    assert "DUP_EXACT" in codes
    assert "DUP_INVOICE" in codes
    assert needs_review is True


def test_cross_check_pdf_excel():
    pdf_invs = [
        {"id": "1", "document_id": "d1", "invoice_number": "INV-100", "total": "200.00", "supplier_name": "Acme"},
        {"id": "2", "document_id": "d2", "invoice_number": "INV-101", "total": "300.00", "supplier_name": "Beta"},
        {"id": "3", "document_id": "d3", "invoice_number": "INV-999", "total": "50.00", "supplier_name": "Gamma"},
    ]
    sheet_rows = [
        {"invoice_number": "INV-100", "total": "200.00", "supplier_name": "Acme"},
        {"invoice_number": "INV-101", "total": "350.00", "supplier_name": "Beta"},
    ]
    results = run_cross_checks(pdf_invs, sheet_rows, mode="pdf_excel")
    by_id = {r["left_invoice_id"]: r for r in results}
    assert by_id["1"]["result"] == "match"
    assert by_id["2"]["result"] == "mismatch"
    assert "total" in by_id["2"]["details"]["differences"]
    assert by_id["3"]["result"] == "not_found"
