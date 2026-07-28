"""REST endpoints for log management."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from services.dataflash_stream_service import DataflashStreamService
from services.log_service import LogService

logger = logging.getLogger("dronelens.api.logs")
router = APIRouter(prefix="/api/logs", tags=["logs"])

_service: LogService | None = None
_stream_service: DataflashStreamService | None = None


def set_log_service(service: LogService):
    global _service
    _service = service


def set_dataflash_stream_service(service: DataflashStreamService):
    global _stream_service
    _stream_service = service


def _svc() -> LogService:
    if _service is None:
        raise HTTPException(status_code=503, detail="Log service not initialized")
    return _service


def _stream() -> DataflashStreamService:
    if _stream_service is None:
        raise HTTPException(status_code=503, detail="Dataflash stream service not initialized")
    return _stream_service


class LogParseRequest(BaseModel):
    fields: list[str]  # e.g., ["ATT.Roll", "ATT.Pitch", "BARO.Alt", "PID.P"]


@router.get("")
async def list_logs():
    """Fetch log list from vehicle."""
    try:
        logs = await _svc().fetch_log_list()
        return {
            "count": len(logs),
            "logs": [e.to_dict() for e in logs],
        }
    except (ConnectionError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.get("/local")
async def list_local_logs():
    """List locally stored log files (FC-pulled + Jetson-streamed)."""
    return {"logs": _svc().get_local_logs()}


@router.get("/stream/status")
async def stream_status():
    """Live status of the companion DataFlash streaming capture."""
    return _stream().status()


@router.get("/local/{filename}/file")
async def get_local_log_file(filename: str):
    """Serve any locally stored log file by name (streamed or downloaded)."""
    path = _svc().get_local_log_path_by_name(filename)
    if path is None:
        raise HTTPException(status_code=404, detail=f"Log {filename} not found locally")
    return FileResponse(path, filename=path.name, media_type="application/octet-stream")


@router.delete("/local/{filename}")
async def delete_local_log(filename: str):
    """Delete a locally stored log file by name."""
    if not _svc().delete_local_log(filename):
        raise HTTPException(status_code=404, detail=f"Log {filename} not found locally")
    return {"status": "ok", "filename": filename}


@router.post("/local/{filename}/parse")
async def parse_local_log(filename: str, req: LogParseRequest):
    """Parse fields from any locally stored log by name, for instant graphing."""
    try:
        data = await _svc().parse_log_fields_by_name(filename, req.fields)
        return {
            "filename": filename,
            "fields": {
                name: {"count": len(values), "data": values}
                for name, values in data.items()
            },
        }
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{log_id}/download")
async def download_log(log_id: int):
    """Download a log from the vehicle to local storage."""
    try:
        path = await _svc().download_log(log_id)
        return {
            "status": "ok",
            "log_id": log_id,
            "path": str(path),
            "size": path.stat().st_size,
        }
    except (ConnectionError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.get("/{log_id}/progress")
async def download_progress(log_id: int):
    """Get current download progress."""
    return _svc().download_progress.to_dict()


@router.get("/{log_id}/file")
async def get_log_file(log_id: int):
    """Serve a locally downloaded log file."""
    path = _svc().get_local_log_path(log_id)
    if path is None:
        raise HTTPException(status_code=404, detail=f"Log {log_id} not found locally")
    return FileResponse(path, filename=path.name, media_type="application/octet-stream")


@router.post("/{log_id}/parse")
async def parse_log(log_id: int, req: LogParseRequest):
    """Parse specific fields from a downloaded log for graphing."""
    try:
        data = await _svc().parse_log_fields(log_id, req.fields)
        return {
            "log_id": log_id,
            "fields": {
                name: {"count": len(values), "data": values}
                for name, values in data.items()
            },
        }
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/erase")
async def erase_all_logs():
    """Erase all logs on the vehicle."""
    try:
        _svc().erase_all_logs()
        return {"status": "ok", "message": "All logs erased"}
    except ConnectionError as e:
        raise HTTPException(status_code=503, detail=str(e))
