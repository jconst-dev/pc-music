"""On-disk recordings library: one directory per recording, a versioned manifest.

Layout::

    <root>/<rec_id>/manifest.json      atomic (tmp + os.replace)
    <root>/<rec_id>/events.jsonl       performance journal (source of exports)
    <root>/<rec_id>/audio.wav[.part]   live PCM capture (optional)
    <root>/<rec_id>/exports/<file>     derived MIDI / WAV files

Safety rules: identifiers and export names are validated against strict
patterns (no separators, no ``..``); every resolved path must stay inside the
root; symlinks are refused for reading, download and deletion; deletion removes
only whitelisted names. Manifests never store absolute paths.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MANIFEST_VERSION = 1
MANIFEST = "manifest.json"
JOURNAL = "events.jsonl"
AUDIO = "audio.wav"
EXPORTS = "exports"
REC_ID = re.compile(r"^rec-\d{8}-\d{6}-[0-9a-f]{6}$")
EXPORT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.(mid|wav|json)$")
ACTIVE_STATES = {"recording", "paused", "finalizing"}
STATES = ACTIVE_STATES | {"complete", "cancelled", "interrupted", "failed"}
MAX_TITLE = 120


class LibraryError(ValueError):
    """Invalid request (bad id/name, unsafe path, missing item)."""


class DiskSpaceError(OSError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_title(title: str) -> str:
    text = " ".join(str(title).split())
    text = "".join(ch for ch in text if ch.isprintable())
    if not text:
        raise LibraryError("título vazio")
    return text[:MAX_TITLE]


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    with open(tmp, "x", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


class RecordingLibrary:
    def __init__(self, root: Path, *, min_free_mb: int = 512) -> None:
        self.root = Path(root)
        self.min_free_mb = min_free_mb

    # ------------------------------------------------------------------ paths
    def ensure_root(self) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        if self.root.is_symlink():
            raise LibraryError("diretório de gravações não pode ser um link simbólico")
        return self.root.resolve()

    def recording_dir(self, rec_id: str) -> Path:
        if not isinstance(rec_id, str) or not REC_ID.match(rec_id):
            raise LibraryError("identificador de gravação inválido")
        root = self.ensure_root()
        path = root / rec_id
        if path.is_symlink():
            raise LibraryError("link simbólico recusado")
        if path.resolve().parent != root:
            raise LibraryError("caminho fora da biblioteca")
        return path

    def file_path(self, rec_id: str, name: str) -> Path:
        """Resolve a downloadable file: the live audio or an export."""
        base = self.recording_dir(rec_id)
        if name in (AUDIO, JOURNAL):
            path = base / name
        else:
            if not EXPORT_NAME.match(name or "") or ".." in name:
                raise LibraryError("nome de arquivo inválido")
            path = base / EXPORTS / name
        if path.is_symlink():
            raise LibraryError("link simbólico recusado")
        if not path.is_file():
            raise LibraryError("arquivo inexistente")
        if base.resolve() not in path.resolve().parents:
            raise LibraryError("caminho fora da gravação")
        return path

    def free_mb(self) -> float:
        return shutil.disk_usage(self.ensure_root()).free / (1024 * 1024)

    def check_space(self, needed_mb: float = 0.0) -> None:
        free = self.free_mb()
        if free - needed_mb < self.min_free_mb:
            raise DiskSpaceError(
                f"espaço livre insuficiente: {free:.0f} MiB livres, mínimo {self.min_free_mb} MiB"
                + (f" + {needed_mb:.0f} MiB estimados" if needed_mb else "")
            )

    # ------------------------------------------------------------------ manifests
    def create(
        self, *, title: str, scope: dict[str, Any], header: dict[str, Any]
    ) -> tuple[str, Path]:
        self.check_space()
        root = self.ensure_root()
        for _ in range(8):
            rec_id = f"rec-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}"
            path = root / rec_id
            try:
                path.mkdir()
                break
            except FileExistsError:
                continue
        else:  # pragma: no cover - 8 collisions of 24 random bits
            raise LibraryError("não foi possível alocar identificador")
        (path / EXPORTS).mkdir()
        manifest = {
            "manifest_version": MANIFEST_VERSION,
            "id": rec_id,
            "title": clean_title(title),
            "state": "recording",
            "created_at": utc_now(),
            "updated_at": utc_now(),
            "scope": scope,
            "source": header,
            "journal": JOURNAL,
            "audio": None,
            "exports": [],
            "counters": {},
            "issues": [],
        }
        atomic_write_json(path / MANIFEST, manifest)
        return rec_id, path

    def read(self, rec_id: str) -> dict[str, Any]:
        path = self.recording_dir(rec_id) / MANIFEST
        if path.is_symlink() or not path.is_file():
            raise LibraryError("gravação inexistente")
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)

    def update(self, rec_id: str, **changes: Any) -> dict[str, Any]:
        manifest = self.read(rec_id)
        if "state" in changes and changes["state"] not in STATES:
            raise LibraryError("estado inválido")
        manifest.update(changes)
        manifest["updated_at"] = utc_now()
        atomic_write_json(self.recording_dir(rec_id) / MANIFEST, manifest)
        return manifest

    def add_export(self, rec_id: str, entry: dict[str, Any]) -> dict[str, Any]:
        manifest = self.read(rec_id)
        exports = [e for e in manifest.get("exports", []) if e.get("file") != entry.get("file")]
        exports.append(entry)
        return self.update(rec_id, exports=exports)

    def rename(self, rec_id: str, title: str) -> dict[str, Any]:
        return self.update(rec_id, title=clean_title(title))

    def list(self) -> list[dict[str, Any]]:
        root = self.ensure_root()
        items = []
        for entry in sorted(root.iterdir(), reverse=True):
            if not REC_ID.match(entry.name) or entry.is_symlink() or not entry.is_dir():
                continue
            try:
                items.append(self.read(entry.name))
            except (OSError, ValueError):
                items.append(
                    {"id": entry.name, "state": "failed", "issues": ["manifesto ilegível"]}
                )
        return items

    def exports_dir(self, rec_id: str) -> Path:
        path = self.recording_dir(rec_id) / EXPORTS
        if path.is_symlink():
            raise LibraryError("link simbólico recusado")
        path.mkdir(exist_ok=True)
        return path

    def delete(self, rec_id: str) -> None:
        manifest = self.read(rec_id)
        if manifest.get("state") in ACTIVE_STATES:
            raise LibraryError("gravação ativa não pode ser excluída")
        base = self.recording_dir(rec_id)
        exports = base / EXPORTS
        if exports.is_dir() and not exports.is_symlink():
            for item in exports.iterdir():
                if item.is_symlink() or not item.is_file():
                    raise LibraryError(f"item inesperado recusado: {item.name}")
                if EXPORT_NAME.match(item.name) or item.name.endswith(".part"):
                    item.unlink()
            exports.rmdir()
        for name in (JOURNAL, AUDIO, AUDIO + ".part", MANIFEST):
            target = base / name
            if target.is_symlink():
                raise LibraryError("link simbólico recusado")
            if target.exists():
                target.unlink()
        for leftover in base.iterdir():
            if leftover.name.startswith(".") and leftover.name.endswith(".tmp"):
                leftover.unlink()
        base.rmdir()  # fails (and keeps data) if anything unexpected remains

    # ------------------------------------------------------------------ recovery
    def recover_interrupted(self) -> list[str]:
        """Mark recordings left active by a crash as ``interrupted``.

        The journal is kept (its torn last line is ignored when read) so MIDI
        can still be exported; a ``.part`` WAV is finalised by rewriting its
        header to the bytes actually on disk, never padded or invented.
        """
        from hardware_pulse.recording.wavio import salvage_partial_wav

        recovered = []
        for manifest in self.list():
            if manifest.get("state") not in ACTIVE_STATES:
                continue
            rec_id = manifest["id"]
            issues = list(manifest.get("issues", []))
            issues.append("interrompida: processo encerrado sem finalizar a gravação")
            audio = manifest.get("audio")
            part = self.recording_dir(rec_id) / (AUDIO + ".part")
            if part.is_file() and not part.is_symlink():
                try:
                    info = salvage_partial_wav(part, self.recording_dir(rec_id) / AUDIO)
                    audio = {**(audio or {}), "file": AUDIO, "salvaged": True, **info}
                    issues.append("áudio recuperado até o último bloco gravado em disco")
                except (OSError, ValueError) as exc:
                    issues.append(f"áudio parcial não recuperável: {exc}")
            self.update(rec_id, state="interrupted", issues=issues, audio=audio)
            recovered.append(rec_id)
        return recovered
