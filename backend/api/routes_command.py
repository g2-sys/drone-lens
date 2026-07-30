"""REST endpoints for vehicle commands (arm, disarm, mode, RTL, etc.)."""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core.mavlink_manager import get_mavlink_manager
from core.vehicle_state import get_vehicle_state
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


@router.post("/mission/start")
async def mission_start():
    """Launch the loaded AUTO mission from the browser.

    ArduCopter will not begin an AUTO mission on the ground from arm alone — in the
    field a pilot raises the throttle on an RC transmitter. With no transmitter (e.g.
    a tablet-only setup or SITL), the equivalent trigger is MAV_CMD_MISSION_START.

    Note: ArduCopter refuses to arm while already in AUTO ("Arm: Auto mode not
    armable" unless AUTO_OPTIONS bit 0 is set). So we arm in an armable mode (GUIDED,
    which needs a position estimate we already have), then switch to AUTO and start:
    GUIDED -> arm -> wait armed -> AUTO -> MISSION_START.
    """
    from pymavlink import mavutil

    # 1) Arm in an armable mode first — AUTO is not armable by default.
    await set_mode(ModeRequest(mode="GUIDED"))
    _send_command_long(mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, param1=1)

    # 2) Wait for the FC to confirm armed (pre-arm gates arming; e.g. GPS/EKF home)
    state = get_vehicle_state()
    for _ in range(50):  # ~5s
        if state.armed:
            break
        await asyncio.sleep(0.1)
    if not state.armed:
        raise HTTPException(
            status_code=503,
            detail="Arm failed — pre-arm checks not satisfied (GPS/EKF home?)",
        )

    # 3) Switch to AUTO and start the mission (param1=first item, param2=last; 0/0 = all)
    await set_mode(ModeRequest(mode="AUTO"))
    await asyncio.sleep(0.3)  # let the mode change take effect before starting
    return _send_command_long(
        mavutil.mavlink.MAV_CMD_MISSION_START, param1=0, param2=0
    )


@router.post("/rtl")
async def rtl():
    """Switch to RTL mode."""
    return await set_mode(ModeRequest(mode="RTL"))


@router.post("/land")
async def land():
    """Switch to Land mode."""
    return await set_mode(ModeRequest(mode="LAND"))
