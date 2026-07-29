"""Parameter service — read/write/search ArduPilot parameters."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

from pymavlink import mavutil

from core.mavlink_manager import MAVLinkManager

logger = logging.getLogger("dronelens.params")

PROTOCOL_TIMEOUT = 30.0  # Param list can take a while
SINGLE_PARAM_TIMEOUT = 5.0


@dataclass
class ParamInfo:
    name: str
    value: float
    param_type: int = 0
    index: int = -1


class ParamService:
    def __init__(self, mav_manager: MAVLinkManager):
        self.mav = mav_manager
        self._params: dict[str, float] = {}
        self._param_types: dict[str, int] = {}
        self._total_count: int = 0
        self._cache_path = Path("/opt/dronelens/cache/params.json")
        self._metadata: dict[str, dict] = {}
        self._loading = False

    @property
    def params(self) -> dict[str, float]:
        return self._params

    @property
    def total_count(self) -> int:
        return self._total_count

    @property
    def is_loading(self) -> bool:
        return self._loading

    def load_cache(self) -> bool:
        """Load cached params from disk."""
        if self._cache_path.exists():
            try:
                data = json.loads(self._cache_path.read_text())
                self._params = data.get("params", {})
                # Param types are cached so writes use the correct MAV_PARAM_TYPE even
                # on a cache-only start (before any live fetch_all populates them).
                self._param_types = {
                    k: int(v) for k, v in data.get("param_types", {}).items()
                }
                self._total_count = data.get("count", len(self._params))
                logger.info("Loaded %d cached params", len(self._params))
                return True
            except Exception:
                logger.exception("Failed to load param cache")
        return False

    def save_cache(self) -> None:
        """Save current params to disk cache."""
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "params": self._params,
                "count": self._total_count,
                "param_types": self._param_types,
            }
            self._cache_path.write_text(json.dumps(data))
            logger.info("Saved %d params to cache", len(self._params))
        except Exception:
            logger.exception("Failed to save param cache")

    def load_metadata(self, metadata_path: str | None = None) -> None:
        """Load parameter metadata (descriptions, ranges, units) from XML."""
        # Metadata loading from ArduPilot ParameterMetaData.xml
        # For now, we'll load a simplified JSON version if available
        meta_path = Path(metadata_path) if metadata_path else Path("/opt/dronelens/param_metadata.json")
        if meta_path.exists():
            try:
                self._metadata = json.loads(meta_path.read_text())
                logger.info("Loaded metadata for %d params", len(self._metadata))
            except Exception:
                logger.exception("Failed to load param metadata")

    def get_metadata(self, name: str) -> dict:
        """Get metadata for a specific parameter."""
        return self._metadata.get(name, {})

    async def fetch_all(self) -> dict[str, float]:
        """Fetch all parameters from the vehicle.

        Reads PARAM_VALUE through the shared receive loop (`subscribe`) rather than a
        competing `recv_match`, which would race the receive loop and drop messages.
        Tracks params by index so any gaps left by the bulk stream are re-requested
        individually, mirroring the mission-download gap-fill pattern.
        """
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        self._loading = True
        logger.info("Fetching all parameters...")
        try:
            params: dict[str, float] = {}
            param_types: dict[str, int] = {}
            received_idx: set[int] = set()
            total_count = 0

            def record(msg) -> None:
                name = msg.param_id.rstrip("\x00")
                params[name] = msg.param_value
                param_types[name] = msg.param_type
                # 65535 marks an "unknown index" reply; don't treat it as a real slot.
                if msg.param_index != 65535:
                    received_idx.add(msg.param_index)

            with self.mav.subscribe(["PARAM_VALUE"]) as sub:
                conn.mav.param_request_list_send(
                    conn.target_system, conn.target_component,
                )

                # Bulk phase: drain the stream until it goes idle or we have them all.
                deadline = time.time() + PROTOCOL_TIMEOUT
                while time.time() < deadline:
                    msg = await sub.get(3.0)
                    if msg is None:
                        break  # stream went idle
                    record(msg)
                    if msg.param_count:
                        total_count = msg.param_count
                    if len(params) % 100 == 0:
                        logger.info("Received %d/%d params", len(params), total_count)
                    if total_count and len(received_idx) >= total_count:
                        break

                # Gap-fill phase: re-request any indices the bulk stream dropped.
                if total_count:
                    missing = [i for i in range(total_count) if i not in received_idx]
                    if missing:
                        logger.info("Gap-filling %d missing params", len(missing))
                    for idx in missing:
                        def send_read(i=idx):
                            conn.mav.param_request_read_send(
                                conn.target_system, conn.target_component, b"", i,
                            )

                        msg = await sub.request_until(
                            send_read, ("PARAM_VALUE",),
                            match=lambda m, i=idx: m.param_index == i,
                            timeout=SINGLE_PARAM_TIMEOUT,
                        )
                        if msg is None:
                            logger.warning("Param index %d did not arrive", idx)
                            continue
                        record(msg)

            # Merge rather than replace so a partial refresh never drops known params.
            self._params.update(params)
            self._param_types.update(param_types)
            if total_count:
                self._total_count = total_count
            elif not self._total_count:
                self._total_count = len(self._params)

            logger.info("Now have %d/%d params", len(self._params), self._total_count)
            self.save_cache()
            return self._params
        finally:
            self._loading = False

    async def get_param(self, name: str) -> float:
        """Get a single parameter value from the vehicle."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        with self.mav.subscribe(["PARAM_VALUE"]) as sub:
            def send_read():
                conn.mav.param_request_read_send(
                    conn.target_system, conn.target_component,
                    name.encode("utf-8"),
                    -1,  # Use param_id, not index
                )

            msg = await sub.request_until(
                send_read, ("PARAM_VALUE",),
                match=lambda m: m.param_id.rstrip("\x00") == name,
                timeout=SINGLE_PARAM_TIMEOUT,
            )

        if msg is None:
            raise TimeoutError(f"Timeout reading param {name}")

        value = msg.param_value
        self._params[name] = value
        self._param_types[name] = msg.param_type
        return value

    async def set_param(self, name: str, value: float) -> float:
        """Set a parameter value on the vehicle. Returns the confirmed value.

        Retransmits the set until the vehicle echoes back the *new* value (ArduPilot
        occasionally ignores a single set, and a streamed echo of the old value must not
        be mistaken for confirmation).
        """
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        # Determine param type; falls back to REAL32 only if the type is truly unknown.
        param_type = self._param_types.get(
            name, mavutil.mavlink.MAV_PARAM_TYPE_REAL32
        )

        # Accept the echo only when it matches the requested value (float32 tolerance).
        tol = max(1e-4, abs(value) * 1e-4)

        def is_confirmed(m) -> bool:
            return (
                m.param_id.rstrip("\x00") == name
                and abs(m.param_value - value) <= tol
            )

        with self.mav.subscribe(["PARAM_VALUE"]) as sub:
            def send_set():
                conn.mav.param_set_send(
                    conn.target_system, conn.target_component,
                    name.encode("utf-8"),
                    value,
                    param_type,
                )

            msg = await sub.request_until(
                send_set, ("PARAM_VALUE",),
                match=is_confirmed,
                timeout=SINGLE_PARAM_TIMEOUT,
            )

        if msg is None:
            raise TimeoutError(f"Timeout confirming param {name}")

        confirmed = msg.param_value
        self._params[name] = confirmed
        self._param_types[name] = msg.param_type
        self.save_cache()
        logger.info("Set %s = %s (confirmed: %s)", name, value, confirmed)
        return confirmed

    def search(self, query: str) -> dict[str, float]:
        """Search params by name substring (case-insensitive)."""
        query_upper = query.upper()
        return {k: v for k, v in self._params.items() if query_upper in k.upper()}

    def get_by_group(self) -> dict[str, dict[str, float]]:
        """Group params by prefix (e.g., ATC_, BATT_, etc.)."""
        groups: dict[str, dict[str, float]] = {}
        for name, value in sorted(self._params.items()):
            prefix = name.split("_")[0] if "_" in name else "OTHER"
            if prefix not in groups:
                groups[prefix] = {}
            groups[prefix][name] = value
        return groups
