"""Rally service — rally-point CRUD via MAVLink (MAV_MISSION_TYPE_RALLY)."""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass

from pymavlink import mavutil

from core.mavlink_manager import MAVLinkManager
from services.param_service import ParamService

logger = logging.getLogger("dronelens.rally")

PROTOCOL_TIMEOUT = 10.0


@dataclass
class RallyPoint:
    """An emergency rally / return point (lat/lng + altitude relative to home)."""
    lat: float = 0.0
    lng: float = 0.0
    alt: float = 0.0
    seq: int = 0

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> RallyPoint:
        return RallyPoint(**{k: v for k, v in d.items() if k in RallyPoint.__dataclass_fields__})


class RallyService:
    """Upload/download/clear rally points using the MAVLink mission protocol.

    Mirrors FenceService but with MAV_MISSION_TYPE_RALLY and MAV_CMD_NAV_RALLY_POINT.
    Routes protocol replies through the manager's single receive loop via subscribe().
    """

    def __init__(self, mav_manager: MAVLinkManager, param_service: ParamService):
        self.mav = mav_manager
        self.param_svc = param_service
        self._rally_points: list[RallyPoint] = []

    async def download_rally(self) -> list[RallyPoint]:
        """Download rally points from the vehicle."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        with self.mav.subscribe(["MISSION_COUNT", "MISSION_ITEM_INT"]) as sub:
            def send_list():
                conn.mav.mission_request_list_send(
                    conn.target_system, conn.target_component,
                    mavutil.mavlink.MAV_MISSION_TYPE_RALLY,
                )

            # Filter by mission_type so concurrent mission/fence downloads on the shared
            # link don't cross-wire into this rally transfer.
            is_rally = lambda m: m.mission_type == mavutil.mavlink.MAV_MISSION_TYPE_RALLY  # noqa: E731

            count_msg = await sub.request_until(send_list, ("MISSION_COUNT",), match=is_rally)
            if count_msg is None:
                raise TimeoutError("No MISSION_COUNT for rally")

            count = count_msg.count
            items: list[RallyPoint] = []

            for seq in range(count):
                def send_req(s=seq):
                    conn.mav.mission_request_int_send(
                        conn.target_system, conn.target_component,
                        s, mavutil.mavlink.MAV_MISSION_TYPE_RALLY,
                    )
                item_msg = await sub.request_until(send_req, ("MISSION_ITEM_INT",), match_seq=seq, match=is_rally)
                if item_msg is None:
                    raise TimeoutError(f"No rally item for seq {seq}")

                items.append(RallyPoint(
                    lat=item_msg.x / 1e7,
                    lng=item_msg.y / 1e7,
                    alt=item_msg.z,
                    seq=seq,
                ))

        self._rally_points = items
        logger.info("Downloaded %d rally points", len(items))
        return items

    async def upload_rally(self, items: list[RallyPoint]) -> bool:
        """Upload rally points to the vehicle."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        count = len(items)
        req_types = ("MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK")

        # Filter request/ACK by mission_type so a stray reply from a mission/fence transfer on the
        # shared link can't be mistaken for a rally request or terminate this transfer early
        # (which would silently truncate the rally set). MAVLink1 lacks the field → default to accept.
        want = mavutil.mavlink.MAV_MISSION_TYPE_RALLY
        is_rally = lambda m: getattr(m, "mission_type", want) == want  # noqa: E731

        with self.mav.subscribe(list(req_types)) as sub:
            conn.mav.mission_count_send(
                conn.target_system, conn.target_component,
                count, mavutil.mavlink.MAV_MISSION_TYPE_RALLY,
            )

            ack = None
            while True:
                msg = await sub.await_type(req_types, PROTOCOL_TIMEOUT, match=is_rally)
                if msg is None:
                    raise TimeoutError("No rally request/ACK from vehicle")
                if msg.get_type() == "MISSION_ACK":
                    ack = msg
                    break

                seq = msg.seq
                if not 0 <= seq < count:
                    continue

                rp = items[seq]
                conn.mav.mission_item_int_send(
                    conn.target_system, conn.target_component,
                    seq, mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT,
                    mavutil.mavlink.MAV_CMD_NAV_RALLY_POINT,
                    0, 1,  # current, autocontinue
                    0, 0, 0, 0,
                    int(rp.lat * 1e7), int(rp.lng * 1e7), rp.alt,
                    mavutil.mavlink.MAV_MISSION_TYPE_RALLY,
                )

        if ack.type != mavutil.mavlink.MAV_MISSION_ACCEPTED:
            raise RuntimeError("Rally upload rejected")

        # Keep HOME as an RTL return candidate. Without this, ArduPilot RTL always diverts to the
        # nearest rally point (even a stray/leftover one) and lands there instead of returning home.
        try:
            await self.param_svc.set_param("RALLY_INCL_HOME", 1.0)
        except Exception as e:  # non-fatal: param may be absent on some firmware
            logger.warning("Could not set RALLY_INCL_HOME: %s", e)

        self._rally_points = items
        logger.info("Rally uploaded (%d points)", count)
        return True

    async def clear_rally(self) -> None:
        """Clear rally points on the vehicle."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")
        with self.mav.subscribe(["MISSION_ACK"]) as sub:
            conn.mav.mission_clear_all_send(
                conn.target_system, conn.target_component,
                mavutil.mavlink.MAV_MISSION_TYPE_RALLY,
            )
            await sub.await_type(("MISSION_ACK",), PROTOCOL_TIMEOUT)
        self._rally_points = []
