from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import json
import logging
import re
import time
from typing import Any, Callable

from pydantic import BaseModel, Field, ValidationError as PydanticValidationError

logger = logging.getLogger(__name__)

# Simple in-memory content-hash cache to avoid redundant LLM calls
_EXTRACTION_CACHE: dict[str, dict[str, Any]] = {}


class ExtractedLineItem(BaseModel):
    description: str | None = None
    quantity: float | None = None
    unit_price: float | None = None
    line_total: float | None = None


class ExtractedInvoiceSchema(BaseModel):
    invoice_number: str | None = None
    invoice_date: str | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    subtotal: float | None = None
    tax: float | None = None
    total: float | None = None
    currency: str | None = None
    line_items: list[ExtractedLineItem] = Field(default_factory=list)
    field_confidence: dict[str, float] = Field(default_factory=dict)
    evidence: dict[str, str] = Field(default_factory=dict)


EXTRACTION_PROMPT = """You are an invoice and receipt data extraction system.
Extract structured fields from the document text below and return ONLY valid JSON matching the schema.

Rules:
1. Return ONLY values that explicitly appear in the source text. If a value is missing or unclear, return null.
2. NEVER calculate, infer, or guess a missing value.
3. For each extracted top-level field, include a short verbatim `evidence` snippet copied from the source text.
4. Format `invoice_date` as ISO YYYY-MM-DD when possible.
5. Format numbers (`subtotal`, `tax`, `total`, `quantity`, `unit_price`, `line_total`) as plain numbers without currency symbols or commas.
6. Format `currency` as an ISO 4217 code (e.g., USD, EUR, BDT, GBP).
7. Include `field_confidence` with a score between 0.0 and 1.0 for each key field.

Required JSON schema:
{
  "invoice_number": null,
  "invoice_date": null,
  "supplier_name": null,
  "customer_name": null,
  "subtotal": null,
  "tax": null,
  "total": null,
  "currency": null,
  "line_items": [
    {"description": null, "quantity": null, "unit_price": null, "line_total": null}
  ],
  "field_confidence": {"invoice_number": 0.0},
  "evidence": {"invoice_number": "exact snippet from text"}
}

Source text:
"""


def _normalize_for_match(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9.\-]", " ", s.lower())).strip()


def evidence_exists_in_text(evidence: str | None, source_text: str) -> bool:
    """Fuzzy check that an evidence snippet actually appears in the source text."""
    if not evidence or not evidence.strip():
        return False
    ev_norm = _normalize_for_match(evidence)
    src_norm = _normalize_for_match(source_text)
    if not ev_norm:
        return False
    if ev_norm in src_norm:
        return True
    # Token overlap fallback (>= 75% of evidence tokens appear in source)
    ev_tokens = ev_norm.split()
    if not ev_tokens:
        return False
    src_tokens = set(src_norm.split())
    matched = sum(1 for t in ev_tokens if t in src_tokens)
    return (matched / len(ev_tokens)) >= 0.75


def regex_backup_extract(text: str) -> dict[str, Any]:
    """Deterministic regex extractor used as backup and cross-check against LLM output."""
    result: dict[str, Any] = {}

    inv_match = re.search(
        r"(?:invoice|inv|bill|receipt)\s*(?:no\.?|number|#)?\s*[:\-]?\s*([A-Z]{0,5}[\-]?\d[\w\-/]{2,24})",
        text,
        re.IGNORECASE,
    )
    if inv_match:
        result["invoice_number"] = inv_match.group(1).strip()

    # ISO or DD/MM/YYYY or Month DD, YYYY
    date_match = re.search(
        r"(?:date|dated|issued)\s*[:\-]?\s*(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
        text,
        re.IGNORECASE,
    )
    if not date_match:
        date_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    if date_match:
        result["invoice_date"] = _parse_date_str(date_match.group(1))

    # Currency
    curr_match = re.search(r"\b(USD|EUR|GBP|BDT|CAD|AUD|INR)\b", text)
    if curr_match:
        result["currency"] = curr_match.group(1)
    elif "$" in text:
        result["currency"] = "USD"
    elif "€" in text:
        result["currency"] = "EUR"
    elif "£" in text:
        result["currency"] = "GBP"
    elif "৳" in text:
        result["currency"] = "BDT"

    # Amounts
    for key, pat in [
        ("subtotal", r"\bsub[\s\-]?total\s*[:\-]?\s*[$€£৳]?\s*([\d,]+\.\d{2})"),
        ("tax", r"\b(?:tax|vat|gst)\s*(?:\(\d+%\))?\s*[:\-]?\s*[$€£৳]?\s*([\d,]+\.\d{2})"),
        ("total", r"\b(?:grand\s+total|total\s+due|amount\s+due|total)\s*[:\-]?\s*[$€£৳]?\s*([\d,]+\.\d{2})"),
    ]:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            try:
                result[key] = float(m.group(1).replace(",", ""))
            except ValueError:
                pass

    # Supplier heuristic: first non-empty line if it looks like a company name
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for ln in lines[:5]:
        if not re.search(r"^(invoice|tax invoice|receipt|page|bill to|date)", ln, re.IGNORECASE):
            if 3 <= len(ln) <= 80:
                result["supplier_name"] = ln
                break

    return result


def _parse_date_str(raw: str | None) -> str | None:
    if not raw:
        return None
    raw = raw.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            from datetime import datetime

            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _call_gemini(prompt: str, api_key: str, model: str) -> tuple[str, dict[str, int]]:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.0,
            response_mime_type="application/json",
        ),
    )
    usage = {}
    if getattr(response, "usage_metadata", None):
        usage = {
            "prompt_tokens": getattr(response.usage_metadata, "prompt_token_count", 0) or 0,
            "completion_tokens": getattr(response.usage_metadata, "candidates_token_count", 0) or 0,
        }
    return response.text or "{}", usage


def extract_invoice_fields(
    text: str,
    api_key: str = "",
    model: str = "gemini-2.5-flash",
    llm_enabled: bool = True,
    max_retries: int = 3,
    llm_callable: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    """
    Extract structured invoice fields using LLM (with Pydantic validation + retry,
    evidence verification, regex backup cross-check, and content-hash caching).
    Falls back cleanly to regex extraction if no API key is configured.
    """
    content_hash = hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()
    if content_hash in _EXTRACTION_CACHE:
        cached = dict(_EXTRACTION_CACHE[content_hash])
        cached["cached"] = True
        return cached

    regex_data = regex_backup_extract(text)
    usage: dict[str, int] = {"prompt_tokens": 0, "completion_tokens": 0}

    use_llm = llm_callable is not None or (llm_enabled and bool(api_key))
    parsed: ExtractedInvoiceSchema | None = None

    if use_llm:
        prompt = EXTRACTION_PROMPT + text[:12000]
        last_error = ""
        for attempt in range(max_retries):
            try:
                if llm_callable is not None:
                    raw_json_str = llm_callable(
                        prompt if not last_error else f"{prompt}\n\nPrevious JSON error: {last_error}"
                    )
                else:
                    raw_json_str, call_usage = _call_gemini(
                        prompt if not last_error else f"{prompt}\n\nPrevious JSON error: {last_error}",
                        api_key=api_key,
                        model=model,
                    )
                    usage["prompt_tokens"] += call_usage.get("prompt_tokens", 0)
                    usage["completion_tokens"] += call_usage.get("completion_tokens", 0)

                cleaned = raw_json_str.strip()
                if cleaned.startswith("```"):
                    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.DOTALL)
                data = json.loads(cleaned)
                parsed = ExtractedInvoiceSchema.model_validate(data)
                break
            except (json.JSONDecodeError, PydanticValidationError) as exc:
                last_error = str(exc)
                logger.warning("LLM output parse error on attempt %d: %s", attempt + 1, last_error)
            except Exception as exc:
                last_error = str(exc)
                logger.warning("LLM call error on attempt %d: %s", attempt + 1, last_error)
                if attempt < max_retries - 1:
                    time.sleep(min(2 ** attempt, 8))

    if parsed is None:
        # Regex-only fallback
        output = {
            "invoice_number": regex_data.get("invoice_number"),
            "invoice_date": regex_data.get("invoice_date"),
            "supplier_name": regex_data.get("supplier_name"),
            "customer_name": None,
            "subtotal": regex_data.get("subtotal"),
            "tax": regex_data.get("tax"),
            "total": regex_data.get("total"),
            "currency": regex_data.get("currency"),
            "line_items": [],
            "field_confidence": {
                k: 0.72 for k in ("invoice_number", "invoice_date", "supplier_name", "total") if regex_data.get(k) is not None
            },
            "evidence": {},
            "usage": usage,
            "method": "regex_fallback",
        }
        _EXTRACTION_CACHE[content_hash] = output
        return output

    result = parsed.model_dump()
    confidences: dict[str, float] = dict(result.get("field_confidence") or {})
    evidences: dict[str, str] = dict(result.get("evidence") or {})

    # Safety layer 2: Evidence verification (prevents hallucinated values)
    for field_name in ("invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total"):
        val = result.get(field_name)
        if val is None:
            continue
        ev = evidences.get(field_name)
        if ev is not None and not evidence_exists_in_text(ev, text):
            # Hallucinated evidence: null out field and drop confidence
            result[field_name] = None
            confidences[field_name] = 0.0
        elif ev is None:
            # No evidence snippet provided; verify value itself appears in text
            val_str = str(val)
            if not evidence_exists_in_text(val_str, text):
                result[field_name] = None
                confidences[field_name] = 0.0

    # Safety layer 3: Regex cross-check
    for field_name in ("invoice_number", "total"):
        llm_val = result.get(field_name)
        rx_val = regex_data.get(field_name)
        if llm_val is not None and rx_val is not None:
            if field_name == "total":
                try:
                    if abs(Decimal(str(llm_val)) - Decimal(str(rx_val))) > Decimal("0.05"):
                        confidences[field_name] = min(confidences.get(field_name, 0.8), 0.55)
                except InvalidOperation:
                    pass
            elif str(llm_val).strip().lower() != str(rx_val).strip().lower():
                confidences[field_name] = min(confidences.get(field_name, 0.8), 0.55)

    result["field_confidence"] = confidences
    result["usage"] = usage
    result["method"] = "llm"
    _EXTRACTION_CACHE[content_hash] = result
    return result
