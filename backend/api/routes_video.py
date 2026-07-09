"""REST and WebSocket endpoints for video streaming."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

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
