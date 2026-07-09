"""WebSocket endpoint for gimbal joystick control."""

from __future__ import annotations

import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from services.gimbal_service import GimbalService

logger = logging.getLogger("dronelens.api.gimbal")

router = APIRouter()

_service: GimbalService | None = None


def set_gimbal_service(service: GimbalService) -> None:
    global _service
    _service = service


@router.websocket("/ws/gimbal")
async def gimbal_ws(websocket: WebSocket):
    await websocket.accept()
    if _service is None:
        await websocket.send_json({"type": "error", "detail": "Gimbal service not initialized"})
        await websocket.close()
        return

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
