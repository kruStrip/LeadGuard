"""LeadGuard CRM emulator.

This service is the mandatory educational and testing adapter. It mimics the
narrow subset of a CRM that LeadGuard relies on and can inject deterministic
failures. It is never a substitute for a real CRM integration and refuses to
pretend that amoCRM behaviour was verified.

Run with::

    uvicorn simulators.crm_emulator:app --host 127.0.0.1 --port 8100
"""

from __future__ import annotations

import asyncio
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

FAULTS = {
    "ok",
    "auth_401",
    "rate_429",
    "server_error",
    "timeout_after_create",
    "verify_missing",
    "verify_mismatch",
}

CONTROL_TOKEN = os.environ.get("CRM_EMULATOR_CONTROL_TOKEN", "emulator-control-dev-token")
# Milliseconds; must exceed a reasonable client timeout to reproduce the
# "created but response lost" ambiguity.
TIMEOUT_DELAY_SECONDS = float(os.environ.get("CRM_EMULATOR_TIMEOUT_SECONDS", "5"))


@dataclass
class StoredLead:
    id: str
    external_id: str
    fields: dict[str, Any]
    created_at: float


@dataclass
class State:
    leads: dict[str, StoredLead] = field(default_factory=dict)
    by_external: dict[str, str] = field(default_factory=dict)
    faults: dict[str, str] = field(default_factory=dict)
    counters: dict[str, int] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def bump(self, name: str) -> None:
        self.counters[name] = self.counters.get(name, 0) + 1


state = State()
app = FastAPI(title="LeadGuard CRM Emulator", version="0.1.0", docs_url=None, redoc_url=None)


class LeadIn(BaseModel):
    external_id: str = Field(min_length=1, max_length=200)
    fields: dict[str, Any] = Field(default_factory=dict)
    meta: dict[str, Any] = Field(default_factory=dict)


def _fault_for(external_id: str) -> str:
    # Faults can be global or scoped to one external id. Scoped takes priority.
    return state.faults.get(external_id) or state.faults.get("*") or "ok"


def _require_control(token: str | None) -> None:
    if token != CONTROL_TOKEN:
        raise HTTPException(status_code=403, detail="control token required")


@app.get("/health")
def health() -> dict[str, Any]:
    with state.lock:
        return {
            "ok": True,
            "service": "leadguard-crm-emulator",
            "leads": len(state.leads),
            "faults": dict(state.faults),
            "time": time.time(),
        }


@app.post("/api/v1/leads", status_code=201)
async def create_lead(payload: LeadIn, request: Request) -> JSONResponse:
    fault = _fault_for(payload.external_id)
    with state.lock:
        state.bump("create_attempts")
        state.bump(f"fault:{fault}")
    if fault == "auth_401":
        return JSONResponse(status_code=401, content={"error": "unauthorized", "code": "auth_401"})
    if fault == "rate_429":
        return JSONResponse(
            status_code=429,
            content={"error": "rate limited", "code": "rate_429"},
            headers={"Retry-After": "1"},
        )
    if fault == "server_error":
        return JSONResponse(status_code=500, content={"error": "internal failure", "code": "server_error"})
    if fault == "timeout_after_create":
        # Create first, then let the client give up: this is the ambiguity that
        # LeadGuard must resolve by search instead of blind retry.
        lead = _store(payload)
        await asyncio.sleep(TIMEOUT_DELAY_SECONDS)
        return JSONResponse(status_code=201, content=_lead_json(lead))

    lead = _store(payload)
    return JSONResponse(status_code=201, content=_lead_json(lead))


def _store(payload: LeadIn) -> StoredLead:
    with state.lock:
        existing_id = state.by_external.get(payload.external_id)
        if existing_id:
            # Idempotent create by external id, matching the adapter capability.
            state.bump("create_idempotent")
            return state.leads[existing_id]
        lead = StoredLead(
            id=str(uuid.uuid4()),
            external_id=payload.external_id,
            fields=dict(payload.fields),
            created_at=time.time(),
        )
        state.leads[lead.id] = lead
        state.by_external[payload.external_id] = lead.id
        state.bump("created")
        return lead


def _lead_json(lead: StoredLead, *, fields: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": lead.id,
        "external_id": lead.external_id,
        "fields": fields if fields is not None else lead.fields,
        "created_at": lead.created_at,
    }


@app.get("/api/v1/leads/by-external/{external_id}")
def find_lead(external_id: str) -> JSONResponse:
    fault = _fault_for(external_id)
    with state.lock:
        state.bump("find_attempts")
    if fault == "verify_missing":
        return JSONResponse(status_code=404, content={"error": "not found", "code": "verify_missing"})
    if fault == "server_error":
        return JSONResponse(status_code=500, content={"error": "internal failure", "code": "server_error"})
    with state.lock:
        lead_id = state.by_external.get(external_id)
        lead = state.leads.get(lead_id) if lead_id else None
        if lead is None:
            return JSONResponse(status_code=404, content={"error": "not found"})
        fields = dict(lead.fields)
    if fault == "verify_mismatch":
        key = next(iter(fields), "name")
        fields[key] = "__mismatch__"
    return JSONResponse(status_code=200, content=_lead_json(lead, fields=fields))


class FaultIn(BaseModel):
    fault: str
    external_id: str | None = None


@app.post("/control/faults")
def set_fault(payload: FaultIn, x_control_token: str | None = Header(default=None)) -> dict[str, Any]:
    _require_control(x_control_token)
    if payload.fault not in FAULTS:
        raise HTTPException(status_code=422, detail=f"unknown fault; allowed: {sorted(FAULTS)}")
    with state.lock:
        state.faults[payload.external_id or "*"] = payload.fault
    return {"ok": True, "faults": dict(state.faults)}


@app.post("/control/reset")
def reset(x_control_token: str | None = Header(default=None)) -> dict[str, Any]:
    _require_control(x_control_token)
    with state.lock:
        state.leads.clear()
        state.by_external.clear()
        state.faults.clear()
        state.counters.clear()
    return {"ok": True}


@app.get("/control/state")
def control_state(x_control_token: str | None = Header(default=None)) -> dict[str, Any]:
    _require_control(x_control_token)
    with state.lock:
        return {
            "leads": len(state.leads),
            "faults": dict(state.faults),
            "counters": dict(sorted(state.counters.items())),
        }
