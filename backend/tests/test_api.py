import uuid
import fitz

from app.pipeline.processor import process_document_sync


def _build_invoice_pdf(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text, fontsize=12)
    data = doc.tobytes()
    doc.close()
    return data


def test_api_auth_and_full_flow(client, test_db):
    # Unauthenticated request rejected
    res_unauth = client.get("/api/v1/documents")
    assert res_unauth.status_code == 401

    headers = {"X-API-Key": "test-key"}

    # Health check
    assert client.get("/api/v1/health").status_code == 200

    # Bad file rejected
    res_bad = client.post(
        "/api/v1/documents/upload",
        headers=headers,
        files={"files": ("bad.exe", b"\x00\x01\x02\x03", "application/octet-stream")},
    )
    assert res_bad.status_code == 400

    # Upload valid PDF
    pdf_bytes = _build_invoice_pdf(
        "Acme Logistics Ltd\n"
        "Invoice No: INV-2026-501\n"
        "Date: 2026-11-15\n"
        "Subtotal: 100.00\n"
        "Tax: 10.00\n"
        "Total: 110.00 USD\n"
    )
    res_up = client.post(
        "/api/v1/documents/upload",
        headers=headers,
        files={"files": ("invoice_501.pdf", pdf_bytes, "application/pdf")},
    )
    assert res_up.status_code == 202
    doc_id = res_up.json()["documents"][0]["document_id"]

    # Run synchronous processor (simulating worker)
    process_document_sync(test_db, uuid.UUID(doc_id))

    # Fetch result
    res_detail = client.get(f"/api/v1/documents/{doc_id}/result", headers=headers)
    assert res_detail.status_code == 200
    body = res_detail.json()
    assert len(body["invoices"]) == 1
    inv = body["invoices"][0]
    assert inv["invoice_number"] == "INV-2026-501"

    # Patch invoice (manual correction)
    inv_id = inv["id"]
    res_patch = client.patch(
        f"/api/v1/invoices/{inv_id}",
        headers=headers,
        json={"supplier_name": "Acme Logistics Limited"},
    )
    assert res_patch.status_code == 200
    assert len(res_patch.json()["corrections"]) == 1

    # Approve invoice
    res_app = client.post(f"/api/v1/invoices/{inv_id}/approve", headers=headers)
    assert res_app.status_code == 200
    assert res_app.json()["review_status"] == "approved"

    # Search (keyword & semantic)
    res_kw = client.get("/api/v1/search?q=INV-2026-501&mode=keyword", headers=headers)
    assert res_kw.status_code == 200
    assert len(res_kw.json()["hits"]) >= 1

    res_sem = client.get("/api/v1/search?q=Acme+Logistics&mode=semantic", headers=headers)
    assert res_sem.status_code == 200
    assert len(res_sem.json()["hits"]) >= 1

    # Metrics
    res_metrics = client.get("/api/v1/metrics", headers=headers)
    assert res_metrics.status_code == 200
    assert res_metrics.json()["total_documents"] == 1
