from celery import Celery
from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "docintel",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_routes={
        "app.workers.tasks.process_document_task": {"queue": "ocr"},
    },
    task_time_limit=600,
    task_soft_time_limit=540,
)
