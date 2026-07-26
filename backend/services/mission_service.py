"""Mission service — upload/download/clear missions via MAVLink protocol."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from pymavlink import mavutil

from core.mavlink_manager import MAVLinkManager
from core.vehicle_state import get_vehicle_state

logger = logging.getLogger("dronelens.mission")

# Timeout for waiting for MAVLink responses
PROTOCOL_TIMEOUT = 10.0


@dataclass
class WaypointItem:
    seq: int
    command: int  # MAV_CMD enum value
    lat: float
    lng: float
    alt: float
    frame: int = 3  # MAV_FRAME_GLOBAL_RELATIVE_ALT
    param1: float = 0.0  # Hold time (for waypoint)
    param2: float = 0.0
    param3: float = 0.0
    param4: float = 0.0
    autocontinue: int = 1

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "WaypointItem":
        return WaypointItem(**{k: v for k, v in d.items() if k in WaypointItem.__dataclass_fields__})


# Common MAV_CMD values for simple waypoint missions
CMD_NAV_WAYPOINT = 16
CMD_NAV_TAKEOFF = 22
CMD_NAV_LAND = 21
CMD_NAV_RETURN_TO_LAUNCH = 20
CMD_NAV_LOITER_UNLIM = 17

COMMAND_NAMES = {
    CMD_NAV_WAYPOINT: "WAYPOINT",
    CMD_NAV_TAKEOFF: "TAKEOFF",
    CMD_NAV_LAND: "LAND",
    CMD_NAV_RETURN_TO_LAUNCH: "RTL",
    CMD_NAV_LOITER_UNLIM: "LOITER",
}

COMMAND_BY_NAME = {v: k for k, v in COMMAND_NAMES.items()}


class MissionService:
    def __init__(self, mav_manager: MAVLinkManager):
        self.mav = mav_manager
        self._mission_items: list[WaypointItem] = []
        self._save_dir = Path("/opt/dronelens/missions")

    async def download_mission(self) -> list[WaypointItem]:
        """Download current mission from vehicle using MISSION_ITEM_INT protocol."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        with self.mav.subscribe(["MISSION_COUNT", "MISSION_ITEM_INT"]) as sub:
            # Request the count, retransmitting if the vehicle doesn't answer.
            def send_list():
                conn.mav.mission_request_list_send(
                    conn.target_system, conn.target_component,
                    mavutil.mavlink.MAV_MISSION_TYPE_MISSION,
                )

            count_msg = await self._request_until(sub, send_list, ("MISSION_COUNT",))
            if count_msg is None:
                raise TimeoutError("No MISSION_COUNT received")

            count = count_msg.count
            logger.info("Vehicle has %d mission items", count)

            if count == 0:
                self._mission_items = []
                return []

            items: list[WaypointItem] = []

            for seq in range(count):
                # Request each item, retransmitting until it arrives (GCS-driven flow).
                def send_req(s=seq):
                    conn.mav.mission_request_int_send(
                        conn.target_system, conn.target_component,
                        s,
                        mavutil.mavlink.MAV_MISSION_TYPE_MISSION,
                    )

                item_msg = await self._request_until(
                    sub, send_req, ("MISSION_ITEM_INT",), match_seq=seq,
                )
                if item_msg is None:
                    raise TimeoutError(f"No MISSION_ITEM_INT for seq {seq}")

                wp = WaypointItem(
                    seq=item_msg.seq,
                    command=item_msg.command,
                    lat=item_msg.x / 1e7,
                    lng=item_msg.y / 1e7,
                    alt=item_msg.z,
                    frame=item_msg.frame,
                    param1=item_msg.param1,
                    param2=item_msg.param2,
                    param3=item_msg.param3,
                    param4=item_msg.param4,
                    autocontinue=item_msg.autocontinue,
                )
                items.append(wp)

        # Slot 0 is ArduPilot's HOME item (GPS-managed) — drop it so the caller
        # sees only the user's commands (TAKEOFF first).
        user_items = items[1:]
        self._mission_items = user_items
        logger.info("Downloaded %d mission items (dropped home slot)", len(user_items))
        return user_items

    @staticmethod
    def _make_home_item(items: list[WaypointItem]) -> WaypointItem:
        """Build the mission HOME item (slot 0).

        ArduPilot overwrites this with the GPS home at arm, so the coordinate is a
        placeholder — use the vehicle's current home if known, else the first command.
        """
        state = get_vehicle_state()
        lat = state.home_lat or (items[0].lat if items else 0.0)
        lng = state.home_lng or (items[0].lng if items else 0.0)
        alt = state.home_alt or 0.0
        return WaypointItem(seq=0, command=CMD_NAV_WAYPOINT, lat=lat, lng=lng, alt=alt, frame=0)

    async def upload_mission(self, items: list[WaypointItem]) -> bool:
        """Upload mission to vehicle."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        # ArduPilot reserves mission slot 0 for HOME (auto-set from GPS). Prepend a
        # home placeholder so the user's commands (TAKEOFF first) start at slot 1.
        wire_items = [self._make_home_item(items)] + items
        count = len(wire_items)
        logger.info("Uploading %d mission items (incl. home slot)", count)

        req_types = ("MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK")
        with self.mav.subscribe(list(req_types)) as sub:
            # Send count, then serve each item the vehicle requests until it ACKs.
            conn.mav.mission_count_send(
                conn.target_system, conn.target_component,
                count,
                mavutil.mavlink.MAV_MISSION_TYPE_MISSION,
            )

            ack_msg = None
            while True:
                msg = await self._await_msg(sub, req_types, PROTOCOL_TIMEOUT)
                if msg is None:
                    raise TimeoutError("No MISSION_REQUEST/ACK from vehicle")

                if msg.get_type() == "MISSION_ACK":
                    ack_msg = msg
                    break

                seq = msg.seq
                if not 0 <= seq < count:
                    continue

                wp = wire_items[seq]
                conn.mav.mission_item_int_send(
                    conn.target_system, conn.target_component,
                    seq,
                    wp.frame,
                    wp.command,
                    0,  # current (0 for all except home)
                    wp.autocontinue,
                    wp.param1, wp.param2, wp.param3, wp.param4,
                    int(wp.lat * 1e7),
                    int(wp.lng * 1e7),
                    wp.alt,
                    mavutil.mavlink.MAV_MISSION_TYPE_MISSION,
                )

        if ack_msg.type != mavutil.mavlink.MAV_MISSION_ACCEPTED:
            raise RuntimeError(f"Mission upload rejected: type={ack_msg.type}")

        self._mission_items = items
        logger.info("Mission upload complete")
        return True

    async def clear_mission(self) -> bool:
        """Clear all mission items on vehicle."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        with self.mav.subscribe(["MISSION_ACK"]) as sub:
            conn.mav.mission_clear_all_send(
                conn.target_system, conn.target_component,
                mavutil.mavlink.MAV_MISSION_TYPE_MISSION,
            )

            ack_msg = await self._await_msg(sub, ("MISSION_ACK",), PROTOCOL_TIMEOUT)
            if ack_msg is None:
                raise TimeoutError("No MISSION_ACK received")

        self._mission_items = []
        logger.info("Mission cleared")
        return True

    async def set_current(self, seq: int) -> None:
        """Set the current mission item (jump to waypoint)."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        conn.mav.mission_set_current_send(
            conn.target_system, conn.target_component, seq,
        )

    def save_to_disk(self, name: str, items: list[WaypointItem]) -> str:
        """Save mission to JSON file on disk."""
        self._save_dir.mkdir(parents=True, exist_ok=True)
        path = self._save_dir / f"{name}.json"
        data = [wp.to_dict() for wp in items]
        path.write_text(json.dumps(data, indent=2))
        logger.info("Mission saved to %s", path)
        return str(path)

    def load_from_disk(self, name: str) -> list[WaypointItem]:
        """Load mission from JSON file on disk."""
        path = self._save_dir / f"{name}.json"
        if not path.exists():
            raise FileNotFoundError(f"Mission file not found: {name}")
        data = json.loads(path.read_text())
        return [WaypointItem.from_dict(d) for d in data]

    def list_saved(self) -> list[dict]:
        """List saved mission files."""
        if not self._save_dir.exists():
            return []
        files = sorted(self._save_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        return [{"name": f.stem, "size": f.stat().st_size, "modified": f.stat().st_mtime} for f in files]

    @property
    def cached_items(self) -> list[WaypointItem]:
        return self._mission_items

    @staticmethod
    async def _await_msg(sub, types: tuple[str, ...], timeout: float) -> object | None:
        """Return the next subscribed message whose type is in `types`, or None on timeout.

        Drains any other subscribed types that arrive first, until the deadline.
        """
        deadline = time.time() + timeout
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                return None
            msg = await sub.get(remaining)
            if msg is None:
                return None
            if msg.get_type() in types:
                return msg

    @staticmethod
    async def _request_until(
        sub, send, types: tuple[str, ...],
        match_seq: int | None = None,
        timeout: float = PROTOCOL_TIMEOUT, retransmit: float = 0.25,
    ) -> object | None:
        """Send a request and wait for a matching reply, retransmitting on silence.

        The mission download is GCS-driven, and ArduPilot/SITL sometimes ignores a
        single request, so re-send `send()` every `retransmit` seconds until a message
        of `types` (and, if given, `seq == match_seq`) arrives or `timeout` elapses.
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            send()
            window = min(retransmit, deadline - time.time())
            msg = await MissionService._await_msg(sub, types, window)
            if msg is not None and (match_seq is None or getattr(msg, "seq", None) == match_seq):
                return msg
        return None
