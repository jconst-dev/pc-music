"""Validated, environment-backed application configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


class ConfigurationError(ValueError):
    """Raised when an application setting is missing or invalid."""


def _resolve_path(value: str | Path | None, root: Path) -> Path | None:
    if value is None or str(value).strip() == "":
        return None
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    return candidate.resolve()


@dataclass(frozen=True, slots=True)
class MusicConfig:
    bpm: int = 80

    def __post_init__(self) -> None:
        if not 1 <= self.bpm <= 300:
            raise ConfigurationError("PC_MUSIC_BPM deve estar entre 1 e 300.")


@dataclass(frozen=True, slots=True)
class AppConfig:
    host: str = "127.0.0.1"
    port: int = 8321
    soundfont_path: Path | None = None
    native_library_path: Path | None = None
    audio_device: str | None = None
    audio_driver: str | None = None
    sample_rate: int = 44100
    buffer_size: int = 512
    telemetry_interval_seconds: float = 1.0
    logging_level: str = "INFO"
    music: MusicConfig = MusicConfig()
    resource_root: Path = Path(__file__).resolve().parent

    def __post_init__(self) -> None:
        if not self.host.strip():
            raise ConfigurationError("PC_MUSIC_HOST não pode ser vazio.")
        if not 1 <= self.port <= 65535:
            raise ConfigurationError("PC_MUSIC_PORT deve estar entre 1 e 65535.")
        if not 8000 <= self.sample_rate <= 192000:
            raise ConfigurationError("PC_MUSIC_SAMPLE_RATE deve estar entre 8000 e 192000 Hz.")
        if not 64 <= self.buffer_size <= 8192:
            raise ConfigurationError("PC_MUSIC_BUFFER_SIZE deve estar entre 64 e 8192 frames.")
        if not 0.05 <= self.telemetry_interval_seconds <= 60:
            raise ConfigurationError("PC_MUSIC_TELEMETRY_INTERVAL deve estar entre 0.05 e 60 s.")
        allowed_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if self.logging_level.upper() not in allowed_levels:
            message = "PC_MUSIC_LOG_LEVEL deve ser DEBUG, INFO, WARNING, ERROR ou CRITICAL."
            raise ConfigurationError(message)
        object.__setattr__(self, "logging_level", self.logging_level.upper())
        if self.soundfont_path is not None and not self.soundfont_path.is_file():
            raise ConfigurationError(f"SoundFont não encontrado: {self.soundfont_path}")
        if self.native_library_path is not None and not self.native_library_path.is_dir():
            raise ConfigurationError(
                f"O diretório de bibliotecas nativas não existe: {self.native_library_path}"
            )

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        *,
        package_dir: Path | None = None,
    ) -> AppConfig:
        """Load `PC_MUSIC_*` settings; relative paths never use the process CWD."""
        values = os.environ if environ is None else environ
        package_root = (package_dir or Path(__file__).resolve().parent).expanduser().resolve()
        resource_root_setting = _resolve_path(values.get("PC_MUSIC_RESOURCE_ROOT"), package_root)
        root = resource_root_setting or package_root
        if not root.is_dir():
            raise ConfigurationError(f"Diretório de recursos não encontrado: {root}")

        try:
            port = int(values.get("PC_MUSIC_PORT", "8321"))
            sample_rate = int(values.get("PC_MUSIC_SAMPLE_RATE", "44100"))
            buffer_size = int(values.get("PC_MUSIC_BUFFER_SIZE", "512"))
            telemetry_interval = float(values.get("PC_MUSIC_TELEMETRY_INTERVAL", "1.0"))
            bpm = int(values.get("PC_MUSIC_BPM", "80"))
        except ValueError as exc:
            raise ConfigurationError(f"Configuração numérica inválida: {exc}") from exc

        return cls(
            host=values.get("PC_MUSIC_HOST", "127.0.0.1").strip(),
            port=port,
            soundfont_path=_resolve_path(values.get("PC_MUSIC_SOUNDFONT"), root),
            native_library_path=_resolve_path(values.get("PC_MUSIC_NATIVE_LIBRARY_DIR"), root),
            audio_device=(values.get("PC_MUSIC_AUDIO_DEVICE") or "").strip() or None,
            audio_driver=(values.get("PC_MUSIC_AUDIO_DRIVER") or "").strip() or None,
            sample_rate=sample_rate,
            buffer_size=buffer_size,
            telemetry_interval_seconds=telemetry_interval,
            logging_level=values.get("PC_MUSIC_LOG_LEVEL", "INFO").strip().upper(),
            music=MusicConfig(bpm=bpm),
            resource_root=root,
        )
