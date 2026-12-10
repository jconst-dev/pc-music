"""Local API for the Composition Studio: instrumentation, themes, playlists.

Same local-control protection as every control route. Library writes are small
JSON files; they run in the threadpool, never on the event loop.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from hardware_pulse.music.ensemble import Instrumentation
from hardware_pulse.music.instruments import catalog
from hardware_pulse.studio import StudioError

MAX_BODY_BYTES = 64 * 1024


def register_studio_routes(app: Any, require_local: Callable[[Request], None]) -> None:
    def studio() -> Any:
        value = getattr(app.state.composer, "studio", None)
        if value is None:
            raise HTTPException(
                status_code=409,
                detail="Studio inativo: exige o compositor de gêneros (PC_MUSIC_GENRES_ENABLED).",
            )
        return value

    def guarded(call: Callable[[], Any]) -> Any:
        try:
            return call()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"Inexistente: {exc.args[0]}.") from exc
        except (StudioError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=507, detail=f"Falha ao salvar: {exc}") from exc

    async def body(request: Request) -> dict[str, Any]:
        size = request.headers.get("content-length")
        if size is not None and (not size.isdigit() or int(size) > MAX_BODY_BYTES):
            raise HTTPException(status_code=413, detail="Corpo grande demais.")
        raw = await request.body()
        if len(raw) > MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="Corpo grande demais.")
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="JSON inválido.") from exc
        if not isinstance(data, dict):
            raise HTTPException(status_code=400, detail="Corpo deve ser um objeto JSON.")
        return data

    async def threaded(call: Callable[[], Any]) -> Any:
        return await run_in_threadpool(guarded, call)

    @app.get("/api/instruments")
    async def instruments(request: Request) -> dict[str, Any]:
        require_local(request)
        return {"instruments": [item.as_dict() for item in catalog()]}

    @app.get("/api/instrumentation")
    async def get_instrumentation(request: Request) -> dict[str, Any]:
        require_local(request)
        getter = getattr(app.state.composer, "get_instrumentation_snapshot", None)
        if not callable(getter):
            raise HTTPException(status_code=409, detail="Compositor de gêneros inativo.")
        return getter()

    @app.put("/api/instrumentation")
    async def set_instrumentation(request: Request) -> dict[str, Any]:
        require_local(request)
        setter = getattr(app.state.composer, "set_instrumentation", None)
        if not callable(setter):
            raise HTTPException(status_code=409, detail="Compositor de gêneros inativo.")
        data = await body(request)
        return guarded(lambda: setter(Instrumentation.from_dict(data)))

    @app.get("/api/studio")
    async def studio_state(request: Request) -> dict[str, Any]:
        require_local(request)
        s = studio()
        return {
            **s.snapshot(),
            "themes": s.library.themes(),
            "playlists": s.library.playlists(),
        }

    @app.post("/api/studio/themes")
    async def theme_create(request: Request) -> dict[str, Any]:
        require_local(request)
        data = await body(request)
        return await threaded(lambda: studio().library.save_theme(data))

    @app.put("/api/studio/themes/{theme_id}")
    async def theme_update(theme_id: str, request: Request) -> dict[str, Any]:
        require_local(request)
        data = await body(request)
        return await threaded(lambda: studio().library.save_theme(data, theme_id))

    @app.delete("/api/studio/themes/{theme_id}")
    async def theme_delete(theme_id: str, request: Request) -> dict[str, Any]:
        require_local(request)
        await threaded(lambda: studio().library.delete_theme(theme_id))
        return {"deleted": theme_id}

    @app.post("/api/studio/themes/{theme_id}/apply")
    async def theme_apply(theme_id: str, request: Request) -> dict[str, Any]:
        require_local(request)
        return guarded(lambda: studio().apply_theme(theme_id))

    @app.post("/api/studio/playlists")
    async def playlist_create(request: Request) -> dict[str, Any]:
        require_local(request)
        data = await body(request)
        return await threaded(lambda: studio().library.save_playlist(data))

    @app.put("/api/studio/playlists/{playlist_id}")
    async def playlist_update(playlist_id: str, request: Request) -> dict[str, Any]:
        require_local(request)
        data = await body(request)
        return await threaded(lambda: studio().library.save_playlist(data, playlist_id))

    @app.delete("/api/studio/playlists/{playlist_id}")
    async def playlist_delete(playlist_id: str, request: Request) -> dict[str, Any]:
        require_local(request)
        await threaded(lambda: studio().library.delete_playlist(playlist_id))
        return {"deleted": playlist_id}

    @app.post("/api/studio/playlists/{playlist_id}/play")
    async def playlist_play(playlist_id: str, request: Request) -> dict[str, Any]:
        require_local(request)
        data = await body(request)
        position = data.get("position", 0)
        if isinstance(position, bool) or not isinstance(position, int):
            raise HTTPException(status_code=422, detail="position deve ser inteiro.")
        return guarded(lambda: studio().play_playlist(playlist_id, position))

    @app.post("/api/studio/queue/next")
    async def queue_next(request: Request) -> dict[str, Any]:
        require_local(request)
        return guarded(lambda: studio().next())

    @app.post("/api/studio/queue/stop")
    async def queue_stop(request: Request) -> dict[str, Any]:
        require_local(request)
        return guarded(lambda: studio().stop_playlist())
