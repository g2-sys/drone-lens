"""Stream the FC's DataFlash log to the companion (Jetson) over MAVLink.

An async port of the standalone ``df_logger.py`` kit, riding the shared
``MAVLinkManager`` (no second MAVLink client). ArduPilot's MAVLink logging
backend (``LOG_BACKEND_TYPE`` with the MAVLink bit) streams the dataflash log as
numbered 200-byte ``REMOTE_LOG_DATA_BLOCK`` frames. This service captures them
into one clean ``.BIN`` per flight, so the log is already local on the Jetson —
downloadable for lab analysis *and* graphable instantly in the field.

Design (matches df_logger.py): the FC numbers blocks continuously for the whole
power session (they do NOT reset per arm), so capture is arm/disarm driven:
  * DISARMED: tell the FC to STOP streaming.
  * On ARM: STOP then START so the FC restarts transfer at block 0; capture into
    a temp file, re-basing offsets to the first block seen (so the .BIN starts at
    byte 0 with its FMT headers).
  * On DISARM: finalize to ``<n>-<HHMM>-<M-D-YYYY>.BIN`` (persistent counter).
  * ACK received blocks, NACK gaps so the FC retransmits.

The service is always-on but only produces files when the FC is actually
streaming (i.e. ``LOG_BACKEND_TYPE`` includes the MAVLink bit) — the param, set
from the UI, controls whether blocks flow; this service just captures whatever
arrives.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import logging
import os
import time
from pathlib import Path

from pymavlink import mavutil

from core.config import get_config
from core.mavlink_manager import MAVLinkManager

logger = logging.getLogger("dronelens.dataflash")

BLOCK = 200
START = mavutil.mavlink.MAV_REMOTE_LOG_DATA_BLOCK_START
STOP = mavutil.mavlink.MAV_REMOTE_LOG_DATA_BLOCK_STOP
ARMED_FLAG = mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED
ACK, NACK = 1, 0


def next_flight_number(logdir: Path) -> int:
    """Persistent flight counter, incremented only for real (armed) flights."""
    cfile = logdir / "flight_counter.txt"
    n = 0
    if cfile.exists() and cfile.stat().st_size:
        try:
            n = int(cfile.read_text().strip())
        except ValueError:
            n = 0
    n += 1
    tmp = cfile.with_suffix(".txt.tmp")
    with open(tmp, "w") as f:
        f.write(str(n))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, cfile)
    return n


class LogFile:
    """A flight being captured to a temp path, offsets re-based to ``base`` seqno."""

    def __init__(self, tmp_path: Path):
        self.path = tmp_path
        self.opened_dt = datetime.datetime.now()  # ~arm time; used for the name
        self.fh = open(tmp_path, "wb")  # noqa: SIM115 — held open for the flight's lifetime
        self.base: int | None = None  # first seqno seen -> maps to byte 0
        self.have: set[int] = set()   # relative offsets written
        self.highest = -1

    def write_block(self, seq: int, data: bytes) -> None:
        if self.base is None:
            self.base = seq
        off = seq - self.base
        if off < 0:
            return
        self.fh.seek(off * BLOCK)
        self.fh.write(data)
        self.have.add(off)
        if off > self.highest:
            self.highest = off
        if self.highest % 500 == 0:
            self.fh.flush()

    def missing_abs(self, limit: int) -> list[int]:
        """Missing seqnos (absolute) in the current file, for retransmit NACKs."""
        if self.base is None:
            return []
        out: list[int] = []
        for off in range(self.highest + 1):
            if off not in self.have:
                out.append(off + self.base)
                if len(out) >= limit:
                    break
        return out

    def close(self) -> None:
        try:
            self.fh.flush()
            os.fsync(self.fh.fileno())
            self.fh.close()
        except Exception:
            pass


class DataflashStreamService:
    """Arm-driven capture of the FC dataflash stream into per-flight .BIN files."""

    def __init__(self, mav_manager: MAVLinkManager):
        self.mav = mav_manager
        self._log_dir = Path(get_config().logs.storage_path)
        self._pending = self._log_dir / ".pending.BIN"

        self.armed: bool | None = None  # None until first FC heartbeat
        self.log: LogFile | None = None

        # The autopilot's real (system, component). pymavlink's wait_heartbeat can
        # latch target_component=0, but dataflash-over-MAVLink must be addressed to
        # the autopilot's actual component (usually 1) — MANUAL gotcha #1. We learn
        # it from the autopilot's own heartbeat and target that.
        self._fc_sys: int | None = None
        self._fc_comp: int | None = None

        self._task: asyncio.Task | None = None
        self._running = False

        # housekeeping timers (monotonic-ish wall clock, matching df_logger)
        self._last_start = 0.0
        self._last_nack = 0.0
        self._last_block = 0.0
        self._last_stop = 0.0

        # status
        self._blocks_seen = 0  # total across session (for a "streaming seen" hint)
        self._last_saved: str | None = None

    # ----- lifecycle -------------------------------------------------------

    def start(self) -> None:
        """Register handlers and launch the housekeeping loop."""
        self._log_dir.mkdir(parents=True, exist_ok=True)
        if self._pending.exists():
            with contextlib.suppress(OSError):
                self._pending.unlink()
        self.mav.register_handler("HEARTBEAT", self._on_heartbeat)
        self.mav.register_handler("REMOTE_LOG_DATA_BLOCK", self._on_block)
        self._running = True
        self._task = asyncio.create_task(self._housekeeping())
        logger.info("Dataflash stream service started -> %s", self._log_dir)

    async def stop(self) -> None:
        """Stop streaming, finalize any open flight, unregister handlers."""
        self._running = False
        if self._task:
            self._task.cancel()
            self._task = None
        self.mav.unregister_handler("HEARTBEAT", self._on_heartbeat)
        self.mav.unregister_handler("REMOTE_LOG_DATA_BLOCK", self._on_block)
        self._stop_stream()
        if self.log is not None:
            self._finalize()
        logger.info("Dataflash stream service stopped")

    def status(self) -> dict:
        return {
            "linked": self.mav.is_connected,
            "armed": bool(self.armed),
            "recording": self.log is not None,
            "blocks": (self.log.highest + 1) if self.log else 0,
            "bytes": (self.log.highest + 1) * BLOCK if self.log and self.log.highest >= 0 else 0,
            "blocks_seen": self._blocks_seen,
            "last_saved": self._last_saved,
            "fc_target": None if self._fc_comp is None else [self._fc_sys, self._fc_comp],
        }

    # ----- MAVLink helpers -------------------------------------------------

    def _target(self) -> tuple | None:
        conn = self.mav.connection
        if conn is None:
            return None
        ts = self._fc_sys if self._fc_sys is not None else conn.target_system
        tc = self._fc_comp if self._fc_comp is not None else conn.target_component
        return conn, ts, tc

    def _send(self, seqno: int, status: int) -> None:
        t = self._target()
        if t is None:
            return
        conn, ts, tc = t
        try:
            conn.mav.remote_log_block_status_send(ts, tc, seqno, status)
        except Exception:
            logger.exception("remote_log_block_status_send failed")

    def _stop_stream(self) -> None:
        for _ in range(3):
            self._send(STOP, 1)

    # ----- message handlers (run on the receive-loop / event-loop thread) --

    def _on_heartbeat(self, msg) -> None:
        if self.mav.connection is None:
            return
        # Only a real autopilot heartbeat drives arm state / target; ignore the
        # GCS + companion heartbeats that also cross the shared link.
        if getattr(msg, "autopilot", None) == mavutil.mavlink.MAV_AUTOPILOT_INVALID:
            return
        if getattr(msg, "type", None) == mavutil.mavlink.MAV_TYPE_GCS:
            return
        # Learn the autopilot's real (system, component) and address it there.
        self._fc_sys = msg.get_srcSystem()
        self._fc_comp = msg.get_srcComponent()

        na = bool(msg.base_mode & ARMED_FLAG)
        if na and not self.armed:  # ---- ARM ----
            self._stop_stream()
            # Force the housekeeping loop to (re)send START immediately so the FC
            # restarts its transfer at block 0. We can't sleep in a sync handler,
            # so let the loop drive START on its next tick.
            self._last_start = 0.0
            self._last_block = time.time()
            self.armed = True
            logger.info("ARM -> starting new dataflash capture")
        elif self.armed and not na:  # ---- DISARM ----
            self._stop_stream()
            if self.log is not None:
                self._finalize()
            self.armed = False
            logger.info("DISARM -> dataflash flight closed")

    def _on_block(self, msg) -> None:
        if not self.armed:
            return  # ignore stray blocks while disarmed
        self._blocks_seen += 1
        self._last_block = time.time()
        if self.log is None:
            self.log = LogFile(self._pending)
        self.log.write_block(msg.seqno, bytes(bytearray(msg.data)))
        self._send(msg.seqno, ACK)

    # ----- housekeeping ----------------------------------------------------

    async def _housekeeping(self) -> None:
        """Periodic START (stall recovery), NACK retransmit, and disarmed STOP."""
        while self._running:
            try:
                if self.mav.connection is not None:
                    now = time.time()
                    if self.armed:
                        if now - self._last_block > 1.0 and now - self._last_start >= 1.0:
                            self._send(START, 1)  # stall recovery / restart at 0
                            self._last_start = now
                        if self.log is not None and now - self._last_nack > 0.4:
                            for s in self.log.missing_abs(20):
                                self._send(s, NACK)
                            self._last_nack = now
                    else:
                        if now - self._last_stop >= 2.0:
                            self._stop_stream()  # keep FC quiet while disarmed
                            self._last_stop = now
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Error in dataflash housekeeping")
            await asyncio.sleep(0.2)

    # ----- finalize --------------------------------------------------------

    def _finalize(self) -> None:
        """Promote the captured flight to a numbered .BIN (or drop if empty)."""
        log = self.log
        self.log = None
        if log is None:
            return
        log.close()
        if log.highest < 0:
            with contextlib.suppress(OSError):
                os.remove(log.path)
            return
        n = next_flight_number(self._log_dir)
        dt = log.opened_dt
        # <n>-<HHMM>-<M-D-YYYY>.BIN  (no ':' -> Windows/NTFS-safe)
        name = f"{n}-{dt.hour:02d}{dt.minute:02d}-{dt.month}-{dt.day}-{dt.year}.BIN"
        os.replace(log.path, self._log_dir / name)
        self._last_saved = name
        logger.info("Flight %d saved -> %s (%d blocks)", n, name, log.highest + 1)
