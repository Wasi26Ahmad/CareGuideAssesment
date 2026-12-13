from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from typing import Any


@dataclass
class ValidationIssue:
    rule_code: str
    severity: str  # error | warning
    field: str | None
    message: str


def to_decimal(val: Any) -> Decimal | None:
    if val is None or val == "":
        return None
    if isinstance(val, Decimal):
        return val
    try:
        return Decimal(str(val).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None


def _within_tolerance(a: Decimal, b: Decimal, abs_tol: Decimal = Decimal("0.01"), pct_tol: Decimal = Decimal("0.005")) -> bool:
    diff = abs(a - b)
    if diff <= abs_tol:
        return True
    denom = max(abs(a), abs(b), Decimal("1"))
    return (diff / denom) <= pct_tol


def _fuzzy_ratio(a: str | None, b: str | None) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a.strip().lower(), b.strip().lower()).ratio()


def validate_invoice(
    invoice_data: dict[str, Any],
    line_items: list[dict[str, Any]] | None = None,
    ocr_confidence: float | None = None,
    existing_exact_hash_match: bool = False,
    existing_invoices: list[dict[str, Any]] | None = None,
    today: date | None = None,
    confidence_threshold: float = 0.7,
) -> tuple[list[ValidationIssue], bool]:
    """
    Validate extracted invoice fields and line items using Decimal math.
    Returns (issues, needs_review).
    """
    issues: list[ValidationIssue] = []
    items = line_items or []
    ref_today = today or date.today()

    # 1. MISSING_FIELD
    for req_field in ("invoice_number", "invoice_date", "supplier_name", "total"):
        val = invoice_data.get(req_field)
        if val is None or (isinstance(val, str) and not val.strip()):
            issues.append(
                ValidationIssue(
                    rule_code="MISSING_FIELD",
                    severity="error",
                    field=req_field,
                    message=f"Required field '{req_field}' is missing",
                )
            )

    # 2. BAD_NUMBER
    subtotal = to_decimal(invoice_data.get("subtotal"))
    tax = to_decimal(invoice_data.get("tax"))
    total = to_decimal(invoice_data.get("total"))
    max_magnitude = Decimal("1000000000")

    for num_field, raw_val, dec_val in (
        ("subtotal", invoice_data.get("subtotal"), subtotal),
        ("tax", invoice_data.get("tax"), tax),
        ("total", invoice_data.get("total"), total),
    ):
        if raw_val is not None and raw_val != "":
            if dec_val is None:
                issues.append(
                    ValidationIssue(
                        rule_code="BAD_NUMBER",
                        severity="error",
                        field=num_field,
                        message=f"Field '{num_field}' is not a valid number: {raw_val}",
                    )
                )
            elif dec_val < 0 or dec_val > max_magnitude:
                issues.append(
                    ValidationIssue(
                        rule_code="BAD_NUMBER",
                        severity="error",
                        field=num_field,
                        message=f"Field '{num_field}' has invalid magnitude: {dec_val}",
                    )
                )

    # 3. BAD_DATE
    raw_date = invoice_data.get("invoice_date")
    parsed_date: date | None = None
    if raw_date is not None and raw_date != "":
        if isinstance(raw_date, date):
            parsed_date = raw_date
        else:
            try:
                parsed_date = date.fromisoformat(str(raw_date).strip())
            except ValueError:
                issues.append(
                    ValidationIssue(
                        rule_code="BAD_DATE",
                        severity="warning",
                        field="invoice_date",
                        message=f"Unparseable invoice date: {raw_date}",
                    )
                )
        if parsed_date is not None:
            if parsed_date > ref_today + timedelta(days=1):
                issues.append(
                    ValidationIssue(
                        rule_code="BAD_DATE",
                        severity="warning",
                        field="invoice_date",
                        message=f"Invoice date {parsed_date.isoformat()} is in the future",
                    )
                )
            elif parsed_date < ref_today - timedelta(days=365 * 10):
                issues.append(
                    ValidationIssue(
                        rule_code="BAD_DATE",
                        severity="warning",
                        field="invoice_date",
                        message=f"Invoice date {parsed_date.isoformat()} is older than 10 years",
                    )
                )

    # 4 & 5. LINE_MATH and LINE_SUM_MISMATCH
    line_totals: list[Decimal] = []
    for idx, item in enumerate(items, start=1):
        qty = to_decimal(item.get("quantity"))
        unit_price = to_decimal(item.get("unit_price"))
        line_total = to_decimal(item.get("line_total"))
        if line_total is not None:
            if line_total < 0:
                issues.append(
                    ValidationIssue(
                        rule_code="BAD_NUMBER",
                        severity="error",
                        field=f"line_items[{idx}].line_total",
                        message=f"Line {idx} total cannot be negative",
                    )
                )
            line_totals.append(line_total)
        if qty is not None and unit_price is not None and line_total is not None:
            expected_line = qty * unit_price
            if not _within_tolerance(expected_line, line_total):
                issues.append(
                    ValidationIssue(
                        rule_code="LINE_MATH",
                        severity="warning",
                        field=f"line_items[{idx}].line_total",
                        message=f"Line {idx}: {qty} * {unit_price} = {expected_line:.2f} differs from {line_total:.2f}",
                    )
                )

    if line_totals and subtotal is not None:
        line_sum = sum(line_totals, Decimal("0"))
        if not _within_tolerance(line_sum, subtotal):
            issues.append(
                ValidationIssue(
                    rule_code="LINE_SUM_MISMATCH",
                    severity="error",
                    field="subtotal",
                    message=f"Sum of line totals ({line_sum:.2f}) differs from subtotal ({subtotal:.2f})",
                )
            )

    # 6. TOTAL_MISMATCH
    if subtotal is not None and total is not None:
        effective_tax = tax if tax is not None else Decimal("0")
        expected_total = subtotal + effective_tax
        if not _within_tolerance(expected_total, total):
            issues.append(
                ValidationIssue(
                    rule_code="TOTAL_MISMATCH",
                    severity="error",
                    field="total",
                    message=f"subtotal ({subtotal:.2f}) + tax ({effective_tax:.2f}) = {expected_total:.2f} differs from total ({total:.2f})",
                )
            )

    # 7. TAX_RATE_ODD
    if subtotal is not None and tax is not None and subtotal > Decimal("0") and tax >= Decimal("0"):
        rate = tax / subtotal
        if rate > Decimal("0.35"):
            issues.append(
                ValidationIssue(
                    rule_code="TAX_RATE_ODD",
                    severity="warning",
                    field="tax",
                    message=f"Effective tax rate {rate * 100:.1f}% is unusually high (> 35%)",
                )
            )

    # 8. DUP_EXACT
    if existing_exact_hash_match:
        issues.append(
            ValidationIssue(
                rule_code="DUP_EXACT",
                severity="warning",
                field=None,
                message="Exact same file hash was already uploaded",
            )
        )

    # 9 & 10. DUP_INVOICE and DUP_FUZZY
    inv_no = str(invoice_data.get("invoice_number") or "").strip()
    supplier = str(invoice_data.get("supplier_name") or "").strip()
    if inv_no and supplier and existing_invoices:
        for other in existing_invoices:
            other_no = str(other.get("invoice_number") or "").strip()
            other_sup = str(other.get("supplier_name") or "").strip()
            if not other_no or not other_sup:
                continue
            if inv_no.lower() == other_no.lower() and supplier.lower() == other_sup.lower():
                issues.append(
                    ValidationIssue(
                        rule_code="DUP_INVOICE",
                        severity="error",
                        field="invoice_number",
                        message=f"Duplicate invoice {inv_no} from supplier '{supplier}' already exists",
                    )
                )
                break
            sup_sim = _fuzzy_ratio(supplier, other_sup)
            no_sim = _fuzzy_ratio(inv_no, other_no)
            if sup_sim >= 0.85 and no_sim >= 0.85:
                issues.append(
                    ValidationIssue(
                        rule_code="DUP_FUZZY",
                        severity="warning",
                        field="invoice_number",
                        message=f"Possible duplicate of invoice {other_no} from '{other_sup}'",
                    )
                )
                break

    # 11. LOW_CONFIDENCE
    field_conf = invoice_data.get("field_confidence") or {}
    low_fields = [
        k for k in ("invoice_number", "invoice_date", "supplier_name", "total")
        if k in field_conf and float(field_conf[k]) < confidence_threshold
    ]
    if low_fields or (ocr_confidence is not None and ocr_confidence < confidence_threshold):
        issues.append(
            ValidationIssue(
                rule_code="LOW_CONFIDENCE",
                severity="warning",
                field=low_fields[0] if low_fields else None,
                message=(
                    f"Low confidence detected (fields={low_fields}, ocr_confidence={ocr_confidence})"
                ),
            )
        )

    # 12. CURRENCY_MISSING
    currency = invoice_data.get("currency")
    if not currency or not str(currency).strip():
        issues.append(
            ValidationIssue(
                rule_code="CURRENCY_MISSING",
                severity="warning",
                field="currency",
                message="No currency detected",
            )
        )

    error_count = sum(1 for i in issues if i.severity == "error")
    warning_count = sum(1 for i in issues if i.severity == "warning")
    needs_review = error_count > 0 or warning_count >= 2
    return issues, needs_review
