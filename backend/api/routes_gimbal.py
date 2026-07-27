"""WebSocket endpoint for gimbal joystick control."""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from services.gimbal_service import GimbalService

logger = logging.getLogger("dronelens.api.gimbal")

router = APIRouter()

_service: GimbalService | None = None


def set_gimbal_service(service: GimbalService) -> None:
    global _service
    _service = service


@router.get("/api/gimbal/attitude")
async def gimbal_attitude():
    """Diagnostic: latest parsed gimbal attitude + how many frames were seen."""
    if _service is None:
        raise HTTPException(status_code=503, detail="Gimbal service not initialized")
    return {"attitude": _service.get_attitude(), "frames_seen": _service.frames_seen}


@router.websocket("/ws/gimbal")
async def gimbal_ws(websocket: WebSocket):
    await websocket.accept()
    if _service is None:
        await websocket.send_json({"type": "error", "detail": "Gimbal service not initialized"})
        await websocket.close()
        return

    async def push_attitude() -> None:
        """Stream the latest gimbal attitude to the client, on change."""
        rate = max(1, _service.config.rate_hz or 10)
        interval = 1.0 / rate
        last: dict | None = None
        try:
            while True:
                att = _service.get_attitude()
                if att is not None and att != last:
                    await websocket.send_json(
                        {"type": "attitude", "yaw": att["yaw"], "pitch": att["pitch"]}
                    )
                    last = att
                await asyncio.sleep(interval)
        except (WebSocketDisconnect, RuntimeError):
            pass

    push_task = asyncio.create_task(push_attitude())
    try:
        while True:
            message = await websocket.receive_json()
            action = message.get("action")

            if action == "move":
                yaw = int(message.get("yaw", 0))
                pitch = int(message.get("pitch", 0))
                _service.move(yaw, pitch)
            elif action == "zoom":
                direction = int(message.get("direction", 0))
                _service.zoom(direction)
            elif action == "center":
                _service.center()
                await websocket.send_json({"type": "status", "detail": "centered"})
            elif action == "look_down":
                _service.look_down()
                await websocket.send_json({"type": "status", "detail": "look_down"})
            elif action == "photo":
                _service.take_photo()
                await websocket.send_json({"type": "status", "detail": "photo_taken"})
    except WebSocketDisconnect:
        _service.move(0, 0)
    except Exception:
        logger.exception("Gimbal WebSocket error")
        try:
            _service.move(0, 0)
        except Exception:
            pass
    finally:
        push_task.cancel()
