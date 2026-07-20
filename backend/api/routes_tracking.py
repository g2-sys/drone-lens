"""REST endpoints for the gimbal auto-track loop.

Consumed by drone-lens AutoTrackControl.vue AND by click-and-track's "Gimbal"
engage button (cross-origin, permissive CORS). Engage/disengage is an explicit
operator action; a manual gimbal input disengages it.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from services.tracking.tracking_service import TrackingService

logger = logging.getLogger("dronelens.api.tracking")
router = APIRouter(prefix="/api/tracking", tags=["tracking"])

_service: TrackingService | None = None


def set_tracking_service(service: TrackingService):
    global _service
    _service = service


def _svc() -> TrackingService:
    if _service is None:
        raise HTTPException(status_code=503, detail="Tracking service not initialized")
    return _service


@router.get("/status")
async def tracking_status():
    """Live auto-track status (engaged, target lock, centering error, limits)."""
    return _svc().status()


@router.post("/enable")
async def tracking_enable():
    """Engage auto-track: the loop takes ownership of the gimbal."""
    svc = _svc()
    try:
        svc.enable()
    except Exception as e:
        return {**svc.status(), "error": str(e)}
    return svc.status()


@router.post("/disable")
async def tracking_disable():
    """Disengage auto-track and release the gimbal to manual."""
    svc = _svc()
    svc.disable("operator")
    return svc.status()


@router.post("/configure")
async def tracking_configure(body: dict):
    """Live-tune the tracking loop without a restart.

    Accepts any of: pan_kp/pan_ki/pan_kd, tilt_kp/tilt_ki/tilt_kd, deadband_deg,
    max_rate_dps, score_min, rate_scale_dps, invert_pan, invert_pitch.
    Returns the values that were applied. Changes are in-memory only — persist
    the good ones to config.yaml's `tracking:` block when you're happy.
    """
    try:
        applied = _svc().configure(**(body or {}))
    except TypeError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"applied": applied, "status": _svc().status()}
