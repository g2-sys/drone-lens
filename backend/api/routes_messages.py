"""REST endpoint for the buffered ArduPilot STATUSTEXT message log."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from services.telemetry_service import TelemetryService

router = APIRouter(prefix="/api", tags=["messages"])

_service: TelemetryService | None = None


def set_messages_service(service: TelemetryService) -> None:
    global _service
    _service = service


def _get_service() -> TelemetryService:
    if _service is None:
        raise HTTPException(status_code=503, detail="Telemetry service not initialized")
    return _service


@router.get("/messages")
async def get_messages(since: int = 0):
    """Return buffered STATUSTEXT entries with seq > `since` (newest last)."""
    return {"messages": _get_service().get_status_log(since)}
