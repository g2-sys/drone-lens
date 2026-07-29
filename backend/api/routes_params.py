"""REST endpoints for parameter tuning."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services.param_service import ParamService

logger = logging.getLogger("dronelens.api.params")
router = APIRouter(prefix="/api/params", tags=["params"])

_service: ParamService | None = None


def set_param_service(service: ParamService):
    global _service
    _service = service


def _get_service() -> ParamService:
    if _service is None:
        raise HTTPException(status_code=503, detail="Param service not initialized")
    return _service


class ParamSetRequest(BaseModel):
    value: float


@router.get("")
async def get_all_params():
    """Get all parameters (from cache or fetched)."""
    svc = _get_service()
    params = svc.params
    if not params:
        # Try loading cache
        svc.load_cache()
        params = svc.params
    count = len(params)
    total = svc.total_count
    return {
        "count": count,
        "total": total,
        "complete": total > 0 and count >= total,
        "loading": svc.is_loading,
        "params": {k: {"value": v, "meta": svc.get_metadata(k)} for k, v in sorted(params.items())},
    }


@router.get("/refresh")
async def refresh_params():
    """Force re-fetch all parameters from vehicle."""
    svc = _get_service()
    try:
        params = await svc.fetch_all()
        count = len(params)
        total = svc.total_count
        return {
            "status": "ok",
            "count": count,
            "total": total,
            "complete": total > 0 and count >= total,
        }
    except (ConnectionError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.get("/search")
async def search_params(q: str = ""):
    """Search parameters by name."""
    svc = _get_service()
    if not q:
        raise HTTPException(status_code=400, detail="Query parameter 'q' is required")
    results = svc.search(q)
    return {
        "query": q,
        "count": len(results),
        "params": {k: {"value": v, "meta": svc.get_metadata(k)} for k, v in sorted(results.items())},
    }


@router.get("/groups")
async def get_param_groups():
    """Get parameters grouped by prefix."""
    svc = _get_service()
    groups = svc.get_by_group()
    return {
        "groups": {
            name: {
                "count": len(params),
                "params": {k: v for k, v in params.items()},
            }
            for name, params in sorted(groups.items())
        },
    }


@router.get("/{name}")
async def get_param(name: str):
    """Get a single parameter value."""
    svc = _get_service()
    # Check cache first
    if name in svc.params:
        return {"name": name, "value": svc.params[name], "source": "cache", "meta": svc.get_metadata(name)}
    # Fetch from vehicle
    try:
        value = await svc.get_param(name)
        return {"name": name, "value": value, "source": "vehicle", "meta": svc.get_metadata(name)}
    except (ConnectionError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.put("/{name}")
async def set_param(name: str, req: ParamSetRequest):
    """Set a parameter value on vehicle."""
    svc = _get_service()
    try:
        confirmed = await svc.set_param(name, req.value)
        return {
            "name": name,
            "requested": req.value,
            "confirmed": confirmed,
            "status": "ok",
        }
    except (ConnectionError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))
