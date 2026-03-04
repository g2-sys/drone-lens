"""Fence service — geofence CRUD via MAVLink."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import asdict, dataclass

from pymavlink import mavutil

from core.mavlink_manager import MAVLinkManager
from services.param_service import ParamService

logger = logging.getLogger("dronelens.fence")

PROTOCOL_TIMEOUT = 10.0


@dataclass
class FencePoint:
    """A fence vertex or circle definition."""
    type: str  # "polygon_inclusion", "polygon_exclusion", "circle_inclusion", "circle_exclusion", "return_point"
    lat: float = 0.0
    lng: float = 0.0
    radius: float = 0.0  # For circles
    vertex_count: int = 0  # For polygons
    seq: int = 0

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "FencePoint":
        return FencePoint(**{k: v for k, v in d.items() if k in FencePoint.__dataclass_fields__})


@dataclass
class FenceConfig:
    enabled: bool = False
    fence_type: int = 0  # bitmask: 1=ALT_MAX, 2=CIRCLE, 4=POLYGON, 8=ALT_MIN
    action: int = 1  # 0=Report, 1=Guided, 3=RTL, 4=Land
    alt_max: float = 100.0
    alt_min: float = 0.0
    radius: float = 300.0

    def to_dict(self) -> dict:
        return asdict(self)


FENCE_ACTION_NAMES = {0: "Report Only", 1: "Guided", 3: "RTL", 4: "Land"}
FENCE_ACTION_BY_NAME = {"REPORT": 0, "GUIDED": 1, "RTL": 3, "LAND": 4}


class FenceService:
    def __init__(self, mav_manager: MAVLinkManager, param_service: ParamService):
        self.mav = mav_manager
        self.param_svc = param_service
        self._fence_items: list[FencePoint] = []

    async def get_config(self) -> FenceConfig:
        """Read fence parameters from vehicle."""
        params = self.param_svc.params

        return FenceConfig(
            enabled=params.get("FENCE_ENABLE", 0) == 1,
            fence_type=int(params.get("FENCE_TYPE", 0)),
            action=int(params.get("FENCE_ACTION", 1)),
            alt_max=params.get("FENCE_ALT_MAX", 100.0),
            alt_min=params.get("FENCE_ALT_MIN", 0.0),
            radius=params.get("FENCE_RADIUS", 300.0),
        )

    async def set_config(self, config: FenceConfig) -> None:
        """Write fence parameters to vehicle."""
        await self.param_svc.set_param("FENCE_ENABLE", 1.0 if config.enabled else 0.0)
        await self.param_svc.set_param("FENCE_TYPE", float(config.fence_type))
        await self.param_svc.set_param("FENCE_ACTION", float(config.action))
        await self.param_svc.set_param("FENCE_ALT_MAX", config.alt_max)
        await self.param_svc.set_param("FENCE_ALT_MIN", config.alt_min)
        await self.param_svc.set_param("FENCE_RADIUS", config.radius)

    async def enable(self, fence_types: int | None = None) -> None:
        """Enable the geofence."""
        if fence_types is not None:
            await self.param_svc.set_param("FENCE_TYPE", float(fence_types))
        await self.param_svc.set_param("FENCE_ENABLE", 1.0)

    async def disable(self) -> None:
        """Disable the geofence."""
        await self.param_svc.set_param("FENCE_ENABLE", 0.0)

    async def download_fence(self) -> list[FencePoint]:
        """Download fence definition from vehicle using mission protocol."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        conn.mav.mission_request_list_send(
            conn.target_system, conn.target_component,
            mavutil.mavlink.MAV_MISSION_TYPE_FENCE,
        )

        loop = asyncio.get_event_loop()
        count_msg = await self._wait_for_msg("MISSION_COUNT", PROTOCOL_TIMEOUT)
        if count_msg is None:
            raise TimeoutError("No MISSION_COUNT for fence")

        count = count_msg.count
        items: list[FencePoint] = []

        for seq in range(count):
            conn.mav.mission_request_int_send(
                conn.target_system, conn.target_component,
                seq, mavutil.mavlink.MAV_MISSION_TYPE_FENCE,
            )
            item_msg = await self._wait_for_msg("MISSION_ITEM_INT", PROTOCOL_TIMEOUT)
            if item_msg is None:
                raise TimeoutError(f"No fence item for seq {seq}")

            cmd = item_msg.command
            if cmd == mavutil.mavlink.MAV_CMD_NAV_FENCE_POLYGON_VERTEX_INCLUSION:
                fp_type = "polygon_inclusion"
            elif cmd == mavutil.mavlink.MAV_CMD_NAV_FENCE_POLYGON_VERTEX_EXCLUSION:
                fp_type = "polygon_exclusion"
            elif cmd == mavutil.mavlink.MAV_CMD_NAV_FENCE_CIRCLE_INCLUSION:
                fp_type = "circle_inclusion"
            elif cmd == mavutil.mavlink.MAV_CMD_NAV_FENCE_CIRCLE_EXCLUSION:
                fp_type = "circle_exclusion"
            elif cmd == mavutil.mavlink.MAV_CMD_NAV_FENCE_RETURN_POINT:
                fp_type = "return_point"
            else:
                fp_type = f"unknown_{cmd}"

            items.append(FencePoint(
                type=fp_type,
                lat=item_msg.x / 1e7,
                lng=item_msg.y / 1e7,
                radius=item_msg.param1 if "circle" in fp_type else 0,
                vertex_count=int(item_msg.param1) if "polygon" in fp_type else 0,
                seq=seq,
            ))

        self._fence_items = items
        logger.info("Downloaded %d fence items", len(items))
        return items

    async def upload_fence(self, items: list[FencePoint]) -> bool:
        """Upload fence to vehicle."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        count = len(items)
        conn.mav.mission_count_send(
            conn.target_system, conn.target_component,
            count, mavutil.mavlink.MAV_MISSION_TYPE_FENCE,
        )

        for i in range(count):
            req = await self._wait_for_msg("MISSION_REQUEST_INT", PROTOCOL_TIMEOUT)
            if req is None:
                raise TimeoutError(f"No request for fence item {i}")

            fp = items[req.seq]
            cmd_map = {
                "polygon_inclusion": mavutil.mavlink.MAV_CMD_NAV_FENCE_POLYGON_VERTEX_INCLUSION,
                "polygon_exclusion": mavutil.mavlink.MAV_CMD_NAV_FENCE_POLYGON_VERTEX_EXCLUSION,
                "circle_inclusion": mavutil.mavlink.MAV_CMD_NAV_FENCE_CIRCLE_INCLUSION,
                "circle_exclusion": mavutil.mavlink.MAV_CMD_NAV_FENCE_CIRCLE_EXCLUSION,
                "return_point": mavutil.mavlink.MAV_CMD_NAV_FENCE_RETURN_POINT,
            }
            cmd = cmd_map.get(fp.type, mavutil.mavlink.MAV_CMD_NAV_FENCE_POLYGON_VERTEX_INCLUSION)

            param1 = fp.radius if "circle" in fp.type else fp.vertex_count

            conn.mav.mission_item_int_send(
                conn.target_system, conn.target_component,
                req.seq, mavutil.mavlink.MAV_FRAME_GLOBAL, cmd,
                0, 1,  # current, autocontinue
                param1, 0, 0, 0,
                int(fp.lat * 1e7), int(fp.lng * 1e7), 0,
                mavutil.mavlink.MAV_MISSION_TYPE_FENCE,
            )

        ack = await self._wait_for_msg("MISSION_ACK", PROTOCOL_TIMEOUT)
        if ack is None or ack.type != mavutil.mavlink.MAV_MISSION_ACCEPTED:
            raise RuntimeError("Fence upload rejected")

        self._fence_items = items
        logger.info("Fence uploaded (%d items)", count)
        return True

    async def clear_fence(self) -> None:
        """Clear fence on vehicle."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")
        conn.mav.mission_clear_all_send(
            conn.target_system, conn.target_component,
            mavutil.mavlink.MAV_MISSION_TYPE_FENCE,
        )
        ack = await self._wait_for_msg("MISSION_ACK", PROTOCOL_TIMEOUT)
        self._fence_items = []

    async def _wait_for_msg(self, msg_type: str, timeout: float):
        loop = asyncio.get_event_loop()
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = await loop.run_in_executor(
                None,
                lambda: self.mav.connection.recv_match(type=msg_type, blocking=True, timeout=0.5),
            )
            if msg is not None:
                return msg
        return None
