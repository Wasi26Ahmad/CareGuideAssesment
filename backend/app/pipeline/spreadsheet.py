import csv
from dataclasses import dataclass
from io import BytesIO, StringIO
import re
from typing import Any

from charset_normalizer import from_bytes
import pandas as pd


class SpreadsheetError(Exception):
    """Raised when a spreadsheet cannot be parsed."""


COLUMN_SYNONYMS: dict[str, str] = {
    "inv no": "invoice_number",
    "inv_no": "invoice_number",
    "invoice no": "invoice_number",
    "invoice #": "invoice_number",
    "invoice_no": "invoice_number",
    "invoice number": "invoice_number",
    "invoice_number": "invoice_number",
    "bill no": "invoice_number",
    "date": "invoice_date",
    "inv date": "invoice_date",
    "invoice date": "invoice_date",
    "invoice_date": "invoice_date",
    "supplier": "supplier_name",
    "vendor": "supplier_name",
    "vendor name": "supplier_name",
    "supplier name": "supplier_name",
    "supplier_name": "supplier_name",
    "customer": "customer_name",
    "customer name": "customer_name",
    "customer_name": "customer_name",
    "client": "customer_name",
    "subtotal": "subtotal",
    "sub total": "subtotal",
    "net amount": "subtotal",
    "tax": "tax",
    "vat": "tax",
    "gst": "tax",
    "tax amount": "tax",
    "total": "total",
    "grand total": "total",
    "total amount": "total",
    "amount": "total",
    "currency": "currency",
    "curr": "currency",
    "description": "description",
    "item": "description",
    "item description": "description",
    "qty": "quantity",
    "quantity": "quantity",
    "unit price": "unit_price",
    "price": "unit_price",
    "rate": "unit_price",
    "line total": "line_total",
    "line_total": "line_total",
}


@dataclass
class ParsedSheet:
    sheet_name: str
    headers: list[str]
    rows: list[dict[str, Any]]
    text_representation: str


def _normalize_col(name: Any) -> str:
    cleaned = re.sub(r"\s+", " ", str(name or "").strip().lower())
    cleaned_no_punct = re.sub(r"[^a-z0-9_# ]", "", cleaned).strip()
    if cleaned in COLUMN_SYNONYMS:
        return COLUMN_SYNONYMS[cleaned]
    if cleaned_no_punct in COLUMN_SYNONYMS:
        return COLUMN_SYNONYMS[cleaned_no_punct]
    return re.sub(r"[^a-z0-9]+", "_", cleaned).strip("_") or "col"


def _detect_header_row(df: pd.DataFrame) -> int:
    """Find first row with mostly non-empty string/text cells."""
    best_idx = 0
    best_score = -1
    max_scan = min(len(df), 15)
    for idx in range(max_scan):
        row = df.iloc[idx]
        non_empty = [v for v in row if pd.notna(v) and str(v).strip() != ""]
        if len(non_empty) < 2:
            continue
        text_cells = sum(1 for v in non_empty if not str(v).replace(".", "", 1).isdigit())
        score = len(non_empty) + text_cells
        if score > best_score:
            best_score = score
            best_idx = idx
    return best_idx


def _dataframe_to_parsed_sheet(df: pd.DataFrame, sheet_name: str) -> ParsedSheet:
    df = df.dropna(how="all").reset_index(drop=True)
    if df.empty:
        return ParsedSheet(sheet_name=sheet_name, headers=[], rows=[], text_representation="")

    header_idx = _detect_header_row(df)
    raw_headers = df.iloc[header_idx].tolist()
    headers = [_normalize_col(h) for h in raw_headers]

    # Deduplicate header names if repeated
    seen: dict[str, int] = {}
    unique_headers: list[str] = []
    for h in headers:
        if h in seen:
            seen[h] += 1
            unique_headers.append(f"{h}_{seen[h]}")
        else:
            seen[h] = 0
            unique_headers.append(h)

    data_df = df.iloc[header_idx + 1 :].copy()
    data_df.columns = unique_headers
    data_df = data_df.dropna(how="all")

    rows: list[dict[str, Any]] = []
    lines: list[str] = [f"Sheet: {sheet_name}", " | ".join(unique_headers)]
    for _, row in data_df.iterrows():
        record: dict[str, Any] = {}
        row_parts: list[str] = []
        for col in unique_headers:
            val = row[col]
            if pd.isna(val):
                record[col] = None
            else:
                s = str(val).strip()
                record[col] = s if s != "" else None
                if s:
                    row_parts.append(f"{col}: {s}")
        if any(v is not None for v in record.values()):
            rows.append(record)
            lines.append(" | ".join(row_parts))

    return ParsedSheet(
        sheet_name=sheet_name,
        headers=unique_headers,
        rows=rows,
        text_representation="\n".join(lines),
    )


def parse_spreadsheet(file_bytes: bytes, file_type: str) -> list[ParsedSheet]:
    """Parse XLSX, XLS, or CSV into normalized sheets and text."""
    try:
        if file_type == "xlsx":
            xls = pd.ExcelFile(BytesIO(file_bytes), engine="openpyxl")
            return [
                _dataframe_to_parsed_sheet(xls.parse(name, header=None), str(name))
                for name in xls.sheet_names
            ]
        if file_type == "xls":
            xls = pd.ExcelFile(BytesIO(file_bytes), engine="xlrd")
            return [
                _dataframe_to_parsed_sheet(xls.parse(name, header=None), str(name))
                for name in xls.sheet_names
            ]
        if file_type == "csv":
            detected = from_bytes(file_bytes).best()
            text = str(detected) if detected is not None else file_bytes.decode("utf-8", errors="replace")
            sample_lines = [ln for ln in text.splitlines()[:15] if any(d in ln for d in (",", ";", "\t", "|"))]
            sample = "\n".join(sample_lines) if sample_lines else text[:4096]
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
                delimiter = dialect.delimiter
            except csv.Error:
                delimiter = ","
            reader = csv.reader(StringIO(text), delimiter=delimiter)
            all_rows = list(reader)
            df = pd.DataFrame(all_rows)
            return [_dataframe_to_parsed_sheet(df, "csv")]
    except Exception as exc:
        raise SpreadsheetError(f"Failed to parse {file_type}: {exc}") from exc

    raise SpreadsheetError(f"Unsupported spreadsheet type: {file_type}")


def rows_to_invoice_dicts(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Convert normalized spreadsheet rows into invoice dicts.
    Supports both one-invoice-per-row and multi-row line-items grouped by invoice_number.
    """
    if not rows:
        return []

    has_line_fields = any("description" in r or "quantity" in r or "unit_price" in r for r in rows)
    has_inv_num = any(r.get("invoice_number") for r in rows)

    if has_line_fields and has_inv_num:
        grouped: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            key = str(r.get("invoice_number") or "UNKNOWN")
            grouped.setdefault(key, []).append(r)

        invoices: list[dict[str, Any]] = []
        for inv_no, group in grouped.items():
            first = group[0]
            line_items = []
            for idx, item in enumerate(group, start=1):
                if item.get("description") or item.get("line_total") or item.get("unit_price"):
                    line_items.append(
                        {
                            "line_no": idx,
                            "description": item.get("description"),
                            "quantity": item.get("quantity"),
                            "unit_price": item.get("unit_price"),
                            "line_total": item.get("line_total") or item.get("total"),
                        }
                    )
            invoices.append(
                {
                    "invoice_number": None if inv_no == "UNKNOWN" else inv_no,
                    "invoice_date": first.get("invoice_date"),
                    "supplier_name": first.get("supplier_name"),
                    "customer_name": first.get("customer_name"),
                    "subtotal": first.get("subtotal"),
                    "tax": first.get("tax"),
                    "total": first.get("total"),
                    "currency": first.get("currency"),
                    "line_items": line_items,
                }
            )
        return invoices

    # One invoice per row
    invoices = []
    for r in rows:
        invoices.append(
            {
                "invoice_number": r.get("invoice_number"),
                "invoice_date": r.get("invoice_date"),
                "supplier_name": r.get("supplier_name"),
                "customer_name": r.get("customer_name"),
                "subtotal": r.get("subtotal"),
                "tax": r.get("tax"),
                "total": r.get("total"),
                "currency": r.get("currency"),
                "line_items": [],
            }
        )
    return invoices
