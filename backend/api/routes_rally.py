"""REST endpoints for rally points."""

from __future__ import annotations

import logging
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services.rally_service import RallyService, RallyPoint

logger = logging.getLogger("dronelens.api.rally")
router = APIRouter(prefix="/api/rally", tags=["rally"])

_service: RallyService | None = None


def set_rally_service(service: RallyService):
    global _service
    _service = service


def _svc() -> RallyService:
    if _service is None:
        raise HTTPException(status_code=503, detail="Rally service not initialized")
    return _service


class RallyPointRequest(BaseModel):
    lat: float
    lng: float
    alt: float = 0.0


class RallyUploadRequest(BaseModel):
    items: list[RallyPointRequest]


@router.get("")
async def get_rally():
    """Download current rally points from vehicle."""
    try:
        items = await _svc().download_rally()
        return {"count": len(items), "items": [rp.to_dict() for rp in items]}
    except (ConnectionError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.post("")
async def upload_rally(req: RallyUploadRequest):
    """Upload rally points to vehicle."""
    try:
        items = [RallyPoint(lat=rp.lat, lng=rp.lng, alt=rp.alt, seq=i) for i, rp in enumerate(req.items)]
        await _svc().upload_rally(items)
        return {"status": "ok", "count": len(items)}
    except (ConnectionError, TimeoutError, RuntimeError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.delete("")
async def clear_rally():
    """Clear rally points on vehicle."""
    try:
        await _svc().clear_rally()
        return {"status": "ok"}
    except (ConnectionError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))
