"""MAVLink connection manager using pymavlink."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

from pymavlink import mavutil

from core.config import MAVLinkConfig

logger = logging.getLogger("dronelens.mavlink")

DEFAULT_PROTOCOL_TIMEOUT = 10.0


class Subscription:
    """One-shot/streaming message subscription routed through the single receive loop.

    Registers a handler for each message type via the manager's handler registry, so
    protocol replies (MISSION_REQUEST_INT, MISSION_ACK, ...) are delivered by the one
    `_receive_loop` instead of a second competing `recv_match` on the shared connection.
    Handlers run in the event-loop thread, so `put_nowait` is safe.
    """

    def __init__(self, manager: MAVLinkManager, types: list[str]):
        self._manager = manager
        self._types = types
        self._queue: asyncio.Queue = asyncio.Queue()
        for t in types:
            manager.register_handler(t, self._on_msg)

    def _on_msg(self, msg) -> None:
        self._queue.put_nowait(msg)

    async def get(self, timeout: float):
        """Return the next matching message, or None on timeout."""
        try:
            return await asyncio.wait_for(self._queue.get(), timeout)
        except TimeoutError:
            return None

    async def await_type(self, types: tuple[str, ...], timeout: float, match=None):
        """Return the next queued message whose type is in `types` (and passes `match`), else None.

        Drains and discards non-matching subscribed messages until the deadline. `match` is
        applied inside the drain loop so a wrong message (e.g. wrong mission_type when several
        downloads run concurrently on the shared link) is never returned.
        """
        deadline = time.time() + timeout
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                return None
            msg = await self.get(remaining)
            if msg is None:
                return None
            if msg.get_type() in types and (match is None or match(msg)):
                return msg

    async def request_until(
        self, send, types: tuple[str, ...],
        match_seq: int | None = None, match=None,
        timeout: float = DEFAULT_PROTOCOL_TIMEOUT, retransmit: float = 0.25,
    ):
        """Send a request and wait for a matching reply, retransmitting on silence.

        Request/response mission-protocol flows (download) are GCS-driven and the vehicle
        sometimes ignores a single request, so re-send `send()` every `retransmit` seconds
        until a message of `types` (matching `seq == match_seq` and `match(msg)`) arrives.
        """
        def ok(m) -> bool:
            if match_seq is not None and getattr(m, "seq", None) != match_seq:
                return False
            return match is None or match(m)

        deadline = time.time() + timeout
        while time.time() < deadline:
            send()
            window = min(retransmit, deadline - time.time())
            msg = await self.await_type(types, window, ok)
            if msg is not None:
                return msg
        return None

    def close(self) -> None:
        for t in self._types:
            self._manager.unregister_handler(t, self._on_msg)

    def __enter__(self) -> Subscription:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


class MAVLinkManager:
    """Singleton managing the pymavlink connection to the flight controller."""

    def __init__(self, config: MAVLinkConfig):
        self.config = config
        self.connection: mavutil.mavlink_connection | None = None
        self._running = False
        self._handlers: dict[str, list[Callable]] = {}
        self._heartbeat_task: asyncio.Task | None = None
        self._recv_task: asyncio.Task | None = None
        self._rx_count = 0  # total messages received (for link data-rate)

    @property
    def is_connected(self) -> bool:
        return self.connection is not None

    @property
    def rx_count(self) -> int:
        """Total non-BAD_DATA messages received since start (link data-rate)."""
        return self._rx_count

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

    def subscribe(self, types: list[str]) -> Subscription:
        """Subscribe to message types, delivered via the single receive loop.

        Use for request/response protocol flows (mission/fence/rally) instead of
        calling `recv_match` directly, which races the receive loop and drops messages.
        """
        return Subscription(self, types)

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

    def _drain_messages(self) -> list:
        """Block briefly for the next message, then drain all buffered ones.

        Reading one message per executor round-trip bottlenecks under the telemetry
        message rate, delaying request/response protocol replies (mission/fence/rally).
        Draining the whole buffer each iteration keeps the loop from falling behind.
        """
        conn = self.connection
        if conn is None:
            return []
        out: list = []
        first = conn.recv_match(blocking=True, timeout=0.1)
        if first is not None:
            out.append(first)
            while True:
                m = conn.recv_match(blocking=False)
                if m is None:
                    break
                out.append(m)
        return out

    async def _receive_loop(self) -> None:
        """Receive MAVLink messages and dispatch to handlers."""
        loop = asyncio.get_event_loop()
        while self._running:
            try:
                if self.connection is None:
                    await asyncio.sleep(0.1)
                    continue

                # Run blocking recv in thread pool, draining the whole buffer at once.
                msgs = await loop.run_in_executor(None, self._drain_messages)

                for msg in msgs:
                    msg_type = msg.get_type()
                    if msg_type == "BAD_DATA":
                        continue

                    self._rx_count += 1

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
