# DocIntel AI — Document Intelligence System

An end-to-end AI-powered document intelligence platform for uploading invoices, receipts, scans, images, and spreadsheets, extracting structured data, validating financial math and duplicates, cross-checking documents, and searching everything via an API and Next.js web app.

## Key Design Decisions

- **Unified Python Backend (FastAPI + Celery)**: OCR (`pytesseract`, `opencv`), PDF parsing (`PyMuPDF`, `pikepdf`), spreadsheets (`pandas`, `openpyxl`, `xlrd`), and LLM calls (`google-genai`) all live in Python. Keeping the API and workers in one language avoids a network hop between Node and Python workers and keeps deployment simple.
- **PostgreSQL + pgvector + pg_trgm**: One database handles relational metadata, JSONB extraction payloads, full-text search (`tsvector`), fuzzy supplier matching (`pg_trgm`), and vector similarity search (`pgvector` HNSW).
- **Anti-Hallucination Extraction**: Strict JSON schema (`temperature=0`), Pydantic retry on parse errors, verbatim `evidence` verification against source text, and deterministic regex backup extractors.
- **Decimal Money Math**: All financial validation rules use `decimal.Decimal` (never floating point).

## Quick Start (Docker Compose)

1. Copy environment variables:
   ```bash
   cp .env.example .env
   # Optionally add GEMINI_API_KEY in .env (offline regex/hash fallback works without it)
   ```

2. Start all services:
   ```bash
   docker compose up --build
   ```

3. Access the services:
   - **Web App**: http://localhost:3000
   - **API Docs (OpenAPI)**: http://localhost:8000/docs
   - **Health Check**: http://localhost:8000/api/v1/health

## Running Tests & Evaluation Locally

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
PYTHONPATH=. .venv/bin/pytest -v
```

Run the synthetic evaluation benchmark:
```bash
backend/.venv/bin/python evaluation/generate_synthetic.py
backend/.venv/bin/python evaluation/evaluate.py
```

## Documentation

- [Architecture Diagram](docs/architecture.md)
- [Database Schema](docs/schema.md)
- [AI Prompts & Safeguards](docs/ai_prompts.md)
- [Evaluation Report](evaluation/EVALUATION_REPORT.md)
- [AI Assistance Disclosure](docs/AI_DISCLOSURE.md)
