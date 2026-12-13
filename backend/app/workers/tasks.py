import logging
import uuid
from celery.exceptions import SoftTimeLimitExceeded

from app.db.session import SessionLocal
from app.pipeline.processor import process_document_sync
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(
    bind=True,
    autoretry_for=(ConnectionError, TimeoutError, OSError),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=3,
)
def process_document_task(self, document_id_str: str) -> dict[str, str]:
    document_id = uuid.UUID(document_id_str)
    db = SessionLocal()
    try:
        doc = process_document_sync(db, document_id)
        return {"document_id": str(doc.id), "status": doc.status}
    except SoftTimeLimitExceeded:
        logger.error("Task timed out for document %s", document_id_str)
        raise
    finally:
        db.close()
