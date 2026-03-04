"""REST endpoints for system status and config."""

from __future__ import annotations

from fastapi import APIRouter

from core.config import get_config
from core.vehicle_state import get_vehicle_state

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/status")
async def get_status():
    """Get system connection status and version info."""
    state = get_vehicle_state()
    state.update_connection_status()
    return {
        "connected": state.connected,
        "armed": state.armed,
        "mode": state.mode,
        "vehicle_type": state.vehicle_type,
        "firmware_version": state.firmware_version,
        "system_id": state.system_id,
        "version": "0.1.0",
    }


@router.get("/config")
async def get_app_config():
    """Get current app configuration (non-sensitive fields)."""
    cfg = get_config()
    return {
        "mavlink": {
            "connection": cfg.mavlink.connection,
            "baud": cfg.mavlink.baud,
        },
        "video": {
            "enabled": cfg.video.enabled,
            "source_type": cfg.video.source_type,
        },
        "telemetry": {
            "push_rate_hz": cfg.telemetry.push_rate_hz,
        },
        "map": {
            "default_lat": cfg.map.default_lat,
            "default_lng": cfg.map.default_lng,
            "default_zoom": cfg.map.default_zoom,
        },
    }
