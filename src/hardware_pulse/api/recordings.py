"""Local API for recordings, exports and history (Phase 13).

All routes use the existing local-control protection (loopback peer, Host and
Origin checks). Handlers that touch the disk are plain ``def`` so FastAPI runs
them in its threadpool, never on the event loop. Downloads are streamed by
``FileResponse`` from validated paths inside the library.
"""

from __future__ import annotations

from typing import Any, Callable

from fastapi import HTTPException, Request
from starlette.responses import FileResponse

from hardware_pulse.recording.library import DiskSpaceError, LibraryError
from hardware_pulse.recording.manager import RecordingStateError

MEDIA = {
    ".mid": "audio/midi",
    ".wav": "audio/wav",
    ".json": "application/json",
    ".jsonl": "application/x-ndjson",
}


def register_recording_routes(app: Any, require_local: Callable[[Request], None]) -> None:
    def manager() -> Any:
        value = getattr(app.state.composer, "recording_manager", None)
        if value is None:
            raise HTTPException(
                status_code=503,
                detail="Gravação desativada (PC_MUSIC_RECORDINGS_DIR=off ou indisponível).",
            )
        return value

    def guarded(call: Callable[[], Any]) -> Any:
        try:
            return call()
        except RecordingStateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except DiskSpaceError as exc:
            raise HTTPException(status_code=507, detail=str(exc)) from exc
        except LibraryError as exc:
            status = 404 if "inexistente" in str(exc) or "ausente" in str(exc) else 422
            raise HTTPException(status_code=status, detail=str(exc)) from exc

    async def body(request: Request) -> dict[str, Any]:
        if not request.headers.get("content-length") and not request.headers.get(
            "transfer-encoding"
        ):
            return {}
        try:
            data = await request.json()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="JSON inválido.") from exc
        if not isinstance(data, dict):
            raise HTTPException(status_code=400, detail="Corpo deve ser um objeto JSON.")
        return data

    @app.get("/api/recording")
    def recording_status(request: Request) -> dict[str, Any]:
        require_local(request)
        return manager().status()

    @app.post("/api/recording/start")
    async def recording_start(request: Request) -> dict[str, Any]:
        require_local(request)
        data = await body(request)
        allowed = {"title", "scope", "count", "seconds", "audio", "wav_format"}
        if set(data) - allowed:
            raise HTTPException(
                status_code=422, detail=f"Campos desconhecidos: {sorted(set(data) - allowed)}"
            )
        if "title" in data and not isinstance(data["title"], str):
            raise HTTPException(status_code=422, detail="title deve ser texto.")
        if "audio" in data and not isinstance(data["audio"], bool):
            raise HTTPException(status_code=422, detail="audio deve ser booleano.")
        from starlette.concurrency import run_in_threadpool

        return await run_in_threadpool(guarded, lambda: manager().start(**data))

    for action in ("pause", "resume", "stop", "cancel"):

        def make(action: str):
            def handler(request: Request) -> dict[str, Any]:
                require_local(request)
                return guarded(getattr(manager(), action))

            handler.__name__ = f"recording_{action}"
            return handler

        app.post(f"/api/recording/{action}")(make(action))

    @app.get("/api/recordings")
    def recordings_list(request: Request) -> dict[str, Any]:
        require_local(request)
        m = manager()
        return guarded(
            lambda: {"recordings": m.library.list(), "free_mb": round(m.library.free_mb())}
        )

    @app.get("/api/recordings/{rec_id}")
    def recording_detail(rec_id: str, request: Request) -> dict[str, Any]:
        require_local(request)
        return guarded(lambda: manager().library.read(rec_id))

    @app.put("/api/recordings/{rec_id}/title")
    async def recording_rename(rec_id: str, request: Request) -> dict[str, Any]:
        require_local(request)
        data = await body(request)
        if not isinstance(data.get("title"), str):
            raise HTTPException(status_code=422, detail="Informe title como texto.")
        return guarded(lambda: manager().library.rename(rec_id, data["title"]))

    @app.post("/api/recordings/{rec_id}/delete")
    async def recording_delete(rec_id: str, request: Request) -> dict[str, Any]:
        require_local(request)
        data = await body(request)
        if data.get("confirm") != rec_id:
            raise HTTPException(
                status_code=422, detail="Confirme repetindo o identificador em confirm."
            )
        guarded(lambda: manager().library.delete(rec_id))
        return {"deleted": rec_id}

    @app.post("/api/recordings/{rec_id}/exports")
    async def recording_export(rec_id: str, request: Request) -> dict[str, Any]:
        require_local(request)
        data = await body(request)
        kind = data.pop("kind", None)
        if not isinstance(kind, str):
            raise HTTPException(status_code=422, detail="Informe kind.")
        return guarded(lambda: manager().submit(rec_id, kind, data))

    @app.get("/api/recording-jobs")
    def jobs_list(request: Request) -> dict[str, Any]:
        require_local(request)
        return {"jobs": manager().jobs()}

    @app.get("/api/recording-jobs/{job_id}")
    def job_detail(job_id: str, request: Request) -> dict[str, Any]:
        require_local(request)
        return guarded(lambda: manager().job(job_id))

    @app.post("/api/recording-jobs/{job_id}/cancel")
    def job_cancel(job_id: str, request: Request) -> dict[str, Any]:
        require_local(request)
        return guarded(lambda: manager().cancel_job(job_id))

    @app.get("/api/recordings/{rec_id}/files/{name}")
    def recording_file(rec_id: str, name: str, request: Request, download: bool = False):
        require_local(request)
        path = guarded(lambda: manager().library.file_path(rec_id, name))
        media = MEDIA.get(path.suffix, "application/octet-stream")
        disposition = "attachment" if download else "inline"
        return FileResponse(
            path,
            media_type=media,
            headers={
                "Content-Disposition": f'{disposition}; filename="{rec_id}-{path.name}"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            },
        )
