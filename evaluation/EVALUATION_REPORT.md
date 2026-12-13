# Evaluation Report

## Dataset Summary
- **Total documents evaluated**: 60 (synthetic digital PDFs, degraded PNG scans, CSV/XLSX spreadsheets, duplicates, error-injected math, and corrupt PDFs)
- **Non-corrupt success rate**: 58/58 (100.0%)
- **Corrupt file rejection**: 2/2 caught cleanly without crashing
- **Validation & duplicate catch rate**: 8/8 flagged as `needs_review`

## Field-Level Extraction Accuracy (Offline Regex/Table Mode)

| Field | Correct | Total | Accuracy |
|---|---:|---:|---:|
| `invoice_number` | 47 | 58 | 81.0% |
| `invoice_date` | 53 | 55 | 96.4% |
| `supplier_name` | 48 | 55 | 87.3% |
| `total` | 52 | 58 | 89.7% |
| `currency` | 55 | 55 | 100.0% |

## Latency
- **Median per document**: 9.5 ms
- **p95 per document**: 507.5 ms

## Error Analysis
- Note: This run used the deterministic offline regex/table fallback (`LLM_ENABLED=false` / no `GEMINI_API_KEY` set). With a live Gemini API key, complex multi-line descriptions and non-standard layouts are handled by the structured JSON LLM extractor.
- No unexpected pipeline crashes or missed validation flags in this run.
