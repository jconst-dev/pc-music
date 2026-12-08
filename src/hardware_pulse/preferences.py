"""Persisted user preferences (Phase 12.1.8).

A small, versioned JSON file holding only what the user chose through the
dashboard and is safe to restore on start-up:

- ``audio.master_volume`` — master gain (0..1);
- ``audio.effects`` — DSP selection; a selection without the limiter is never
  stored, because restoring it on start-up would remove output protection
  without the explicit confirmation the API requires;
- ``mixer.lines`` — per-line volume/pan overrides and mute (solo is a transient
  diagnostic state and is not stored);
- ``longform`` — the body last accepted by ``PUT /api/longform/settings``.

Not stored: playback state (start-up never auto-plays a previous state),
secrets, raw telemetry, captures.

Precedence: configuration/environment provide the defaults the engines start
with; the preferences file, when present and valid, is applied on top at
start-up; runtime API changes override both and are written back. ``reset``
removes the file; running engines keep their current values until restart.

Writes are atomic (temporary file in the same directory, fsync, ``os.replace``).
A file that cannot be parsed, has the wrong shape or a newer/unknown version is
moved aside to ``<name>.corrupt-<timestamp>`` (or ``.incompatible-``) and
defaults are used; the event is reported, never hidden.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
MAX_FILE_BYTES = 64 * 1024


class PreferencesError(ValueError):
    pass


def _check_volume(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise PreferencesError("master_volume deve ser número finito.")
    if not 0.0 <= float(value) <= 1.0:
        raise PreferencesError("master_volume deve estar entre 0 e 1.")
    return float(value)


def _check_effects(value: Any) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise PreferencesError("effects deve ser lista de nomes.")
    if len(value) > 16:
        raise PreferencesError("effects aceita no máximo 16 itens.")
    if "limiter" not in value:
        raise PreferencesError("Seleção sem limiter não é persistida.")
    return list(value)


def _check_line(line_id: Any, value: Any) -> dict[str, Any]:
    if not isinstance(line_id, str) or not line_id or len(line_id) > 64:
        raise PreferencesError("id de linha inválido.")
    if not isinstance(value, dict) or set(value) - {"volume", "pan", "muted"}:
        raise PreferencesError("linha do mixer aceita volume, pan e muted.")
    result: dict[str, Any] = {}
    for key in ("volume", "pan"):
        item = value.get(key)
        if item is None:
            continue
        if isinstance(item, bool) or not isinstance(item, int) or not 0 <= item <= 127:
            raise PreferencesError(f"{key} deve ser inteiro 0..127.")
        result[key] = item
    if "muted" in value:
        if not isinstance(value["muted"], bool):
            raise PreferencesError("muted deve ser booleano.")
        result["muted"] = value["muted"]
    return result


def _check_longform(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or len(value) > 16:
        raise PreferencesError("longform deve ser objeto pequeno.")
    for key, item in value.items():
        if not isinstance(key, str) or len(key) > 64:
            raise PreferencesError("chave longform inválida.")
        if not isinstance(item, (str, int, float, bool)) or (
            isinstance(item, float) and not math.isfinite(item)
        ):
            raise PreferencesError("valores longform devem ser escalares finitos.")
    return dict(value)


def validate_document(document: Any) -> dict[str, Any]:
    """Return a normalized document or raise ``PreferencesError``."""
    if not isinstance(document, dict):
        raise PreferencesError("documento de preferências deve ser objeto.")
    if document.get("version") != SCHEMA_VERSION:
        raise PreferencesError(f"versão incompatível: {document.get('version')!r}.")
    if set(document) - {"version", "audio", "mixer", "longform", "saved_at"}:
        raise PreferencesError("chaves desconhecidas no documento.")
    result: dict[str, Any] = {"version": SCHEMA_VERSION}
    audio = document.get("audio", {})
    if not isinstance(audio, dict) or set(audio) - {"master_volume", "effects"}:
        raise PreferencesError("audio aceita master_volume e effects.")
    result["audio"] = {}
    if "master_volume" in audio:
        result["audio"]["master_volume"] = _check_volume(audio["master_volume"])
    if "effects" in audio:
        result["audio"]["effects"] = _check_effects(audio["effects"])
    mixer = document.get("mixer", {})
    if not isinstance(mixer, dict) or set(mixer) - {"lines"}:
        raise PreferencesError("mixer aceita somente lines.")
    lines = mixer.get("lines", {})
    if not isinstance(lines, dict) or len(lines) > 32:
        raise PreferencesError("mixer.lines deve ser objeto com até 32 linhas.")
    result["mixer"] = {"lines": {key: _check_line(key, value) for key, value in lines.items()}}
    result["longform"] = _check_longform(document.get("longform", {}))
    return result


def empty_document() -> dict[str, Any]:
    return {"version": SCHEMA_VERSION, "audio": {}, "mixer": {"lines": {}}, "longform": {}}


class PreferencesStore:
    """Thread-safe owner of the preferences file."""

    def __init__(self, path: Path, *, clock=time.time) -> None:
        self.path = Path(path)
        self._clock = clock
        self._lock = threading.Lock()
        self._document = empty_document()
        self.load_report: dict[str, Any] = {"status": "not_loaded"}
        self.write_errors = 0
        self.last_write_error: str | None = None

    # ------------------------------------------------------------------ load
    def load(self) -> dict[str, Any]:
        with self._lock:
            self._document = empty_document()
            if not self.path.exists():
                self.load_report = {"status": "absent", "path": str(self.path)}
                return self.snapshot_locked()
            try:
                if self.path.stat().st_size > MAX_FILE_BYTES:
                    raise PreferencesError("arquivo de preferências grande demais.")
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, PreferencesError) as exc:
                self.load_report = self._quarantine("corrupt", exc)
                return self.snapshot_locked()
            version = raw.get("version") if isinstance(raw, dict) else None
            try:
                self._document = validate_document(self._migrate(raw))
            except PreferencesError as exc:
                kind = "incompatible" if version != SCHEMA_VERSION else "corrupt"
                self.load_report = self._quarantine(kind, exc)
                self._document = empty_document()
                return self.snapshot_locked()
            self.load_report = {"status": "loaded", "path": str(self.path)}
            return self.snapshot_locked()

    @staticmethod
    def _migrate(raw: Any) -> Any:
        # Version 1 is the first schema; future versions add explicit steps here.
        # Unknown or newer versions are rejected (quarantined), never guessed.
        return raw

    def _quarantine(self, kind: str, error: Exception) -> dict[str, Any]:
        stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime(self._clock()))
        target = self.path.with_name(f"{self.path.name}.{kind}-{stamp}")
        moved: str | None = None
        try:
            os.replace(self.path, target)
            moved = str(target)
        except OSError:
            moved = None
        return {
            "status": kind,
            "path": str(self.path),
            "error": str(error),
            "moved_to": moved,
            "using": "defaults",
        }

    # ----------------------------------------------------------------- write
    def update(self, section: str, key: str | None, value: Any) -> dict[str, Any]:
        """Validate and atomically persist one change. Raises on invalid input."""
        with self._lock:
            candidate = json.loads(json.dumps(self._document))
            if section == "audio" and key in {"master_volume", "effects"}:
                candidate["audio"][key] = value
            elif section == "mixer_line" and isinstance(key, str):
                lines = candidate["mixer"]["lines"]
                merged = {**lines.get(key, {}), **value}
                merged = {k: v for k, v in merged.items() if v is not None}
                if merged:
                    lines[key] = merged
                else:
                    lines.pop(key, None)
            elif section == "longform" and key is None:
                candidate["longform"] = {**candidate["longform"], **value}
            else:
                raise PreferencesError(f"seção desconhecida: {section}/{key}.")
            normalized = validate_document(candidate)
            self._write_locked(normalized)
            self._document = normalized
            return self.snapshot_locked()

    def _write_locked(self, document: dict[str, Any]) -> None:
        payload = dict(document, saved_at=self._clock())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        except OSError as exc:
            self.write_errors += 1
            self.last_write_error = str(exc)
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise

    def reset(self) -> dict[str, Any]:
        with self._lock:
            removed = False
            try:
                self.path.unlink()
                removed = True
            except FileNotFoundError:
                pass
            self._document = empty_document()
            return {"removed": removed, **self.snapshot_locked()}

    # ------------------------------------------------------------------ read
    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self.snapshot_locked()

    def snapshot_locked(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "version": SCHEMA_VERSION,
            "preferences": json.loads(json.dumps(self._document)),
            "load": dict(self.load_report),
            "write_errors": self.write_errors,
            "last_write_error": self.last_write_error,
            "precedence": "config/env < arquivo de preferências < alteração em execução",
        }


def apply_preferences(store: PreferencesStore, *, audio: Any, mixer: Any, composer: Any) -> dict:
    """Apply stored preferences through the normal setters; report every outcome."""
    document = store.snapshot()["preferences"]
    applied: list[str] = []
    failed: dict[str, str] = {}

    def attempt(name: str, action) -> None:
        try:
            action()
            applied.append(name)
        except Exception as exc:  # reported, not hidden
            failed[name] = f"{type(exc).__name__}: {exc}"

    audio_prefs = document["audio"]
    if "master_volume" in audio_prefs:
        attempt(
            "audio.master_volume", lambda: audio.set_master_volume(audio_prefs["master_volume"])
        )
    if "effects" in audio_prefs:
        attempt("audio.effects", lambda: audio.set_effect_selection(audio_prefs["effects"]))
    for line_id, line in document["mixer"]["lines"].items():
        if mixer is None:
            failed[f"mixer.{line_id}"] = "mixer indisponível"
            continue
        if "volume" in line or "pan" in line:
            attempt(
                f"mixer.{line_id}.mix",
                lambda line_id=line_id, line=line: mixer.set_mix(
                    line_id, volume=line.get("volume"), pan=line.get("pan")
                ),
            )
        if "muted" in line:
            attempt(
                f"mixer.{line_id}.muted",
                lambda line_id=line_id, line=line: mixer.set_muted(line_id, line["muted"]),
            )
    if document["longform"]:
        updater = getattr(composer, "update_longform_settings", None)
        if callable(updater):
            attempt("longform", lambda: updater(dict(document["longform"])))
        else:
            failed["longform"] = "compositor longform inativo"
    return {"applied": applied, "failed": failed}
