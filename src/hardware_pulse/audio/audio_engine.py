"""Optional FluidSynth backend; native libraries load only on explicit creation."""

from __future__ import annotations

import importlib
import logging
import os
import random
import time
from pathlib import Path
from types import ModuleType
from typing import Any

from hardware_pulse.config import AppConfig

logger = logging.getLogger(__name__)


class AudioInitializationError(RuntimeError):
    """Raised when an explicitly requested audio backend cannot be initialized."""


def add_native_library_search_path(
    path: Path | None, *, platform_name: str | None = None
) -> Any | None:
    """Register a Windows DLL directory before importing the FluidSynth binding."""
    current_platform = os.name if platform_name is None else platform_name
    if current_platform != "nt" or path is None:
        return None
    add_dll_directory = getattr(os, "add_dll_directory", None)
    if add_dll_directory is None:
        raise AudioInitializationError(
            "Este Python não oferece os.add_dll_directory para carregar FluidSynth no Windows."
        )
    if not path.is_dir():
        raise AudioInitializationError(f"Diretório de DLLs não encontrado: {path}")
    try:
        return add_dll_directory(str(path))
    except OSError as exc:
        message = f"Não foi possível registrar o diretório de DLLs {path}: {exc}"
        raise AudioInitializationError(message) from exc


def _load_audio_modules() -> tuple[ModuleType, ModuleType]:
    try:
        fluidsynth_module = importlib.import_module("fluidsynth")
    except (ImportError, OSError) as exc:
        raise AudioInitializationError(
            "FluidSynth indisponível. Instale o extra `audio` e a biblioteca nativa "
            "compatível com o sistema; consulte docs/setup.md."
        ) from exc
    try:
        pedalboard_module = importlib.import_module("pedalboard")
    except ImportError as exc:
        raise AudioInitializationError(
            "Pedalboard indisponível. Instale o extra `audio` para iniciar o backend atual."
        ) from exc
    return fluidsynth_module, pedalboard_module


class AudioEngine:
    """Preserve the existing MIDI-oriented engine behind an optional boundary."""

    def __init__(self, config: AppConfig | None = None) -> None:
        self.config = config or AppConfig.from_env()
        self.fs: Any | None = None
        self.board: Any | None = None
        self._sfid: int | None = None
        self._dll_directory_handle: Any | None = None

        if self.config.soundfont_path is None:
            raise AudioInitializationError(
                "SoundFont não configurado. Defina PC_MUSIC_SOUNDFONT com o caminho de um "
                "arquivo SoundFont cuja licença você possa utilizar."
            )
        soundfont = self.config.soundfont_path
        if not soundfont.is_file():
            raise AudioInitializationError(f"SoundFont não encontrado: {soundfont}")

        try:
            self._dll_directory_handle = add_native_library_search_path(
                self.config.native_library_path
            )
            fluidsynth, pedalboard = _load_audio_modules()
            self.fs = fluidsynth.Synth(
                samplerate=self.config.sample_rate,
                **{"audio.period-size": self.config.buffer_size},
            )
            start_result = self.fs.start(
                driver=self.config.audio_driver,
                device=self.config.audio_device,
            )
            if start_result == -1:
                raise AudioInitializationError(
                    "FluidSynth não conseguiu inicializar o driver/dispositivo de áudio."
                )

            self._sfid = self.fs.sfload(str(soundfont))
            if self._sfid < 0:
                message = f"FluidSynth não conseguiu carregar o SoundFont {soundfont}."
                raise AudioInitializationError(message)

            self.instruments = {"keys": 0, "pad": 1, "bass": 2, "lead": 3, "drums": 9}
            self.fs.program_select(0, self._sfid, 0, 4)
            self.fs.program_select(1, self._sfid, 0, 89)
            self.fs.program_select(2, self._sfid, 0, 35)
            self.fs.program_select(3, self._sfid, 0, 28)

            self.board = pedalboard.Pedalboard(
                [
                    pedalboard.Compressor(threshold_db=-18, ratio=4),
                    pedalboard.Bitcrush(bit_depth=16),
                    pedalboard.Distortion(drive_db=3),
                    pedalboard.LowpassFilter(cutoff_frequency_hz=2000),
                    pedalboard.Reverb(room_size=0.75, wet_level=0.35),
                    pedalboard.Gain(gain_db=4),
                ]
            )
            logger.info("Audio Engine: FluidSynth MIDI pronto.")
        except AudioInitializationError:
            self.shutdown()
            raise
        except Exception as exc:
            self.shutdown()
            raise AudioInitializationError(f"Falha ao inicializar áudio: {exc}") from exc

    def play_note(self, inst_name: str, note: int, velocity: int) -> None:
        if self.fs is None:
            raise AudioInitializationError("O backend FluidSynth não está inicializado.")
        time.sleep(random.uniform(0.001, 0.010))
        if inst_name == "keys":
            time.sleep(0.02)
        channel = self.instruments.get(inst_name, 0)
        self.fs.noteon(channel, note, velocity)

    def stop_note(self, inst_name: str, note: int) -> None:
        if self.fs is None:
            raise AudioInitializationError("O backend FluidSynth não está inicializado.")
        channel = self.instruments.get(inst_name, 0)
        self.fs.noteoff(channel, note)

    def update_effects(self, tension: float, state: str) -> None:
        if self.board is None:
            raise AudioInitializationError("A cadeia de efeitos não está inicializada.")
        cutoff = 1000 + (tension * 150)
        self.board[3].cutoff_frequency_hz = min(18000, cutoff)
        self.board[1].bit_depth = 8 if state == "INTENSE" or tension > 80 else 16
        self.board[4].room_size = min(0.98, 0.4 + (tension / 150))
        self.board[4].wet_level = min(0.6, 0.15 + (tension / 250))

    def shutdown(self) -> None:
        if self.fs is not None:
            try:
                self.fs.delete()
            except Exception:
                logger.debug("Falha ao encerrar FluidSynth.", exc_info=True)
            self.fs = None
        self.board = None
        if self._dll_directory_handle is not None:
            try:
                self._dll_directory_handle.close()
            except Exception:
                logger.debug("Falha ao fechar o diretório de DLLs.", exc_info=True)
            self._dll_directory_handle = None
