from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any

from app.pipeline.validator import to_decimal


def _sim(a: str | None, b: str | None) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a.strip().lower(), b.strip().lower()).ratio()


def _compare_invoice_pair(left: dict[str, Any], right: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    diffs: dict[str, Any] = {}

    for amt_field in ("subtotal", "tax", "total"):
        l_val = to_decimal(left.get(amt_field))
        r_val = to_decimal(right.get(amt_field))
        if l_val is not None and r_val is not None:
            if abs(l_val - r_val) > Decimal("0.01"):
                diffs[amt_field] = {"left": str(l_val), "right": str(r_val)}

    l_date = str(left.get("invoice_date") or "").strip()
    r_date = str(right.get("invoice_date") or "").strip()
    if l_date and r_date and l_date != r_date:
        diffs["invoice_date"] = {"left": l_date, "right": r_date}

    l_sup = str(left.get("supplier_name") or "").strip()
    r_sup = str(right.get("supplier_name") or "").strip()
    if l_sup and r_sup and _sim(l_sup, r_sup) < 0.8:
        diffs["supplier_name"] = {"left": l_sup, "right": r_sup}

    result = "mismatch" if diffs else "match"
    return result, {"differences": diffs}


def run_cross_checks(
    pdf_invoices: list[dict[str, Any]],
    spreadsheet_rows: list[dict[str, Any]],
    mode: str = "pdf_excel",
) -> list[dict[str, Any]]:
    """
    Cross-verify invoices:
    - pdf_excel: match each PDF/image invoice against spreadsheet rows by invoice_number (fuzzy fallback).
    - pdf_pdf: match invoices across different documents by supplier + invoice_number.
    """
    results: list[dict[str, Any]] = []

    if mode == "pdf_excel":
        for left in pdf_invoices:
            left_no = str(left.get("invoice_number") or "").strip()
            best_row = None
            best_score = 0.0
            for row in spreadsheet_rows:
                row_no = str(row.get("invoice_number") or "").strip()
                if not left_no or not row_no:
                    continue
                if left_no.lower() == row_no.lower():
                    best_row = row
                    best_score = 1.0
                    break
                score = _sim(left_no, row_no)
                if score >= 0.85 and score > best_score:
                    best_row = row
                    best_score = score

            if best_row is None:
                results.append(
                    {
                        "type": "pdf_excel",
                        "left_invoice_id": left["id"],
                        "right_ref": {"invoice_number": left_no or None},
                        "result": "not_found",
                        "details": {"reason": "No matching row in spreadsheet"},
                    }
                )
            else:
                res_status, details = _compare_invoice_pair(left, best_row)
                details["match_score"] = round(best_score, 3)
                results.append(
                    {
                        "type": "pdf_excel",
                        "left_invoice_id": left["id"],
                        "right_ref": best_row,
                        "result": res_status,
                        "details": details,
                    }
                )
        return results

    # pdf_pdf
    for i, left in enumerate(pdf_invoices):
        left_no = str(left.get("invoice_number") or "").strip()
        left_doc = str(left.get("document_id"))
        matched_other = None
        for j, right in enumerate(pdf_invoices):
            if i == j or str(right.get("document_id")) == left_doc:
                continue
            right_no = str(right.get("invoice_number") or "").strip()
            if left_no and right_no and left_no.lower() == right_no.lower():
                matched_other = right
                break

        if matched_other is None:
            results.append(
                {
                    "type": "pdf_pdf",
                    "left_invoice_id": left["id"],
                    "right_ref": None,
                    "result": "not_found",
                    "details": {"reason": "No matching invoice in another PDF/image document"},
                }
            )
        else:
            res_status, details = _compare_invoice_pair(left, matched_other)
            results.append(
                {
                    "type": "pdf_pdf",
                    "left_invoice_id": left["id"],
                    "right_ref": {
                        "invoice_id": str(matched_other["id"]),
                        "document_id": str(matched_other["document_id"]),
                        "invoice_number": matched_other.get("invoice_number"),
                    },
                    "result": res_status,
                    "details": details,
                }
            )
    return results
