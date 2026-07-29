"""Shared fixtures: a fake ArduPilot-style param server + a live MAVLinkManager.

These are integration fixtures — they bind a loopback TCP port and run the real
receive loop, so the param tests exercise the actual message plumbing rather than a
mock. See `test_params_integration.py`.
"""
from __future__ import annotations

import asyncio
import socket
import threading
import time

import pytest
import pytest_asyncio
from pymavlink import mavutil

from core.config import MAVLinkConfig
from core.mavlink_manager import MAVLinkManager

REAL32 = mavutil.mavlink.MAV_PARAM_TYPE_REAL32
INT32 = mavutil.mavlink.MAV_PARAM_TYPE_INT32

N_FLOAT = 240
DROP_EVERY = 7  # drop every Nth PARAM_VALUE in the bulk stream to force gap-fill
INT_PARAMS = {"FLTMODE1": 5, "SR0_POSITION": 4}  # integer-typed params


def build_params() -> dict[str, list]:
    """The vehicle's param table: name -> [value, mav_param_type, index]."""
    params: dict[str, list] = {}
    idx = 0
    for i in range(N_FLOAT):
        params[f"PARAM_{i:03d}"] = [float(i) * 1.5, REAL32, idx]
        idx += 1
    for name, val in INT_PARAMS.items():
        params[name] = [float(val), INT32, idx]
        idx += 1
    return params


def _pid(msg) -> str:
    pid = msg.param_id
    if isinstance(pid, bytes):
        pid = pid.decode("utf-8", "ignore")
    return pid.rstrip("\x00")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _serve(port: int, stop: threading.Event) -> None:
    """Minimal ArduPilot-like param server on tcpin:port.

    Streams the param list on PARAM_REQUEST_LIST (dropping every Nth to simulate a
    lossy link), answers PARAM_REQUEST_READ (by index or name), stores and echoes back
    PARAM_SET, and floods ~50 Hz ATTITUDE so the receive loop is under contention.
    """
    conn = mavutil.mavlink_connection(
        f"tcpin:127.0.0.1:{port}", source_system=1, source_component=1,
    )
    params = build_params()
    total = len(params)
    by_index = {v[2]: k for k, v in params.items()}

    last_hb = last_att = 0.0
    while not stop.is_set():
        try:
            now = time.time()
            if now - last_hb > 1.0:
                conn.mav.heartbeat_send(
                    mavutil.mavlink.MAV_TYPE_QUADROTOR,
                    mavutil.mavlink.MAV_AUTOPILOT_ARDUPILOTMEGA, 0, 0, 0,
                )
                last_hb = now
            if now - last_att > 0.02:
                conn.mav.attitude_send(int(now * 1000) & 0xFFFFFFFF, 0.0, 0.0, 0.0, 0, 0, 0)
                last_att = now

            msg = conn.recv_match(blocking=True, timeout=0.02)
            if msg is None:
                continue
            t = msg.get_type()
            if t == "PARAM_REQUEST_LIST":
                for i in range(total):
                    if i % DROP_EVERY == DROP_EVERY - 1:
                        continue  # simulate packet loss
                    val, ptype, pidx = params[by_index[i]]
                    conn.mav.param_value_send(by_index[i].encode(), val, ptype, total, pidx)
            elif t == "PARAM_REQUEST_READ":
                name = by_index.get(msg.param_index) if msg.param_index >= 0 else _pid(msg)
                if name in params:
                    val, ptype, pidx = params[name]
                    conn.mav.param_value_send(name.encode(), val, ptype, total, pidx)
            elif t == "PARAM_SET":
                name = _pid(msg)
                if name in params:
                    params[name][0] = msg.param_value
                    val, ptype, pidx = params[name]
                    conn.mav.param_value_send(name.encode(), val, ptype, total, pidx)
        except Exception:
            if stop.is_set():
                break
            # Client dropped mid-test; keep serving until told to stop.
            time.sleep(0.05)


@pytest.fixture
def fake_fc():
    """Start the fake FC on a free port; yield the port; tear the thread down."""
    port = _free_port()
    stop = threading.Event()
    t = threading.Thread(target=_serve, args=(port, stop), daemon=True)
    t.start()
    time.sleep(0.3)  # let the listener come up
    yield port
    stop.set()
    t.join(timeout=2.0)


@pytest_asyncio.fixture
async def mav_manager(fake_fc):
    """A connected MAVLinkManager with its real receive/heartbeat loops running."""
    cfg = MAVLinkConfig(
        connection=f"tcp:127.0.0.1:{fake_fc}", source_system=255, source_component=190,
    )
    mgr = MAVLinkManager(cfg)
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, mgr.connect)  # blocking wait_heartbeat
    await mgr.start()
    yield mgr
    await mgr.stop()


@pytest.fixture
def expected_params():
    return build_params()
