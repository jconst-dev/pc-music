"""Export jobs derived from a recording's journal: MIDI, offline WAV, stems.

Each output file is written under ``exports/`` atomically (``.part`` + rename)
and gets an entry in the manifest with its report (what was excluded, what is
approximate, what could not be represented).
"""

from __future__ import annotations

import os
import re
import secrets
from pathlib import Path
from typing import Any

from hardware_pulse.recording.library import LibraryError, utc_now

MIDI_MODES = ("performance", "planned")
RENDER_VARIANTS = ("dry", "processed")
WAV_FORMATS = ("pcm16", "pcm24", "float32")
SAMPLE_RATES = (44_100, 48_000)
KINDS = ("midi", "midi_lines", "wav", "stems")


class JobCancelled(Exception):
    pass


def _slug(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return slug[:40] or "linha"


def validate(kind: str, params: dict[str, Any] | None) -> dict[str, Any]:
    if kind not in KINDS:
        raise LibraryError(f"tipo de exportação deve ser um de {KINDS}")
    params = dict(params or {})
    allowed = {"mode", "midi_type", "roles", "variant", "format", "sample_rate", "channels"}
    unknown = set(params) - allowed
    if unknown:
        raise LibraryError(f"parâmetros desconhecidos: {sorted(unknown)}")
    clean: dict[str, Any] = {"mode": params.get("mode", "performance")}
    if clean["mode"] not in MIDI_MODES:
        raise LibraryError(f"mode deve ser um de {MIDI_MODES}")
    roles = params.get("roles")
    if roles is not None:
        if (
            not isinstance(roles, list)
            or not all(isinstance(r, str) and r for r in roles)
            or len(roles) > 32
        ):
            raise LibraryError("roles deve ser uma lista de nomes")
        clean["roles"] = roles
    if kind in ("midi", "midi_lines"):
        midi_type = params.get("midi_type", 1)
        if midi_type not in (0, 1):
            raise LibraryError("midi_type deve ser 0 ou 1")
        clean["midi_type"] = midi_type
    else:
        clean["variant"] = params.get("variant", "dry")
        clean["format"] = params.get("format", "pcm24")
        clean["sample_rate"] = params.get("sample_rate", 48_000)
        clean["channels"] = params.get("channels", 2)
        if clean["variant"] not in RENDER_VARIANTS:
            raise LibraryError(f"variant deve ser um de {RENDER_VARIANTS}")
        if clean["format"] not in WAV_FORMATS:
            raise LibraryError(f"format deve ser um de {WAV_FORMATS}")
        if clean["sample_rate"] not in SAMPLE_RATES:
            raise LibraryError(f"sample_rate deve ser um de {SAMPLE_RATES}")
        if clean["channels"] not in (1, 2):
            raise LibraryError("channels deve ser 1 ou 2")
    return clean


def _write_atomic(directory: Path, name: str, data: bytes) -> None:
    target = directory / name
    part = directory / (name + ".part")
    with open(part, "xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    if target.exists():
        part.unlink()
        raise FileExistsError(name)
    os.replace(part, target)


def run_job(manager: Any, job: Any) -> None:
    library = manager.library
    manifest = library.read(job.rec_id)
    model = manager.load_model(job.rec_id)
    directory = library.exports_dir(job.rec_id)
    params = job.params
    token = secrets.token_hex(3)
    title = manifest.get("title") or job.rec_id
    base_entry = {
        "kind": job.kind,
        "params": params,
        "created_at": utc_now(),
        "journal_complete": model.complete,
    }
    if not model.complete:
        base_entry["warning"] = (
            "diário incompleto (interrompido ou com descarte); exportação parcial"
        )

    if job.kind in ("midi", "midi_lines"):
        from hardware_pulse.recording.midi_export import export_midi

        groups = [params.get("roles")]
        if job.kind == "midi_lines":
            available = model.roles()
            selected = params.get("roles") or available
            groups = [[role] for role in selected if role in available]
            if not groups:
                raise LibraryError("nenhuma linha correspondente")
        for index, roles in enumerate(groups):
            if job.cancel.is_set():
                raise JobCancelled()
            data, report = export_midi(
                model, mode=params["mode"], midi_type=params["midi_type"], roles=roles, title=title
            )
            label = "mix" if roles is None else _slug("-".join(roles))
            name = f"midi{params['midi_type']}-{params['mode']}-{label}-{token}.mid"
            _write_atomic(directory, name, data)
            library.add_export(
                job.rec_id,
                {**base_entry, "file": name, "bytes": len(data), "report": report.as_dict()},
            )
            job.files.append(name)
            job.progress = (index + 1) / len(groups)
        job.report = {"files": len(job.files)}
        return

    from hardware_pulse.recording.renderer import RenderCancelled, render_session

    config = manager.config
    soundfont = getattr(config, "soundfont_path", None)
    if soundfont is None or not Path(soundfont).is_file():
        raise LibraryError("SoundFont não configurado: render offline indisponível")
    volume = 0.25
    audio = manager.audio
    getter = getattr(audio, "master_volume", None)
    if isinstance(getter, (int, float)):
        volume = float(getter)
    if job.kind == "wav":
        groups = [params.get("roles")]
    else:
        available = model.roles()
        selected = params.get("roles") or available
        groups = [[role] for role in selected if role in available]
    for index, roles in enumerate(groups):
        label = "mix" if roles is None else _slug("-".join(roles))
        name = (
            f"{'render' if job.kind == 'wav' else 'stem'}-{params['variant']}-{label}-{token}.wav"
        )

        def progress(value: float, index=index) -> None:
            job.progress = (index + value) / len(groups)

        try:
            report = render_session(
                model,
                directory / name,
                soundfont=Path(soundfont),
                sample_rate=params["sample_rate"],
                channels=params["channels"],
                fmt=params["format"],
                variant=params["variant"],
                mode=params["mode"],
                roles=roles,
                master_volume=volume,
                cancel=job.cancel,
                progress=progress,
                native_library_path=getattr(config, "native_library_path", None),
            )
        except RenderCancelled as exc:
            raise JobCancelled() from exc
        entry = {**base_entry, "file": name, "report": report.as_dict()}
        if job.kind == "stems":
            entry["stem_note"] = (
                "stem renderizado offline a partir dos eventos desta linha; não é uma captura "
                "independente do PCM ao vivo e a soma dos stems processados não é igual à mixagem "
                "(efeitos não lineares e limitador por stem)"
            )
        library.add_export(job.rec_id, entry)
        job.files.append(name)
    job.report = {"files": len(job.files)}
