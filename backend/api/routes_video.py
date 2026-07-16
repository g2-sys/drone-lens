"""REST and WebSocket endpoints for video streaming (MSE / fragmented MP4).

Protocol on /ws/video:
  1. server -> client  (text)   {"type": "init", "mime": "video/mp4; codecs=..."}
  2. server -> client  (binary)  the fMP4 init segment (ftyp+moov)
  3. server -> client  (binary)  a stream of fMP4 media fragments (moof+mdat)

The browser feeds (2) then (3) into a MediaSource SourceBuffer created with the
mime from (1). No WebRTC / signaling.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from services.mp4_stream_service import Mp4StreamService

logger = logging.getLogger("dronelens.api.video")

router = APIRouter(prefix="/api/video", tags=["video"])
ws_router = APIRouter()

_service: Mp4StreamService | None = None


def set_video_service(service: Mp4StreamService) -> None:
    global _service
    _service = service


def _svc() -> Mp4StreamService:
    if _service is None:
        raise HTTPException(status_code=503, detail="Video service not initialized")
    return _service


@router.get("/info")
async def video_info():
    svc = _svc()
    return {
        "enabled": svc.config.enabled,
        "transport": "mse",
        "endpoint": "/ws/video",
        "mime": svc.mime,
    }


@router.get("/health")
async def video_health():
    return _svc().status()


@ws_router.websocket("/ws/video")
async def video_ws(websocket: WebSocket):
    await websocket.accept()
    svc = _service
    if svc is None:
        await websocket.send_json({"type": "error", "detail": "Video service not initialized"})
        await websocket.close()
        return
    if not svc.config.enabled:
        await websocket.send_json({"type": "error", "detail": "Video is disabled"})
        await websocket.close()
        return

    # Subscribe BEFORE awaiting init so we don't miss the first fragments.
    sub = svc.subscribe()
    try:
        ready = await svc.wait_for_init(timeout=20.0)
        if not ready or svc.init_segment is None or svc.mime is None:
            await websocket.send_json({"type": "error", "detail": "Video stream not ready"})
            return

        await websocket.send_json({"type": "init", "mime": svc.mime})
        await websocket.send_bytes(svc.init_segment)

        # The service gates this subscriber until the next keyframe fragment, so
        # the first fragment we forward is independently decodable.
        while True:
            fragment = await sub.queue.get()
            await websocket.send_bytes(fragment)
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("Video WebSocket error")
    finally:
        svc.unsubscribe(sub)
