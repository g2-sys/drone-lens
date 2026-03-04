"""REST endpoints for vehicle commands (arm, disarm, mode, RTL, etc.)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core.mavlink_manager import get_mavlink_manager
from utils.mavlink_enums import COPTER_MODE_NUMBERS

logger = logging.getLogger("dronelens.api.command")
router = APIRouter(prefix="/api/command", tags=["command"])


class ModeRequest(BaseModel):
    mode: str


class TakeoffRequest(BaseModel):
    altitude: float = 10.0


def _send_command_long(command: int, **params) -> dict:
    """Helper to send COMMAND_LONG and return a result dict."""
    try:
        mav = get_mavlink_manager()
        mav.send_command_long(command, **params)
        return {"status": "ok", "command": command}
    except ConnectionError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        logger.exception("Command failed")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/arm")
async def arm():
    """Arm the vehicle."""
    from pymavlink import mavutil
    return _send_command_long(
        mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
        param1=1,
    )


@router.post("/disarm")
async def disarm():
    """Disarm the vehicle."""
    from pymavlink import mavutil
    return _send_command_long(
        mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
        param1=0,
    )


@router.post("/mode")
async def set_mode(req: ModeRequest):
    """Set flight mode by name."""
    mode_name = req.mode.upper()
    mode_num = COPTER_MODE_NUMBERS.get(mode_name)
    if mode_num is None:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown mode: {req.mode}. Valid modes: {list(COPTER_MODE_NUMBERS.keys())}",
        )

    try:
        mav = get_mavlink_manager()
        if mav.connection is None:
            raise ConnectionError("Not connected")
        mav.connection.set_mode(mode_num)
        return {"status": "ok", "mode": mode_name, "mode_num": mode_num}
    except ConnectionError as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.post("/takeoff")
async def takeoff(req: TakeoffRequest):
    """Command takeoff to given altitude."""
    from pymavlink import mavutil
    return _send_command_long(
        mavutil.mavlink.MAV_CMD_NAV_TAKEOFF,
        param7=req.altitude,
    )


@router.post("/rtl")
async def rtl():
    """Switch to RTL mode."""
    return await set_mode(ModeRequest(mode="RTL"))


@router.post("/land")
async def land():
    """Switch to Land mode."""
    return await set_mode(ModeRequest(mode="LAND"))
