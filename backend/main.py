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
from services.tracking.tracking_service import TrackingService


class SPAStaticFiles(StaticFiles):
    """StaticFiles that falls back to index.html for unknown paths, so hard loads
    / refreshes of client-side routes (/video, /fence, ...) work under vue-router's
    history mode instead of 404ing."""

    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code == 404:
                return await super().get_response("index.html", scope)
            raise

from api.routes_calibration import router as calibration_router
from api.routes_calibration import set_calibration_service
from api.routes_command import router as command_router
from api.routes_fence import router as fence_router
from api.routes_fence import set_fence_service
from api.routes_gimbal import router as gimbal_router
from api.routes_gimbal import set_gimbal_service
from api.routes_logs import router as logs_router
from api.routes_logs import set_log_service
from api.routes_mission import router as mission_router
from api.routes_mission import set_mission_service
from api.routes_params import router as params_router
from api.routes_params import set_param_service
from api.routes_recorder import router as recorder_router
from api.routes_recorder import set_recorder_service
from api.routes_status import router as status_router
from api.routes_tracking import router as tracking_router
from api.routes_tracking import set_tracking_service
from api.routes_video import router as video_router
from api.routes_video import set_video_service
from api.routes_video import ws_router as video_ws_router
from api.ws_telemetry import router as ws_telemetry_router
from api.ws_telemetry import set_joystick_service, telemetry_broadcast_loop
from core.config import get_config, init_config
from core.mavlink_manager import init_mavlink_manager
from services.calibration_service import CalibrationService
from services.fence_service import FenceService
from services.gimbal_service import GimbalService
from services.joystick_service import JoystickService
from services.log_service import LogService
from services.mission_service import MissionService
from services.param_service import ParamService
from services.recorder_service import RecorderService
from services.telemetry_service import TelemetryService
from services.video_recorder import VideoRecorder
from services.video_service import VideoService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("dronelens")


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

    # Initialize calibration service
    cal_svc = CalibrationService(mav_manager)
    set_calibration_service(cal_svc)
    if mav_manager.is_connected:
        cal_svc.register_handlers()

    # Initialize log service
    log_svc = LogService(mav_manager)
    set_log_service(log_svc)

    # Initialize joystick service
    joystick_svc = JoystickService(mav_manager)
    set_joystick_service(joystick_svc)

    # Initialize video service
    video_svc = VideoService(config.video)
    set_video_service(video_svc)

    # Initialize gimbal service
    gimbal_svc = GimbalService(config.gimbal)
    set_gimbal_service(gimbal_svc)

    # Initialize flight-data recorder (nav + SIYI camera + video)
    video_recorder = VideoRecorder(config.video)
    recorder_svc = RecorderService(mav_manager, gimbal_svc, video_recorder, config.recorder)
    set_recorder_service(recorder_svc)
    if mav_manager.is_connected:
        recorder_svc.start()

    # Initialize gimbal auto-track (follows click-and-track's target)
    tracking_svc = TrackingService(config.tracking, gimbal_svc)
    set_tracking_service(tracking_svc)
    if config.tracking.enabled:
        tracking_svc.start()

    # Start background tasks
    tasks = []
    if mav_manager.is_connected:
        tasks.append(asyncio.create_task(mav_manager.start()))
    tasks.append(asyncio.create_task(telemetry_broadcast_loop()))
    tasks.append(asyncio.create_task(joystick_svc.start_override_loop()))
    if config.gimbal.enabled:
        tasks.append(asyncio.create_task(gimbal_svc.start_poll_loop()))

    # Feed the gimbal's live zoom into the tracker so its pixel->angle scaling
    # (FOV) matches the real camera. Without this it assumes config.tracking.zoom
    # (1x / ~57 deg) even at 30x (~2 deg), making the PID look wildly off.
    async def _sync_tracker_zoom() -> None:
        while True:
            try:
                cam = gimbal_svc.get_camera_state()
                if cam.get("zoom_age") is not None:  # only if we have a real reading
                    tracking_svc.set_zoom(cam["zoom"])
            except Exception:
                logger.exception("Error syncing tracker zoom")
            await asyncio.sleep(0.5)

    if config.tracking.enabled and config.gimbal.enabled:
        tasks.append(asyncio.create_task(_sync_tracker_zoom()))

    logger.info("DroneLens backend started on %s:%d", config.server.host, config.server.port)

    yield

    # Shutdown
    await joystick_svc.stop()
    await gimbal_svc.stop()
    await recorder_svc.close()
    await tracking_svc.stop()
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
    app.include_router(calibration_router)
    app.include_router(logs_router)
    app.include_router(video_router)
    app.include_router(video_ws_router)
    app.include_router(gimbal_router)
    app.include_router(recorder_router)
    app.include_router(tracking_router)

    # Serve built frontend (if it exists)
    frontend_dist = Path(__file__).parent.parent / "frontend" / "dist"
    if frontend_dist.is_dir():
        app.mount("/", StaticFiles(directory=str(frontend_dist), html=True), name="frontend")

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
