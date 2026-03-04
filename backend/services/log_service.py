"""Log service — list, download and parse DataFlash logs via MAVLink."""

from __future__ import annotations

import asyncio
import logging
import struct
import time
from dataclasses import dataclass, field
from pathlib import Path

from pymavlink import mavutil

from core.mavlink_manager import MAVLinkManager

logger = logging.getLogger("dronelens.logs")

PROTOCOL_TIMEOUT = 30.0
LOG_DIR = Path("/opt/dronelens/logs")


@dataclass
class LogEntry:
    log_id: int
    size: int  # bytes
    time_utc: int  # unix timestamp
    num_logs: int = 0

    def to_dict(self) -> dict:
        return {
            "id": self.log_id,
            "size": self.size,
            "size_mb": round(self.size / (1024 * 1024), 2),
            "time_utc": self.time_utc,
            "num_logs": self.num_logs,
        }


@dataclass
class LogDownloadProgress:
    log_id: int = 0
    total_bytes: int = 0
    received_bytes: int = 0
    active: bool = False
    complete: bool = False
    error: str = ""

    @property
    def percent(self) -> float:
        if self.total_bytes == 0:
            return 0
        return min(100.0, (self.received_bytes / self.total_bytes) * 100)

    def to_dict(self) -> dict:
        return {
            "log_id": self.log_id,
            "total_bytes": self.total_bytes,
            "received_bytes": self.received_bytes,
            "percent": round(self.percent, 1),
            "active": self.active,
            "complete": self.complete,
            "error": self.error,
        }


class LogService:
    def __init__(self, mav_manager: MAVLinkManager):
        self.mav = mav_manager
        self._log_list: list[LogEntry] = []
        self.download_progress = LogDownloadProgress()

    @property
    def log_list(self) -> list[LogEntry]:
        return self._log_list

    async def fetch_log_list(self) -> list[LogEntry]:
        """Request list of available logs from vehicle."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        # Request log list
        conn.mav.log_request_list_send(
            conn.target_system, conn.target_component,
            0, 0xFFFF,  # All logs
        )

        logs: dict[int, LogEntry] = {}
        loop = asyncio.get_event_loop()
        deadline = time.time() + PROTOCOL_TIMEOUT

        while time.time() < deadline:
            msg = await loop.run_in_executor(
                None,
                lambda: conn.recv_match(type="LOG_ENTRY", blocking=True, timeout=1.0),
            )
            if msg is not None:
                entry = LogEntry(
                    log_id=msg.id,
                    size=msg.size,
                    time_utc=msg.time_utc,
                    num_logs=msg.num_logs,
                )
                logs[msg.id] = entry
                deadline = time.time() + 3.0  # Reset timeout on each entry

                # Check if we got all logs
                if msg.num_logs > 0 and len(logs) >= msg.num_logs:
                    break
            else:
                if len(logs) > 0:
                    break

        self._log_list = sorted(logs.values(), key=lambda e: e.log_id, reverse=True)
        logger.info("Fetched %d log entries", len(self._log_list))
        return self._log_list

    async def download_log(self, log_id: int) -> Path:
        """Download a specific log file from vehicle."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")

        # Find log entry for size info
        entry = None
        for e in self._log_list:
            if e.log_id == log_id:
                entry = e
                break

        total_size = entry.size if entry else 0

        self.download_progress = LogDownloadProgress(
            log_id=log_id,
            total_bytes=total_size,
            active=True,
        )

        LOG_DIR.mkdir(parents=True, exist_ok=True)
        out_path = LOG_DIR / f"log_{log_id:04d}.bin"

        # Request log data
        offset = 0
        chunk_size = 90  # MAVLink LOG_DATA payload size
        data_buffer = bytearray()

        conn.mav.log_request_data_send(
            conn.target_system, conn.target_component,
            log_id, offset, 0xFFFFFFFF,  # Request all data
        )

        loop = asyncio.get_event_loop()
        last_recv = time.time()

        while True:
            msg = await loop.run_in_executor(
                None,
                lambda: conn.recv_match(type="LOG_DATA", blocking=True, timeout=1.0),
            )

            if msg is not None and msg.id == log_id:
                # Append data at correct offset
                ofs = msg.ofs
                count = msg.count
                if ofs == len(data_buffer):
                    data_buffer.extend(msg.data[:count])
                elif ofs > len(data_buffer):
                    # Gap — pad with zeros (will re-request)
                    data_buffer.extend(b'\x00' * (ofs - len(data_buffer)))
                    data_buffer.extend(msg.data[:count])

                self.download_progress.received_bytes = len(data_buffer)
                last_recv = time.time()

                # Log progress every 100KB
                if len(data_buffer) % (100 * 1024) < chunk_size:
                    logger.info(
                        "Log %d: %.1f%% (%d/%d bytes)",
                        log_id,
                        self.download_progress.percent,
                        len(data_buffer),
                        total_size,
                    )

                # Check if complete
                if count < chunk_size:
                    break
                if total_size > 0 and len(data_buffer) >= total_size:
                    break
            else:
                if time.time() - last_recv > 5.0:
                    if len(data_buffer) == 0:
                        self.download_progress.error = "Download timeout"
                        self.download_progress.active = False
                        raise TimeoutError(f"Timeout downloading log {log_id}")
                    break

        # Write to file
        out_path.write_bytes(data_buffer)
        self.download_progress.complete = True
        self.download_progress.active = False
        self.download_progress.received_bytes = len(data_buffer)

        logger.info("Log %d saved to %s (%d bytes)", log_id, out_path, len(data_buffer))
        return out_path

    def erase_all_logs(self) -> None:
        """Erase all logs on vehicle."""
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")
        conn.mav.log_erase_send(
            conn.target_system, conn.target_component,
        )
        self._log_list = []
        logger.info("Erase all logs command sent")

    def get_local_logs(self) -> list[dict]:
        """List locally downloaded log files."""
        if not LOG_DIR.exists():
            return []
        logs = []
        for f in sorted(LOG_DIR.glob("log_*.bin"), reverse=True):
            logs.append({
                "filename": f.name,
                "size": f.stat().st_size,
                "size_mb": round(f.stat().st_size / (1024 * 1024), 2),
                "path": str(f),
            })
        return logs

    def get_local_log_path(self, log_id: int) -> Path | None:
        """Get path to locally downloaded log."""
        path = LOG_DIR / f"log_{log_id:04d}.bin"
        return path if path.exists() else None

    async def parse_log_fields(self, log_id: int, fields: list[str]) -> dict[str, list]:
        """Parse specific fields from a downloaded log.

        Returns dict of field_name -> list of (timestamp, value) pairs.
        This uses pymavlink's DFReader for DataFlash binary log parsing.
        """
        path = self.get_local_log_path(log_id)
        if path is None:
            raise FileNotFoundError(f"Log {log_id} not downloaded locally")

        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._parse_log_sync, path, fields)

    @staticmethod
    def _parse_log_sync(path: Path, fields: list[str]) -> dict[str, list]:
        """Synchronous log parsing using DFReader."""
        from pymavlink import DFReader

        result: dict[str, list] = {f: [] for f in fields}

        try:
            log = DFReader.DFReader_binary(str(path))
        except Exception as e:
            logger.exception("Failed to open log file %s", path)
            raise ValueError(f"Failed to parse log: {e}")

        # Map field requests to msg_type.field_name format
        # e.g., "ATT.Roll", "BARO.Alt", "PID.P" etc.
        field_map: dict[str, tuple[str, str]] = {}
        for f in fields:
            if "." in f:
                msg_type, field_name = f.split(".", 1)
                field_map[f] = (msg_type, field_name)

        while True:
            msg = log.recv_msg()
            if msg is None:
                break

            msg_type = msg.get_type()
            timestamp = getattr(msg, "TimeUS", 0) / 1e6  # Convert to seconds

            for field_key, (mt, fn) in field_map.items():
                if msg_type == mt:
                    value = getattr(msg, fn, None)
                    if value is not None:
                        result[field_key].append([timestamp, float(value)])

        return result
