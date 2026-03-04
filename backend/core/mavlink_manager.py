"""MAVLink connection manager using pymavlink."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable

from pymavlink import mavutil

from core.config import MAVLinkConfig

logger = logging.getLogger("dronelens.mavlink")


class MAVLinkManager:
    """Singleton managing the pymavlink connection to the flight controller."""

    def __init__(self, config: MAVLinkConfig):
        self.config = config
        self.connection: mavutil.mavlink_connection | None = None
        self._running = False
        self._handlers: dict[str, list[Callable]] = {}
        self._heartbeat_task: asyncio.Task | None = None
        self._recv_task: asyncio.Task | None = None

    @property
    def is_connected(self) -> bool:
        return self.connection is not None

    def connect(self) -> None:
        """Establish MAVLink connection."""
        conn_str = self.config.connection
        logger.info("Connecting to MAVLink: %s", conn_str)

        kwargs = {
            "source_system": self.config.source_system,
            "source_component": self.config.source_component,
        }

        if conn_str.startswith(("/dev/", "COM")):
            # Serial connection
            self.connection = mavutil.mavlink_connection(
                conn_str, baud=self.config.baud, **kwargs
            )
        else:
            # UDP/TCP connection
            self.connection = mavutil.mavlink_connection(conn_str, **kwargs)

        logger.info("Waiting for heartbeat...")
        self.connection.wait_heartbeat(timeout=10)
        logger.info(
            "Heartbeat received from system %d component %d",
            self.connection.target_system,
            self.connection.target_component,
        )

    def register_handler(self, msg_type: str, handler: Callable) -> None:
        """Register a handler for a specific MAVLink message type."""
        if msg_type not in self._handlers:
            self._handlers[msg_type] = []
        self._handlers[msg_type].append(handler)

    def unregister_handler(self, msg_type: str, handler: Callable) -> None:
        """Remove a handler."""
        if msg_type in self._handlers:
            self._handlers[msg_type] = [
                h for h in self._handlers[msg_type] if h is not handler
            ]

    def send_message(self, msg) -> None:
        """Send a MAVLink message."""
        if self.connection is None:
            raise ConnectionError("Not connected to MAVLink")
        self.connection.mav.send(msg)

    def send_command_long(
        self,
        command: int,
        param1: float = 0,
        param2: float = 0,
        param3: float = 0,
        param4: float = 0,
        param5: float = 0,
        param6: float = 0,
        param7: float = 0,
        target_system: int | None = None,
        target_component: int | None = None,
    ) -> None:
        """Send a COMMAND_LONG message."""
        if self.connection is None:
            raise ConnectionError("Not connected to MAVLink")

        self.connection.mav.command_long_send(
            target_system or self.connection.target_system,
            target_component or self.connection.target_component,
            command,
            0,  # confirmation
            param1,
            param2,
            param3,
            param4,
            param5,
            param6,
            param7,
        )

    def request_data_stream(self, stream_id: int, rate_hz: int) -> None:
        """Request a MAVLink data stream at a given rate."""
        if self.connection is None:
            return
        self.connection.mav.request_data_stream_send(
            self.connection.target_system,
            self.connection.target_component,
            stream_id,
            rate_hz,
            1,  # start
        )

    def request_all_streams(self, rate_hz: int = 10) -> None:
        """Request all common data streams."""
        if self.connection is None:
            return
        # MAV_DATA_STREAM_ALL = 0
        self.connection.mav.request_data_stream_send(
            self.connection.target_system,
            self.connection.target_component,
            0,  # ALL
            rate_hz,
            1,
        )

    async def start(self) -> None:
        """Start background tasks for heartbeat and message receiving."""
        self._running = True
        self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())
        self._recv_task = asyncio.create_task(self._receive_loop())
        logger.info("MAVLink manager started")

    async def stop(self) -> None:
        """Stop background tasks and close connection."""
        self._running = False
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
        if self._recv_task:
            self._recv_task.cancel()
        if self.connection:
            self.connection.close()
            self.connection = None
        logger.info("MAVLink manager stopped")

    async def _heartbeat_loop(self) -> None:
        """Send heartbeat at 1 Hz."""
        while self._running:
            try:
                if self.connection:
                    self.connection.mav.heartbeat_send(
                        mavutil.mavlink.MAV_TYPE_GCS,
                        mavutil.mavlink.MAV_AUTOPILOT_INVALID,
                        0, 0, 0,
                    )
            except Exception:
                logger.exception("Error sending heartbeat")
            await asyncio.sleep(1.0)

    async def _receive_loop(self) -> None:
        """Receive MAVLink messages and dispatch to handlers."""
        loop = asyncio.get_event_loop()
        while self._running:
            try:
                if self.connection is None:
                    await asyncio.sleep(0.1)
                    continue

                # Run blocking recv_match in thread pool
                msg = await loop.run_in_executor(
                    None,
                    lambda: self.connection.recv_match(blocking=True, timeout=0.1),
                )

                if msg is None:
                    continue

                msg_type = msg.get_type()
                if msg_type == "BAD_DATA":
                    continue

                # Dispatch to registered handlers
                handlers = self._handlers.get(msg_type, [])
                for handler in handlers:
                    try:
                        result = handler(msg)
                        # Support async handlers
                        if asyncio.iscoroutine(result):
                            await result
                    except Exception:
                        logger.exception(
                            "Error in handler for %s", msg_type
                        )

            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Error in receive loop")
                await asyncio.sleep(0.1)


# Module-level singleton
_manager: MAVLinkManager | None = None


def get_mavlink_manager() -> MAVLinkManager:
    """Get the global MAVLink manager singleton."""
    if _manager is None:
        raise RuntimeError("MAVLink manager not initialized. Call init_mavlink_manager first.")
    return _manager


def init_mavlink_manager(config: MAVLinkConfig) -> MAVLinkManager:
    """Initialize the global MAVLink manager."""
    global _manager
    _manager = MAVLinkManager(config)
    return _manager
