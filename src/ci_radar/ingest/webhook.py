"""Receiving webhooks (fast, in the request) and processing them (in the worker)."""

import uuid
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ci_radar.classify.service import queue_classification
from ci_radar.db.models import Task, WebhookDelivery
from ci_radar.github.payloads import WorkflowJobEvent, WorkflowRunEvent
from ci_radar.ingest.store import save_job, save_run

# `deployment_status` joins this set in Milestone 5.
SUPPORTED_EVENTS = frozenset({"workflow_run", "workflow_job"})
PROCESS_DELIVERY = "process_delivery"


def receive(session: Session, delivery_id: uuid.UUID, event: str, payload: dict[str, Any]) -> bool:
    """Store a redacted delivery and queue its processing. Return False for a duplicate.

    Both rows are written in the caller's transaction, so a stored delivery always has
    its task and the other way round.
    """
    inserted = session.scalar(
        pg_insert(WebhookDelivery)
        .values(id=delivery_id, event=event, payload=payload)
        .on_conflict_do_nothing()
        .returning(WebhookDelivery.id)
    )
    if inserted is None:
        return False
    session.add(Task(kind=PROCESS_DELIVERY, payload={"delivery_id": str(delivery_id)}))
    return True


def process_delivery(session: Session, task_payload: dict[str, Any]) -> None:
    """Task handler: turn a stored delivery into rows."""
    delivery = session.get_one(WebhookDelivery, uuid.UUID(task_payload["delivery_id"]))
    if delivery.event == "workflow_run":
        run_event = WorkflowRunEvent.model_validate(delivery.payload)
        save_run(session, run_event.repository, run_event.workflow_run)
    elif delivery.event == "workflow_job":
        job_event = WorkflowJobEvent.model_validate(delivery.payload)
        save_job(session, job_event.repository, job_event.workflow_job)
        queue_classification(session, job_event.workflow_job.id)
    else:
        raise ValueError(f"unsupported event: {delivery.event}")
