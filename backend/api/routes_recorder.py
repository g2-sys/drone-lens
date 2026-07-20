"""REST endpoints for the fused flight-data recorder."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from services.recorder_service import RecorderService

logger = logging.getLogger("dronelens.api.recorder")
router = APIRouter(prefix="/api/recorder", tags=["recorder"])

_service: RecorderService | None = None


def set_recorder_service(service: RecorderService):
    global _service
    _service = service


def _svc() -> RecorderService:
    if _service is None:
        raise HTTPException(status_code=503, detail="Recorder service not initialized")
    return _service


@router.get("/status")
async def recorder_status():
    """Current recording state, IMU rate, GPS-time lock and camera readout."""
    return _svc().status()


@router.post("/start")
async def recorder_start():
    """Manually start a recording (independent of arm state)."""
    svc = _svc()
    svc.start_manual()
    return svc.status()


@router.post("/stop")
async def recorder_stop():
    """Manually stop the current recording."""
    svc = _svc()
    svc.stop_manual()
    return svc.status()
