"""Pydantic request/response contracts for the versioned JSON API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    login: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


class SwitchCompanyRequest(BaseModel):
    company_id: uuid.UUID


class SourceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    type: Literal["web_form", "backend", "simulator"] = "web_form"
    config: dict[str, Any] = Field(default_factory=dict)


class IntegrationCreate(BaseModel):
    source_id: uuid.UUID
    name: str = Field(min_length=1, max_length=200)
    crm_type: Literal["emulator", "amocrm"] = "emulator"
    mapping: dict[str, Any] = Field(default_factory=dict)
    config: dict[str, Any] = Field(default_factory=dict)


class RetryRequest(BaseModel):
    verify_first: bool = True


class IncidentAction(BaseModel):
    action: Literal["status", "retry_affected"]
    status: Literal["OPEN", "INVESTIGATING", "MITIGATED", "RESOLVED", "CLOSED"] | None = None
    note: str = Field(default="", max_length=300)
    max_leads: int = Field(default=10, ge=1, le=50)


class AgentAsk(BaseModel):
    agent: Literal[
        "business_analyst", "sysadmin", "quality_controller", "security_officer", "executive_assistant"
    ]
    question: str = Field(min_length=1, max_length=2000)
    incident_id: str | None = None
    lead_id: str | None = None
    trace_id: str | None = None


class DemoGenerate(BaseModel):
    source_id: uuid.UUID
    count: int = Field(default=5, ge=1, le=100)


class DemoFault(BaseModel):
    scenario: Literal[
        "normal",
        "auth_401",
        "rate_429",
        "server_500",
        "timeout_after_create",
        "verify_missing",
        "verify_mismatch",
    ]


class MembershipRoleUpdate(BaseModel):
    role: Literal["owner", "support", "engineer", "analyst", "security"]


class DocumentReject(BaseModel):
    reason: str = Field(min_length=3, max_length=200)


def iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None
