# AI Prompts

## Structured Invoice Extraction Prompt

Used in `backend/app/pipeline/extractor.py` with `temperature=0.0` and `response_mime_type="application/json"`:

```text
You are an invoice and receipt data extraction system.
Extract structured fields from the document text below and return ONLY valid JSON matching the schema.

Rules:
1. Return ONLY values that explicitly appear in the source text. If a value is missing or unclear, return null.
2. NEVER calculate, infer, or guess a missing value.
3. For each extracted top-level field, include a short verbatim `evidence` snippet copied from the source text.
4. Format `invoice_date` as ISO YYYY-MM-DD when possible.
5. Format numbers (`subtotal`, `tax`, `total`, `quantity`, `unit_price`, `line_total`) as plain numbers without currency symbols or commas.
6. Format `currency` as an ISO 4217 code (e.g., USD, EUR, BDT, GBP).
7. Include `field_confidence` with a score between 0.0 and 1.0 for each key field.
```

## Safeguards
- **Pydantic validation + retry**: Invalid JSON or schema mismatches trigger a retry with the validation error appended.
- **Evidence verification**: Every extracted field's `evidence` snippet (or value) is fuzzy-matched against the source text; ungrounded values are nulled out with confidence `0.0`.
- **Regex cross-check**: Disagreements between regex backup and LLM output lower confidence so the invoice is routed to manual review.
