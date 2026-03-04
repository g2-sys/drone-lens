"""REST endpoints for geofencing."""

from __future__ import annotations

import logging
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services.fence_service import FenceService, FenceConfig, FencePoint, FENCE_ACTION_NAMES, FENCE_ACTION_BY_NAME

logger = logging.getLogger("dronelens.api.fence")
router = APIRouter(prefix="/api/fence", tags=["fence"])

_service: FenceService | None = None


def set_fence_service(service: FenceService):
    global _service
    _service = service


def _svc() -> FenceService:
    if _service is None:
        raise HTTPException(status_code=503, detail="Fence service not initialized")
    return _service


class FenceConfigRequest(BaseModel):
    alt_max: float = 100.0
    alt_min: float = 0.0
    radius: float = 300.0
    action: str = "RTL"
    fence_type: int = 7  # ALT_MAX + CIRCLE + POLYGON


class FenceEnableRequest(BaseModel):
    types: int | None = None  # bitmask, or None to use current


class FencePointRequest(BaseModel):
    type: str
    lat: float
    lng: float
    radius: float = 0.0
    vertex_count: int = 0


class FenceUploadRequest(BaseModel):
    items: list[FencePointRequest]


@router.get("")
async def get_fence():
    """Download current fence from vehicle."""
    try:
        items = await _svc().download_fence()
        return {"count": len(items), "items": [fp.to_dict() for fp in items]}
    except (ConnectionError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.post("")
async def upload_fence(req: FenceUploadRequest):
    """Upload fence to vehicle."""
    try:
        items = [FencePoint(type=fp.type, lat=fp.lat, lng=fp.lng, radius=fp.radius, vertex_count=fp.vertex_count, seq=i) for i, fp in enumerate(req.items)]
        await _svc().upload_fence(items)
        return {"status": "ok", "count": len(items)}
    except (ConnectionError, TimeoutError, RuntimeError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.delete("")
async def clear_fence():
    """Clear fence on vehicle."""
    try:
        await _svc().clear_fence()
        return {"status": "ok"}
    except (ConnectionError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.get("/config")
async def get_fence_config():
    """Get fence parameters."""
    try:
        cfg = await _svc().get_config()
        d = cfg.to_dict()
        d["action_name"] = FENCE_ACTION_NAMES.get(cfg.action, "Unknown")
        return d
    except (ConnectionError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.put("/config")
async def set_fence_config(req: FenceConfigRequest):
    """Set fence parameters."""
    try:
        action_num = FENCE_ACTION_BY_NAME.get(req.action.upper(), 3)
        cfg = FenceConfig(
            enabled=True, fence_type=req.fence_type, action=action_num,
            alt_max=req.alt_max, alt_min=req.alt_min, radius=req.radius,
        )
        await _svc().set_config(cfg)
        return {"status": "ok"}
    except (ConnectionError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.post("/enable")
async def enable_fence(req: FenceEnableRequest):
    """Enable the geofence."""
    try:
        await _svc().enable(req.types)
        return {"status": "ok"}
    except (ConnectionError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.post("/disable")
async def disable_fence():
    """Disable the geofence."""
    try:
        await _svc().disable()
        return {"status": "ok"}
    except (ConnectionError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))
