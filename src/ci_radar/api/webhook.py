"""`POST /webhook`: check, store, answer. The worker does the rest."""

import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import SecretStr
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from ci_radar.ingest.signature import is_valid
from ci_radar.ingest.webhook import SUPPORTED_EVENTS, receive
from ci_radar.redact import redact_json

MAX_BODY_BYTES = 25 * 1024 * 1024  # GitHub's own limit for webhook payloads


async def read_body(request: Request) -> bytes:
    """Read the body, but stop as soon as it is too large.

    `Content-Length` may be missing or wrong, so the bytes are counted as they arrive.
    """
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(413, "payload too large")
    return bytes(body)


def build_router(engine: Engine, secret: SecretStr) -> APIRouter:
    router = APIRouter()

    # A plain `def`: FastAPI runs it in a thread, so database calls block nobody else.
    @router.post("/webhook", status_code=202, tags=["ingest"])
    def webhook(
        body: Annotated[bytes, Depends(read_body)],
        x_hub_signature_256: Annotated[str | None, Header()] = None,
        x_github_event: Annotated[str | None, Header()] = None,
        x_github_delivery: Annotated[str | None, Header()] = None,
    ) -> dict[str, str]:
        # The signature comes first: nothing else in the request is trusted before it.
        if not is_valid(secret.get_secret_value(), body, x_hub_signature_256):
            raise HTTPException(401, "invalid signature")
        if x_github_event not in SUPPORTED_EVENTS:
            return {"status": "ignored"}  # includes GitHub's `ping`
        try:
            delivery_id = uuid.UUID(x_github_delivery or "")
        except ValueError:
            raise HTTPException(400, "missing or invalid X-GitHub-Delivery") from None
        try:
            payload = redact_json(json.loads(body))
        except (ValueError, RecursionError):
            raise HTTPException(400, "body is not valid JSON") from None
        if not isinstance(payload, dict):
            raise HTTPException(400, "body is not a JSON object")
        with Session(engine) as session, session.begin():
            is_new = receive(session, delivery_id, x_github_event, payload)
        return {"status": "accepted" if is_new else "duplicate"}

    return router
