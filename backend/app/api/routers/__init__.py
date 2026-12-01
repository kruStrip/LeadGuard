"""HTTP routers grouped by domain."""

from __future__ import annotations

from app.api.routers.auth import router as auth_router
from app.api.routers.leads import router as leads_router
from app.api.routers.ops import api as ops_api

__all__ = ["auth_router", "leads_router", "ops_api"]
