"""REST and WebSocket endpoints for video streaming."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from services.video_service import VideoService, VideoUnavailableError

logger = logging.getLogger("dronelens.api.video")

router = APIRouter(prefix="/api/video", tags=["video"])
ws_router = APIRouter()

_service: VideoService | None = None


def set_video_service(service: VideoService) -> None:
    global _service
    _service = service


def _svc() -> VideoService:
    if _service is None:
        raise HTTPException(status_code=503, detail="Video service not initialized")
    return _service


@router.get("/info")
async def video_info():
    """Return stream configuration and signaling endpoint."""
    return _svc().get_stream_info()


@router.get("/health")
async def video_health():
    """Return current video service health."""
    return _svc().health_check().to_dict()


class VideoSourceRequest(BaseModel):
    source_type: str
    uri: str


@router.get("/source")
async def get_video_source():
    """Return the current editable video source fields (for the Settings UI)."""
    return _svc().current_source()


@router.post("/source")
async def set_video_source(req: VideoSourceRequest):
    """Switch the active video source and persist it for next boot."""
    try:
        return _svc().set_source(req.source_type, req.uri)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@ws_router.websocket("/ws/video")
async def video_ws(websocket: WebSocket):
    await websocket.accept()
    if _service is None:
        await websocket.send_json({"type": "error", "detail": "Video service not initialized"})
        await websocket.close()
        return

    try:
        await _service.handle_signaling(websocket)
    except VideoUnavailableError as exc:
        await websocket.send_json({"type": "error", "detail": str(exc)})
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("Video WebSocket error")
        try:
            await websocket.send_json({"type": "error", "detail": "Video session failed"})
        except Exception:
            pass
