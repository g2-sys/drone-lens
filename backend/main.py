"""DroneLens backend entry point."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from core.config import init_config, get_config
from core.mavlink_manager import init_mavlink_manager
from core.vehicle_state import get_vehicle_state
from utils.jetson_power import JetsonPower
from services.telemetry_service import TelemetryService
from services.mission_service import MissionService
from services.param_service import ParamService
from services.fence_service import FenceService
from services.rally_service import RallyService
from services.calibration_service import CalibrationService
from services.log_service import LogService
from services.dataflash_stream_service import DataflashStreamService
from services.joystick_service import JoystickService
from services.video_service import VideoService
from services.gimbal_service import GimbalService
from api.ws_telemetry import router as ws_telemetry_router, telemetry_broadcast_loop, set_joystick_service
from api.routes_command import router as command_router
from api.routes_status import router as status_router
from api.routes_mission import router as mission_router, set_mission_service
from api.routes_params import router as params_router, set_param_service
from api.routes_fence import router as fence_router, set_fence_service
from api.routes_rally import router as rally_router, set_rally_service
from api.routes_calibration import router as calibration_router, set_calibration_service
from api.routes_logs import router as logs_router, set_log_service, set_dataflash_stream_service
from api.routes_video import router as video_router, ws_router as video_ws_router, set_video_service
from api.routes_gimbal import router as gimbal_router, set_gimbal_service
from api.routes_messages import router as messages_router, set_messages_service

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("dronelens")


class SPAStaticFiles(StaticFiles):
    """Static files with SPA history fallback.

    The frontend router uses HTML5 history mode (clean URLs like /plan), so a hard
    reload requests that path from the server. Serve index.html for any unmatched,
    non-API path so the Vue router can resolve the route client-side.
    """

    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code == 404 and not path.startswith("api"):
                return await super().get_response("index.html", scope)
            raise


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown lifecycle."""
    config = get_config()

    # Initialize MAVLink connection
    mav_manager = init_mavlink_manager(config.mavlink)
    try:
        mav_manager.connect()
    except Exception:
        logger.error(
            "Failed to connect to MAVLink at %s. "
            "Continuing without connection — will retry on requests.",
            config.mavlink.connection,
        )

    # Start telemetry service
    telemetry_svc = TelemetryService(mav_manager)
    set_messages_service(telemetry_svc)
    if mav_manager.is_connected:
        telemetry_svc.start()

    # Initialize mission service
    mission_svc = MissionService(mav_manager)
    set_mission_service(mission_svc)

    # Initialize param service
    param_svc = ParamService(mav_manager)
    set_param_service(param_svc)
    param_svc.load_cache()

    # Initialize fence service
    fence_svc = FenceService(mav_manager, param_svc)
    set_fence_service(fence_svc)

    # Initialize rally service
    rally_svc = RallyService(mav_manager, param_svc)
    set_rally_service(rally_svc)

    # Initialize calibration service
    cal_svc = CalibrationService(mav_manager)
    set_calibration_service(cal_svc)
    if mav_manager.is_connected:
        cal_svc.register_handlers()

    # Initialize log service
    log_svc = LogService(mav_manager)
    set_log_service(log_svc)

    # Initialize dataflash streaming service (captures the FC log to the Jetson)
    dataflash_svc = DataflashStreamService(mav_manager)
    set_dataflash_stream_service(dataflash_svc)
    if mav_manager.is_connected:
        dataflash_svc.start()

    # Initialize joystick service
    joystick_svc = JoystickService(mav_manager)
    set_joystick_service(joystick_svc)

    # Initialize video service
    video_svc = VideoService(config.video)
    set_video_service(video_svc)

    # Initialize gimbal service
    gimbal_svc = GimbalService(config.gimbal)
    set_gimbal_service(gimbal_svc)

    # Companion computer (Jetson) power monitor + link data-rate, updated at 1 Hz.
    jetson_power = JetsonPower()

    async def system_stats_loop() -> None:
        vs = get_vehicle_state()
        prev_rx = mav_manager.rx_count
        while True:
            await asyncio.sleep(1.0)
            w = jetson_power.read_watts()
            vs.jetson_power = round(w, 1) if w is not None else 0.0
            cur_rx = mav_manager.rx_count
            vs.link_msg_rate = float(max(0, cur_rx - prev_rx))
            prev_rx = cur_rx

    # Start background tasks
    tasks = []
    if mav_manager.is_connected:
        tasks.append(asyncio.create_task(mav_manager.start()))
    tasks.append(asyncio.create_task(telemetry_broadcast_loop()))
    tasks.append(asyncio.create_task(joystick_svc.start_override_loop()))
    tasks.append(asyncio.create_task(system_stats_loop()))
    if config.gimbal.enabled:
        await gimbal_svc.start()

    logger.info("DroneLens backend started on %s:%d", config.server.host, config.server.port)

    yield

    # Shutdown
    await joystick_svc.stop()
    await gimbal_svc.stop()
    await dataflash_svc.stop()  # safe even if never started (cancels its own task)
    for task in tasks:
        task.cancel()
    if mav_manager.is_connected:
        await mav_manager.stop()
    logger.info("DroneLens backend stopped")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    # Load config before creating app
    init_config()

    app = FastAPI(
        title="DroneLens",
        description="Lean web GCS for ArduPilot drones",
        version="0.1.0",
        lifespan=lifespan,
    )

    # CORS — allow the frontend dev server
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # API routes
    app.include_router(ws_telemetry_router)
    app.include_router(command_router)
    app.include_router(status_router)
    app.include_router(mission_router)
    app.include_router(params_router)
    app.include_router(fence_router)
    app.include_router(rally_router)
    app.include_router(calibration_router)
    app.include_router(logs_router)
    app.include_router(video_router)
    app.include_router(video_ws_router)
    app.include_router(gimbal_router)
    app.include_router(messages_router)

    # Serve built frontend (if it exists)
    frontend_dist = Path(__file__).parent.parent / "frontend" / "dist"
    if frontend_dist.is_dir():
        app.mount("/", SPAStaticFiles(directory=str(frontend_dist), html=True), name="frontend")

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    config = get_config()
    uvicorn.run(
        "main:app",
        host=config.server.host,
        port=config.server.port,
        reload=False,
        log_level="info",
    )
