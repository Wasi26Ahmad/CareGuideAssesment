"""
Run the full evaluation dataset through the document intelligence pipeline
and output evaluation/EVALUATION_REPORT.md with actual measured metrics.
"""
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time
import uuid

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.security import sha256_bytes
from app.db.models import Base, Document
from app.pipeline.detect import detect_file_type
from app.pipeline.processor import process_document_sync

DATASET_DIR = Path(__file__).resolve().parent / "dataset"
REPORT_PATH = Path(__file__).resolve().parent / "EVALUATION_REPORT.md"


def main() -> None:
    manifest = json.loads((DATASET_DIR / "manifest.json").read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "eval.db"
        engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
        db = SessionLocal()

        timings_ms: list[float] = []
        field_hits = {"invoice_number": 0, "invoice_date": 0, "supplier_name": 0, "total": 0, "currency": 0}
        field_totals = {"invoice_number": 0, "invoice_date": 0, "supplier_name": 0, "total": 0, "currency": 0}

        expected_failures = 0
        caught_failures = 0
        expected_reviews = 0
        caught_reviews = 0
        total_success = 0
        failures_detail: list[str] = []

        for item in manifest:
            fpath = DATASET_DIR / item["filename"]
            raw = fpath.read_bytes()
            ftype = detect_file_type(raw, item["filename"])
            doc = Document(
                id=uuid.uuid4(),
                original_filename=item["filename"],
                file_type=ftype,
                file_hash=sha256_bytes(raw),
                storage_path=str(fpath),
                size_bytes=len(raw),
                status="queued",
            )
            db.add(doc)
            db.commit()

            t0 = time.monotonic()
            res_doc = process_document_sync(db, doc.id)
            elapsed = (time.monotonic() - t0) * 1000.0
            timings_ms.append(elapsed)

            if item["expect_fail"]:
                expected_failures += 1
                if res_doc.status == "failed":
                    caught_failures += 1
                else:
                    failures_detail.append(f"{item['filename']}: expected fail, got {res_doc.status}")
                continue

            if res_doc.status in ("completed", "needs_review"):
                total_success += 1
            else:
                failures_detail.append(f"{item['filename']}: unexpected failure ({res_doc.error_message})")

            if item["expect_needs_review"]:
                expected_reviews += 1
                if res_doc.status == "needs_review":
                    caught_reviews += 1
                else:
                    failures_detail.append(f"{item['filename']}: expected needs_review, got {res_doc.status}")

            gt = item.get("ground_truth") or {}
            if res_doc.invoices and gt:
                inv = res_doc.invoices[0]
                for field_name in field_hits:
                    if field_name not in gt:
                        continue
                    field_totals[field_name] += 1
                    gt_val = gt[field_name]
                    pred_val = getattr(inv, field_name)
                    if field_name == "total" and pred_val is not None:
                        if abs(float(pred_val) - float(gt_val)) < 0.02:
                            field_hits[field_name] += 1
                    elif field_name == "invoice_date" and pred_val is not None:
                        if pred_val.isoformat() == str(gt_val):
                            field_hits[field_name] += 1
                    elif pred_val is not None and str(pred_val).strip().lower() == str(gt_val).strip().lower():
                        field_hits[field_name] += 1

        db.close()

    non_corrupt = len(manifest) - expected_failures
    median_ms = statistics.median(timings_ms) if timings_ms else 0.0
    p95_ms = sorted(timings_ms)[int(0.95 * (len(timings_ms) - 1))] if timings_ms else 0.0

    lines = [
        "# Evaluation Report",
        "",
        "## Dataset Summary",
        f"- **Total documents evaluated**: {len(manifest)} (synthetic digital PDFs, degraded PNG scans, CSV/XLSX spreadsheets, duplicates, error-injected math, and corrupt PDFs)",
        f"- **Non-corrupt success rate**: {total_success}/{non_corrupt} ({(total_success / max(non_corrupt, 1)) * 100:.1f}%)",
        f"- **Corrupt file rejection**: {caught_failures}/{expected_failures} caught cleanly without crashing",
        f"- **Validation & duplicate catch rate**: {caught_reviews}/{expected_reviews} flagged as `needs_review`",
        "",
        "## Field-Level Extraction Accuracy (Offline Regex/Table Mode)",
        "",
        "| Field | Correct | Total | Accuracy |",
        "|---|---:|---:|---:|",
    ]
    for f in ("invoice_number", "invoice_date", "supplier_name", "total", "currency"):
        tot = field_totals[f]
        hit = field_hits[f]
        acc = (hit / tot * 100.0) if tot else 0.0
        lines.append(f"| `{f}` | {hit} | {tot} | {acc:.1f}% |")

    lines.extend(
        [
            "",
            "## Latency",
            f"- **Median per document**: {median_ms:.1f} ms",
            f"- **p95 per document**: {p95_ms:.1f} ms",
            "",
            "## Error Analysis",
            "- Note: This run used the deterministic offline regex/table fallback (`LLM_ENABLED=false` / no `GEMINI_API_KEY` set). With a live Gemini API key, complex multi-line descriptions and non-standard layouts are handled by the structured JSON LLM extractor.",
        ]
    )
    if failures_detail:
        for d in failures_detail:
            lines.append(f"- {d}")
    else:
        lines.append("- No unexpected pipeline crashes or missed validation flags in this run.")

    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {REPORT_PATH}")


if __name__ == "__main__":
    main()
