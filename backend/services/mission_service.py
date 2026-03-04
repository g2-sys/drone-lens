"""Mission service — upload/download/clear missions via MAVLink protocol."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from pymavlink import mavutil

from core.mavlink_manager import MAVLinkManager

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

        # Request mission count
        conn.mav.mission_request_list_send(
            conn.target_system, conn.target_component,
            mavutil.mavlink.MAV_MISSION_TYPE_MISSION,
        )

        # Wait for MISSION_COUNT
        count_msg = await self._wait_for_msg("MISSION_COUNT", PROTOCOL_TIMEOUT)
        if count_msg is None:
            raise TimeoutError("No MISSION_COUNT received")

        count = count_msg.count
        logger.info("Vehicle has %d mission items", count)

        if count == 0:
            self._mission_items = []
            return []

        items: list[WaypointItem] = []

        for seq in range(count):
            # Request each item
            conn.mav.mission_request_int_send(
                conn.target_system, conn.target_component,
                seq,
                mavutil.mavlink.MAV_MISSION_TYPE_MISSION,
            )

            item_msg = await self._wait_for_msg("MISSION_ITEM_INT", PROTOCOL_TIMEOUT)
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

        self._mission_items = items
        logger.info("Downloaded %d mission items", len(items))
        return items

    async def upload_mission(self, items: list[WaypointItem]) -> bool:
        """Upload mission to vehicle."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        count = len(items)
        logger.info("Uploading %d mission items", count)

        # Send count
        conn.mav.mission_count_send(
            conn.target_system, conn.target_component,
            count,
            mavutil.mavlink.MAV_MISSION_TYPE_MISSION,
        )

        for i in range(count):
            # Wait for vehicle to request each item
            req_msg = await self._wait_for_msg("MISSION_REQUEST_INT", PROTOCOL_TIMEOUT)
            if req_msg is None:
                # Try legacy MISSION_REQUEST
                req_msg = await self._wait_for_msg("MISSION_REQUEST", 2.0)
                if req_msg is None:
                    raise TimeoutError(f"No MISSION_REQUEST for item {i}")

            seq = req_msg.seq
            if seq >= count:
                break

            wp = items[seq]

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

        # Wait for ACK
        ack_msg = await self._wait_for_msg("MISSION_ACK", PROTOCOL_TIMEOUT)
        if ack_msg is None:
            raise TimeoutError("No MISSION_ACK received")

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

        conn.mav.mission_clear_all_send(
            conn.target_system, conn.target_component,
            mavutil.mavlink.MAV_MISSION_TYPE_MISSION,
        )

        ack_msg = await self._wait_for_msg("MISSION_ACK", PROTOCOL_TIMEOUT)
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

    async def _wait_for_msg(self, msg_type: str, timeout: float) -> object | None:
        """Wait for a specific MAVLink message type."""
        loop = asyncio.get_event_loop()
        deadline = time.time() + timeout

        while time.time() < deadline:
            msg = await loop.run_in_executor(
                None,
                lambda: self.mav.connection.recv_match(
                    type=msg_type, blocking=True, timeout=0.5,
                ),
            )
            if msg is not None:
                return msg

        return None
