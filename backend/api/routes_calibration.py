"""REST + WebSocket endpoints for sensor calibration."""

from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from services.calibration_service import CalibrationService

logger = logging.getLogger("dronelens.api.calibration")
router = APIRouter(prefix="/api/calibration", tags=["calibration"])

_service: CalibrationService | None = None
_ws_clients: set[WebSocket] = set()


def set_calibration_service(service: CalibrationService):
    global _service
    _service = service


def _svc() -> CalibrationService:
    if _service is None:
        raise HTTPException(status_code=503, detail="Calibration service not initialized")
    return _service


# ── REST endpoints ────────────────────────────────────────


@router.get("/status")
async def get_status():
    """Get current calibration status."""
    return _svc().status.to_dict()


@router.post("/accel/start")
async def start_accel_cal():
    """Start 6-position accelerometer calibration."""
    _svc().start_accel_cal()
    return {"status": "ok", "message": "Accel calibration started"}


@router.post("/accel/simple")
async def start_simple_accel_cal():
    """Start simple accelerometer calibration (level only)."""
    _svc().start_simple_accel_cal()
    return {"status": "ok", "message": "Simple accel calibration started"}


@router.post("/accel/confirm")
async def confirm_accel_step():
    """Confirm current accelerometer calibration position."""
    _svc().confirm_accel_step()
    return {"status": "ok", "step": _svc().status.step}


@router.post("/level/start")
async def start_level_cal():
    """Start level horizon calibration."""
    _svc().start_level_cal()
    return {"status": "ok", "message": "Level calibration started"}


@router.post("/compass/start")
async def start_compass_cal():
    """Start magnetometer calibration."""
    _svc().start_compass_cal()
    return {"status": "ok", "message": "Compass calibration started"}


@router.post("/compass/accept")
async def accept_compass_cal():
    """Accept compass calibration results."""
    _svc().accept_compass_cal()
    return {"status": "ok", "message": "Compass calibration accepted"}


@router.post("/cancel")
async def cancel_calibration():
    """Cancel any active calibration."""
    _svc().cancel()
    return {"status": "ok", "message": "Calibration cancelled"}


# ── WebSocket for live calibration status ─────────────────


@router.websocket("/ws")
async def calibration_ws(websocket: WebSocket):
    """WebSocket that pushes calibration status updates at 5Hz."""
    await websocket.accept()
    _ws_clients.add(websocket)
    logger.info("Calibration WS client connected (%d total)", len(_ws_clients))

    try:
        while True:
            # Push status
            status = _svc().status.to_dict()
            await websocket.send_text(json.dumps(status))
            await asyncio.sleep(0.2)  # 5 Hz
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("Calibration WS error")
    finally:
        _ws_clients.discard(websocket)
        logger.info("Calibration WS client disconnected (%d total)", len(_ws_clients))
