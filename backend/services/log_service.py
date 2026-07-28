"""Log service — list, download and parse DataFlash logs via MAVLink."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

from core.config import get_config
from core.mavlink_manager import MAVLinkManager

logger = logging.getLogger("dronelens.logs")

LIST_TIMEOUT = 8.0        # overall time to gather the log list
CHUNK = 90                # MAVLink LOG_DATA payload size
DL_STALL_TIMEOUT = 20.0   # abort a download after this long with no new bytes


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
        self._log_dir = Path(get_config().logs.storage_path)

    @property
    def log_list(self) -> list[LogEntry]:
        return self._log_list

    async def fetch_log_list(self) -> list[LogEntry]:
        """Request the list of available logs from the vehicle.

        Routed through the manager's single receive loop (Subscription) so
        LOG_ENTRY frames aren't stolen/dropped by a competing recv_match.
        """
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")
        ts, tc = conn.target_system, conn.target_component

        def entry_of(msg) -> LogEntry:
            return LogEntry(log_id=msg.id, size=msg.size, time_utc=msg.time_utc,
                            num_logs=msg.num_logs)

        logs: dict[int, LogEntry] = {}
        with self.mav.subscribe(["LOG_ENTRY"]) as sub:
            def send_all():
                conn.mav.log_request_list_send(ts, tc, 0, 0xFFFF)

            first = await sub.request_until(send_all, ("LOG_ENTRY",), timeout=LIST_TIMEOUT)
            if first is None:
                self._log_list = []
                logger.info("No log entries returned by vehicle")
                return []
            logs[first.id] = entry_of(first)
            num = first.num_logs or len(logs)

            # Drain the remaining entries; if the stream stalls, re-request the
            # whole list once, then give up (bounded — a rare dropped entry is ok).
            resent = False
            while num and len(logs) < num:
                msg = await sub.await_type(("LOG_ENTRY",), timeout=2.0)
                if msg is None:
                    if resent:
                        break
                    send_all()
                    resent = True
                    continue
                logs[msg.id] = entry_of(msg)

        self._log_list = sorted(logs.values(), key=lambda e: e.log_id, reverse=True)
        logger.info("Fetched %d log entries", len(self._log_list))
        return self._log_list

    async def download_log(self, log_id: int) -> Path:
        """Download a log from the vehicle over the LOG_DATA protocol.

        Routed through the Subscription (single receive loop) — no competing
        recv_match on the shared link. Chunks are collected by offset; gaps are
        re-requested; completion is contiguous coverage of the log size (or a
        short/empty final chunk marking EOF).
        """
        conn = self.mav.connection
        if conn is None:
            raise ConnectionError("Not connected")
        ts, tc = conn.target_system, conn.target_component

        entry = next((e for e in self._log_list if e.log_id == log_id), None)
        total_size = entry.size if entry else 0

        self.download_progress = LogDownloadProgress(
            log_id=log_id, total_bytes=total_size, active=True,
        )
        out_path = self._log_dir / f"log_{log_id:04d}.bin"

        chunks: dict[int, bytes] = {}
        final_end = total_size  # 0 until known; set by a short/empty final chunk

        def contiguous() -> int:
            end = 0
            while end in chunks:
                end += len(chunks[end])
            return end

        def request_from(off: int) -> None:
            conn.mav.log_request_data_send(ts, tc, log_id, off, 0xFFFFFFFF)

        try:
            with self.mav.subscribe(["LOG_DATA"]) as sub:
                request_from(0)
                last_progress = time.time()
                last_contig = 0
                while True:
                    msg = await sub.await_type(
                        ("LOG_DATA",), timeout=0.5, match=lambda m: m.id == log_id
                    )
                    if msg is not None:
                        cnt = int(msg.count)
                        if cnt == 0:
                            final_end = max(final_end, int(msg.ofs))
                        else:
                            chunks[int(msg.ofs)] = bytes(bytearray(msg.data)[:cnt])
                            if cnt < CHUNK:
                                final_end = int(msg.ofs) + cnt  # last chunk

                        contig = contiguous()
                        self.download_progress.received_bytes = contig
                        if contig > last_contig:
                            last_contig = contig
                            last_progress = time.time()

                        target = final_end or total_size
                        if target and contig >= target:
                            break
                    else:
                        # Silence: give up if stalled, else re-request from the gap.
                        if time.time() - last_progress > DL_STALL_TIMEOUT:
                            raise TimeoutError(f"Download stalled for log {log_id}")
                        request_from(contiguous())

            # Assemble the contiguous buffer and persist.
            data = bytearray()
            off = 0
            while off in chunks:
                data.extend(chunks[off])
                off += len(chunks[off])

            self._log_dir.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(data)
            self.download_progress.received_bytes = len(data)
            if not self.download_progress.total_bytes:
                self.download_progress.total_bytes = len(data)
            self.download_progress.complete = True
            self.download_progress.active = False
            logger.info("Log %d saved to %s (%d bytes)", log_id, out_path, len(data))
            return out_path
        except Exception as exc:
            self.download_progress.active = False
            if not self.download_progress.error:
                self.download_progress.error = str(exc)
            logger.exception("Log %d download failed", log_id)
            raise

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
        """List locally stored log files on the companion.

        Includes both logs pulled on-demand from the FC (``log_XXXX.bin``) and
        DataFlash logs streamed live to the Jetson by ``DataflashStreamService``
        (``<n>-<HHMM>-<M-D-YYYY>.BIN``). Identity is the ``filename`` (stable for
        both); ``log_id`` is filled only for the ``log_XXXX.bin`` form so the
        frontend can still mark a matching FC-list entry as already downloaded.
        """
        if not self._log_dir.exists():
            return []
        seen: dict[str, Path] = {}
        # Both patterns; a case-insensitive filesystem may return a file twice.
        for pattern in ("log_*.bin", "*.BIN"):
            for f in self._log_dir.glob(pattern):
                if not f.is_file() or f.name.startswith("."):
                    continue
                seen[f.name] = f
        logs = []
        for name, f in seen.items():
            log_id = None
            if name.startswith("log_") and name.lower().endswith(".bin"):
                try:
                    log_id = int(f.stem.split("_", 1)[1])
                except (IndexError, ValueError):
                    log_id = None
            st = f.stat()
            logs.append({
                "log_id": log_id,
                "filename": name,
                "size": st.st_size,
                "size_mb": round(st.st_size / (1024 * 1024), 2),
                "mtime": int(st.st_mtime),
                "path": str(f),
            })
        logs.sort(key=lambda e: e["mtime"], reverse=True)
        return logs

    def get_local_log_path(self, log_id: int) -> Path | None:
        """Get path to a log pulled on-demand from the FC (``log_XXXX.bin``)."""
        path = self._log_dir / f"log_{log_id:04d}.bin"
        return path if path.exists() else None

    def get_local_log_path_by_name(self, filename: str) -> Path | None:
        """Get path to a locally stored log by filename (traversal-safe)."""
        # Reject anything that isn't a bare filename in the log dir.
        if not filename or "/" in filename or "\\" in filename or filename.startswith("."):
            return None
        path = self._log_dir / filename
        if path.parent != self._log_dir or not path.is_file():
            return None
        return path

    def delete_local_log(self, filename: str) -> bool:
        """Delete a locally stored log by filename. Returns False if not found."""
        path = self.get_local_log_path_by_name(filename)
        if path is None:
            return False
        path.unlink()
        return True

    async def parse_log_fields(self, log_id: int, fields: list[str]) -> dict[str, list]:
        """Parse specific fields from a log pulled from the FC (``log_XXXX.bin``)."""
        path = self.get_local_log_path(log_id)
        if path is None:
            raise FileNotFoundError(f"Log {log_id} not downloaded locally")
        return await self._parse_path(path, fields)

    async def parse_log_fields_by_name(self, filename: str, fields: list[str]) -> dict[str, list]:
        """Parse specific fields from any locally stored log, by filename."""
        path = self.get_local_log_path_by_name(filename)
        if path is None:
            raise FileNotFoundError(f"Log {filename} not found locally")
        return await self._parse_path(path, fields)

    async def _parse_path(self, path: Path, fields: list[str]) -> dict[str, list]:
        """Parse fields from a local .BIN, off the event loop.

        Returns dict of field_name -> list of (timestamp, value) pairs, using
        pymavlink's DFReader for DataFlash binary log parsing.
        """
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
                    if value is None:
                        continue
                    try:
                        # Non-numeric columns (e.g. string fields) aren't graphable;
                        # skip the sample rather than aborting the whole parse.
                        result[field_key].append([timestamp, float(value)])
                    except (TypeError, ValueError):
                        continue

        return result
