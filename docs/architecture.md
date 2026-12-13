# System Architecture

```mermaid
flowchart TD
  UI["Next.js Frontend (TypeScript + Tailwind)"] -->|REST + X-API-Key| API["FastAPI Backend (/api/v1)"]
  API --> DB[("PostgreSQL + pgvector + pg_trgm")]
  API --> REDIS[("Redis Queue & Progress")]
  REDIS --> WORKER["Celery Workers (ocr / llm queues)"]
  WORKER --> DB
  WORKER --> STORAGE[("File Storage Volume")]
  WORKER --> PDF["PyMuPDF + pikepdf"]
  WORKER --> OCR["OpenCV + Tesseract OCR"]
  WORKER --> SHEET["pandas + openpyxl / xlrd / csv"]
  WORKER --> LLM["Gemini API (Structured JSON + Embeddings)"]
```

## Processing Flow
1. **Upload**: Magic-byte validation, SHA-256 hashing, `documents` row creation (`queued`), Celery task enqueue.
2. **Text Extraction**: Per-page digital PDF extraction via PyMuPDF; pages with fewer than 30 characters are rendered and OCR'd via OpenCV + Tesseract. Spreadsheets parse all sheets and normalize headers.
3. **Splitting & Extraction**: Multi-invoice PDFs are split at invoice boundaries; structured JSON extraction runs with Pydantic validation, retry on parse error, verbatim evidence check, and regex backup.
4. **Validation**: 12 rules using `Decimal` arithmetic (`MISSING_FIELD`, `BAD_NUMBER`, `BAD_DATE`, `LINE_SUM_MISMATCH`, `LINE_MATH`, `TOTAL_MISMATCH`, `TAX_RATE_ODD`, `DUP_EXACT`, `DUP_INVOICE`, `DUP_FUZZY`, `LOW_CONFIDENCE`, `CURRENCY_MISSING`).
5. **Indexing**: Overlapping text chunks embedded into 768-dim vectors for pgvector HNSW search, plus PostgreSQL `tsvector` for full-text search and Reciprocal Rank Fusion (RRF) for hybrid search.
