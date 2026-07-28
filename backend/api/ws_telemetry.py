"""WebSocket endpoint for real-time telemetry push and joystick input."""

from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from core.config import get_config
from core.vehicle_state import get_vehicle_state

logger = logging.getLogger("dronelens.ws_telemetry")
router = APIRouter()

# Active WebSocket connections
_clients: set[WebSocket] = set()
# Per-connection send lock: the broadcast loop and the per-client receive loop
# (pong replies) both send on the same socket, so serialize sends per client.
_send_locks: dict[WebSocket, asyncio.Lock] = {}

# Joystick service reference (set from main.py)
_joystick_service = None


def set_joystick_service(service) -> None:
    global _joystick_service
    _joystick_service = service


def get_connected_clients() -> set[WebSocket]:
    return _clients


async def _safe_send(ws: WebSocket, text: str) -> None:
    lock = _send_locks.get(ws)
    if lock is None:
        await ws.send_text(text)
        return
    async with lock:
        await ws.send_text(text)


@router.websocket("/ws/telemetry")
async def telemetry_ws(websocket: WebSocket):
    await websocket.accept()
    _clients.add(websocket)
    _send_locks[websocket] = asyncio.Lock()
    logger.info("Telemetry WebSocket client connected (%d total)", len(_clients))

    try:
        while True:
            # Receive messages from client (joystick input, etc.)
            try:
                data = await asyncio.wait_for(websocket.receive_text(), timeout=0.05)
                msg = json.loads(data)
                await _handle_client_message(websocket, msg)
            except asyncio.TimeoutError:
                pass
            except json.JSONDecodeError:
                logger.warning("Invalid JSON from WebSocket client")

    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("WebSocket error")
    finally:
        _clients.discard(websocket)
        _send_locks.pop(websocket, None)
        logger.info("Telemetry WebSocket client disconnected (%d total)", len(_clients))


async def _handle_client_message(websocket: WebSocket, msg: dict) -> None:
    """Handle messages from the frontend (e.g., joystick axes)."""
    msg_type = msg.get("type")
    if msg_type == "joystick":
        if _joystick_service is not None:
            _joystick_service.update_axes(
                roll=msg.get("roll", 0.0),
                pitch=msg.get("pitch", 0.0),
                throttle=msg.get("throttle", 0.0),
                yaw=msg.get("yaw", 0.0),
            )
    elif msg_type == "joystick_enable":
        if _joystick_service is not None:
            _joystick_service.enable()
    elif msg_type == "joystick_disable":
        if _joystick_service is not None:
            _joystick_service.disable()
    elif msg_type == "ping":
        # Echo the client's timestamp so it can measure round-trip latency.
        await _safe_send(websocket, json.dumps({"type": "pong", "t": msg.get("t")}))


async def broadcast_telemetry() -> None:
    """Push current vehicle state to all connected clients."""
    if not _clients:
        return

    state = get_vehicle_state()
    state.update_connection_status()
    data = json.dumps(state.to_dict())

    disconnected = set()
    for ws in list(_clients):
        try:
            await _safe_send(ws, data)
        except Exception:
            disconnected.add(ws)

    _clients.difference_update(disconnected)
    for ws in disconnected:
        _send_locks.pop(ws, None)


async def telemetry_broadcast_loop() -> None:
    """Background task that broadcasts telemetry at configured rate."""
    config = get_config()
    interval = 1.0 / config.telemetry.push_rate_hz

    while True:
        await broadcast_telemetry()
        await asyncio.sleep(interval)
