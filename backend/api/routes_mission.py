"""REST endpoints for mission planning."""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services.mission_service import (
    MissionService,
    WaypointItem,
    COMMAND_NAMES,
    COMMAND_BY_NAME,
)

logger = logging.getLogger("dronelens.api.mission")
router = APIRouter(prefix="/api/mission", tags=["mission"])

# Will be set during app startup
_service: MissionService | None = None


def set_mission_service(service: MissionService):
    global _service
    _service = service


def _get_service() -> MissionService:
    if _service is None:
        raise HTTPException(status_code=503, detail="Mission service not initialized")
    return _service


class WaypointRequest(BaseModel):
    command: str = "WAYPOINT"  # WAYPOINT, TAKEOFF, LAND, RTL, LOITER
    lat: float
    lng: float
    alt: float
    param1: float = 0.0  # Hold time for waypoints
    frame: int = 3  # MAV_FRAME_GLOBAL_RELATIVE_ALT


class MissionUploadRequest(BaseModel):
    items: list[WaypointRequest]


class MissionSaveRequest(BaseModel):
    name: str


class GotoRequest(BaseModel):
    seq: int


@router.get("")
async def download_mission():
    """Download current mission from vehicle."""
    svc = _get_service()
    try:
        items = await svc.download_mission()
        return {
            "count": len(items),
            "items": [
                {**wp.to_dict(), "command_name": COMMAND_NAMES.get(wp.command, f"CMD_{wp.command}")}
                for wp in items
            ],
        }
    except (ConnectionError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.post("")
async def upload_mission(req: MissionUploadRequest):
    """Upload mission to vehicle."""
    svc = _get_service()
    try:
        items = []
        for i, wp_req in enumerate(req.items):
            cmd = COMMAND_BY_NAME.get(wp_req.command.upper(), 16)  # Default to WAYPOINT
            items.append(WaypointItem(
                seq=i,
                command=cmd,
                lat=wp_req.lat,
                lng=wp_req.lng,
                alt=wp_req.alt,
                frame=wp_req.frame,
                param1=wp_req.param1,
            ))
        await svc.upload_mission(items)
        return {"status": "ok", "count": len(items)}
    except (ConnectionError, TimeoutError, RuntimeError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.delete("")
async def clear_mission():
    """Clear mission on vehicle."""
    svc = _get_service()
    try:
        await svc.clear_mission()
        return {"status": "ok"}
    except (ConnectionError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.post("/goto")
async def goto_waypoint(req: GotoRequest):
    """Jump to a specific waypoint."""
    svc = _get_service()
    try:
        await svc.set_current(req.seq)
        return {"status": "ok", "seq": req.seq}
    except ConnectionError as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.post("/save")
async def save_mission(req: MissionSaveRequest):
    """Save current cached mission to disk."""
    svc = _get_service()
    items = svc.cached_items
    if not items:
        raise HTTPException(status_code=400, detail="No mission loaded. Download first.")
    path = svc.save_to_disk(req.name, items)
    return {"status": "ok", "path": path, "name": req.name}


@router.get("/saved")
async def list_saved_missions():
    """List saved mission files."""
    svc = _get_service()
    return {"missions": svc.list_saved()}


@router.get("/saved/{name}")
async def load_saved_mission(name: str):
    """Load a saved mission from disk."""
    svc = _get_service()
    try:
        items = svc.load_from_disk(name)
        return {
            "name": name,
            "count": len(items),
            "items": [
                {**wp.to_dict(), "command_name": COMMAND_NAMES.get(wp.command, f"CMD_{wp.command}")}
                for wp in items
            ],
        }
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Mission '{name}' not found")


@router.get("/commands")
async def list_commands():
    """List available mission commands."""
    return {"commands": COMMAND_NAMES}
