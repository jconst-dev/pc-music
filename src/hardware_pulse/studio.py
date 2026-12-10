"""Composition Studio: themes, playlists and the theme queue.

A *theme* fixes what the user wants to hear: a genre and an instrumentation
(automatic, custom or solo). Applying a theme changes the composer's genre and
instrumentation; nothing else changes the genre while a theme is active except
an explicit request or the queue advancing.

A *playlist* is an ordered list of themes, each held for a number of complete
compositions. With the long-form composer the queue advances by itself when the
composer concludes that many compositions; without it, only ``next`` advances.

The library is a small versioned JSON file next to the preferences file,
written atomically; an unreadable file is moved aside and an empty library is
used (reported in the snapshot).
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hardware_pulse.music.ensemble import Instrumentation
from hardware_pulse.storage import atomic_write_json

SCHEMA_VERSION = 1
MAX_FILE_BYTES = 256 * 1024
MAX_THEMES = 200
MAX_PLAYLISTS = 50
MAX_ITEMS = 100
MAX_NAME = 60
MAX_COMPOSITIONS = 20


class StudioError(ValueError):
    pass


def _name(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > MAX_NAME:
        raise StudioError(f"Nome deve ter de 1 a {MAX_NAME} caracteres.")
    return value.strip()


def _identifier(value: Any) -> str:
    if not isinstance(value, str) or not value.isalnum() or len(value) > 32:
        raise StudioError("Identificador inválido.")
    return value


def validate_theme(data: Any, genres: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(data, dict) or set(data) - {"id", "name", "genre", "instrumentation"}:
        raise StudioError("Tema: use name, genre e instrumentation.")
    genre = data.get("genre")
    if genre not in genres:
        raise StudioError(f"Gênero desconhecido: {genre}.")
    try:
        instrumentation = Instrumentation.from_dict(data.get("instrumentation") or {"mode": "auto"})
    except ValueError as exc:
        raise StudioError(str(exc)) from exc
    return {
        "id": _identifier(data["id"]) if "id" in data else uuid.uuid4().hex[:12],
        "name": _name(data.get("name")),
        "genre": genre,
        "instrumentation": instrumentation.to_dict(),
    }


def validate_playlist(data: Any, theme_ids: set[str]) -> dict[str, Any]:
    if not isinstance(data, dict) or set(data) - {"id", "name", "items", "loop"}:
        raise StudioError("Playlist: use name, items e loop.")
    items = data.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
        raise StudioError(f"A playlist precisa de 1 a {MAX_ITEMS} itens.")
    clean = []
    for item in items:
        if not isinstance(item, dict) or set(item) - {"theme", "compositions"}:
            raise StudioError("Item: use theme e compositions.")
        if item.get("theme") not in theme_ids:
            raise StudioError(f"Tema inexistente: {item.get('theme')}.")
        count = item.get("compositions", 1)
        if isinstance(count, bool) or not isinstance(count, int):
            raise StudioError("compositions deve ser inteiro.")
        if not 1 <= count <= MAX_COMPOSITIONS:
            raise StudioError(f"compositions deve estar entre 1 e {MAX_COMPOSITIONS}.")
        clean.append({"theme": item["theme"], "compositions": count})
    loop = data.get("loop", False)
    if not isinstance(loop, bool):
        raise StudioError("loop deve ser booleano.")
    return {
        "id": _identifier(data["id"]) if "id" in data else uuid.uuid4().hex[:12],
        "name": _name(data.get("name")),
        "items": clean,
        "loop": loop,
    }


class StudioLibrary:
    """Thread-safe themes and playlists; persisted when ``path`` is set."""

    def __init__(self, path: Path | None, genres: tuple[str, ...], *, clock=time.time) -> None:
        self.path = Path(path) if path is not None else None
        self.genres = tuple(genres)
        self._clock = clock
        self._lock = threading.Lock()
        self._themes: dict[str, dict[str, Any]] = {}
        self._playlists: dict[str, dict[str, Any]] = {}
        self.load_report: dict[str, Any] = {"status": "memory" if path is None else "not_loaded"}

    def load(self) -> dict[str, Any]:
        with self._lock:
            if self.path is None or not self.path.exists():
                self.load_report = {"status": "memory" if self.path is None else "absent"}
                return dict(self.load_report)
            try:
                if self.path.stat().st_size > MAX_FILE_BYTES:
                    raise StudioError("arquivo do Studio grande demais.")
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict) or raw.get("version") != SCHEMA_VERSION:
                    raise StudioError("versão do arquivo do Studio não suportada.")
                themes = {}
                for theme in raw.get("themes", [])[:MAX_THEMES]:
                    clean = validate_theme(theme, self.genres)
                    themes[clean["id"]] = clean
                playlists = {}
                for playlist in raw.get("playlists", [])[:MAX_PLAYLISTS]:
                    clean = validate_playlist(playlist, set(themes))
                    playlists[clean["id"]] = clean
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, StudioError) as exc:
                stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime(self._clock()))
                target = self.path.with_name(f"{self.path.name}.corrupt-{stamp}")
                try:
                    os.replace(self.path, target)
                    moved: str | None = str(target)
                except OSError:
                    moved = None
                self.load_report = {"status": "corrupt", "error": str(exc), "moved_to": moved}
                return dict(self.load_report)
            self._themes, self._playlists = themes, playlists
            self.load_report = {"status": "loaded"}
            return dict(self.load_report)

    def _save_locked(self) -> None:
        if self.path is None:
            return
        atomic_write_json(
            self.path,
            {
                "version": SCHEMA_VERSION,
                "saved_at": self._clock(),
                "themes": list(self._themes.values()),
                "playlists": list(self._playlists.values()),
            },
        )

    # ---------------------------------------------------------------- themes
    def themes(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(t) for t in self._themes.values()]

    def theme(self, theme_id: str) -> dict[str, Any]:
        with self._lock:
            if theme_id not in self._themes:
                raise KeyError(theme_id)
            return dict(self._themes[theme_id])

    def save_theme(self, data: dict[str, Any], theme_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            payload = dict(data)
            if theme_id is not None:
                if theme_id not in self._themes:
                    raise KeyError(theme_id)
                payload["id"] = theme_id
            elif len(self._themes) >= MAX_THEMES:
                raise StudioError(f"Limite de {MAX_THEMES} temas atingido.")
            clean = validate_theme(payload, self.genres)
            self._themes[clean["id"]] = clean
            self._save_locked()
            return dict(clean)

    def delete_theme(self, theme_id: str) -> None:
        with self._lock:
            if theme_id not in self._themes:
                raise KeyError(theme_id)
            used = [
                p["name"]
                for p in self._playlists.values()
                if any(i["theme"] == theme_id for i in p["items"])
            ]
            if used:
                raise StudioError(f"Tema usado nas playlists: {', '.join(used)}.")
            del self._themes[theme_id]
            self._save_locked()

    # ------------------------------------------------------------- playlists
    def playlists(self) -> list[dict[str, Any]]:
        with self._lock:
            return [json.loads(json.dumps(p)) for p in self._playlists.values()]

    def playlist(self, playlist_id: str) -> dict[str, Any]:
        with self._lock:
            if playlist_id not in self._playlists:
                raise KeyError(playlist_id)
            return json.loads(json.dumps(self._playlists[playlist_id]))

    def save_playlist(self, data: dict[str, Any], playlist_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            payload = dict(data)
            if playlist_id is not None:
                if playlist_id not in self._playlists:
                    raise KeyError(playlist_id)
                payload["id"] = playlist_id
            elif len(self._playlists) >= MAX_PLAYLISTS:
                raise StudioError(f"Limite de {MAX_PLAYLISTS} playlists atingido.")
            clean = validate_playlist(payload, set(self._themes))
            self._playlists[clean["id"]] = clean
            self._save_locked()
            return json.loads(json.dumps(clean))

    def delete_playlist(self, playlist_id: str) -> None:
        with self._lock:
            if playlist_id not in self._playlists:
                raise KeyError(playlist_id)
            del self._playlists[playlist_id]
            self._save_locked()


@dataclass
class _Queue:
    playlist: dict[str, Any]
    position: int
    baseline: int | None


class StudioController:
    """Applies themes to the composer and runs the playlist queue."""

    POLL_SECONDS = 1.0

    def __init__(self, library: StudioLibrary, composer: Any) -> None:
        self.library = library
        self.composer = composer
        self._lock = threading.RLock()
        self._active_theme: str | None = None
        self._queue: _Queue | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_error: str | None = None

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        if self._thread is None and self._completed() is not None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="studio-queue", daemon=True)
            self._thread.start()

    def close(self, timeout: float = 2.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    def _run(self) -> None:
        while not self._stop.wait(self.POLL_SECONDS):
            try:
                self.poll()
            except Exception as exc:  # the queue thread must survive a bad state
                self.last_error = f"{type(exc).__name__}: {exc}"

    def _completed(self) -> int | None:
        director = getattr(self.composer, "director", None)
        value = getattr(director, "compositions_completed", None)
        return value if isinstance(value, int) else None

    # ---------------------------------------------------------------- themes
    def apply_theme(self, theme_id: str) -> dict[str, Any]:
        theme = self.library.theme(theme_id)
        instrumentation = Instrumentation.from_dict(theme["instrumentation"])
        with self._lock:
            genre = self.composer.set_genre_mode("manual", genre=theme["genre"])
            ensemble = self.composer.set_instrumentation(instrumentation, theme=theme["name"])
            self._active_theme = theme_id
            return {"theme": theme, "genre": genre, "instrumentation": ensemble}

    # ----------------------------------------------------------------- queue
    def play_playlist(self, playlist_id: str, position: int = 0) -> dict[str, Any]:
        playlist = self.library.playlist(playlist_id)
        if not 0 <= position < len(playlist["items"]):
            raise StudioError("Posição fora da playlist.")
        with self._lock:
            self._queue = _Queue(playlist, position, self._completed())
            self.apply_theme(playlist["items"][position]["theme"])
            return self.snapshot()

    def next(self) -> dict[str, Any]:
        with self._lock:
            queue = self._queue
            if queue is None:
                raise StudioError("Nenhuma playlist em execução.")
            position = queue.position + 1
            if position >= len(queue.playlist["items"]):
                if not queue.playlist["loop"]:
                    self._queue = None
                    return self.snapshot()
                position = 0
            queue.position = position
            queue.baseline = self._completed()
            self.apply_theme(queue.playlist["items"][position]["theme"])
            return self.snapshot()

    def stop_playlist(self) -> dict[str, Any]:
        with self._lock:
            self._queue = None
            return self.snapshot()

    def poll(self) -> bool:
        """Advance when the current item has played its compositions."""
        with self._lock:
            queue = self._queue
            completed = self._completed()
            if queue is None or completed is None:
                return False
            if queue.baseline is None:
                queue.baseline = completed
                return False
            wanted = queue.playlist["items"][queue.position]["compositions"]
            if completed - queue.baseline < wanted:
                return False
            self.next()
            return True

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            queue = None
            if self._queue is not None:
                q = self._queue
                completed = self._completed()
                item = q.playlist["items"][q.position]
                queue = {
                    "playlist": q.playlist["id"],
                    "name": q.playlist["name"],
                    "position": q.position,
                    "length": len(q.playlist["items"]),
                    "loop": q.playlist["loop"],
                    "item": item,
                    "compositions_played": (
                        completed - q.baseline
                        if completed is not None and q.baseline is not None
                        else None
                    ),
                }
            return {
                "active_theme": self._active_theme,
                "queue": queue,
                "auto_advance": self._completed() is not None,
                "library": dict(self.library.load_report),
                "last_error": self.last_error,
            }
