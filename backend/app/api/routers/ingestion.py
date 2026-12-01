"""Public signed ingestion endpoint for lead sources.

The endpoint is unauthenticated by session but authenticated per source by an
HMAC signature over the raw request body. It never trusts client timestamps
for ordering and enforces a bounded clock skew.
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import client_ip
from app.core.errors import AppError, NotFound
from app.db.db import get_db
from app.db.models import Source
from app.modules.ingestion.service import ingest_event

router = APIRouter(prefix="/api/v1/ingest", tags=["ingestion"])


@router.post("/{source_id}")
async def ingest(
    source_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    source = db.scalar(sa.select(Source).where(Source.id == source_id))
    if source is None:
        raise NotFound("source not found")
    body = await request.body()
    try:
        result = ingest_event(
            db,
            source=source,
            body=body,
            timestamp=request.headers.get("x-leadguard-timestamp"),
            signature=request.headers.get("x-leadguard-signature"),
            ip=client_ip(request),
        )
    except AppError:
        # Rejection evidence (bad signature, conflict, validation) must survive
        # the error response; otherwise a broken source leaves no audit trail.
        db.commit()
        raise
    db.commit()
    return JSONResponse(
        status_code=result.http_status,
        content={
            "outcome": result.outcome,
            "lead_id": str(result.lead_id),
            "trace_id": result.trace_id,
            "status": result.status,
        },
    )
