"""Lazy, offline FluidSynth wrapper; it never opens an audio driver."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

from hardware_pulse.music.events import CHANNEL_FOR_INSTRUMENT


class SynthesizerError(RuntimeError):
    """Native synthesizer setup or rendering failed."""


PROGRAMS = {"keys": 4, "pad": 89, "bass": 35, "lead": 28}


class FluidSynthPCM:
    """Own FluidSynth's MIDI state and return interleaved signed-16-bit stereo frames."""

    def __init__(
        self,
        sample_rate: int,
        soundfont_path: Path,
        native_library_path: Path | None = None,
    ) -> None:
        if not soundfont_path.is_file():
            raise SynthesizerError(f"SoundFont não encontrado: {soundfont_path}")
        self._dll_directory_handle: Any | None = None
        self.synth: Any | None = None
        self._soundfont_id: int | None = None
        try:
            if native_library_path is not None:
                from hardware_pulse.audio.audio_engine import add_native_library_search_path

                self._dll_directory_handle = add_native_library_search_path(native_library_path)
            fluidsynth = importlib.import_module("fluidsynth")
            self.synth = fluidsynth.Synth(samplerate=sample_rate, gain=0.2)
            soundfont_id = self.synth.sfload(str(soundfont_path))
            if (
                isinstance(soundfont_id, bool)
                or not isinstance(soundfont_id, int)
                or soundfont_id < 0
            ):
                raise SynthesizerError(f"FluidSynth não carregou {soundfont_path}.")
            self._soundfont_id = soundfont_id
            for instrument, program in PROGRAMS.items():
                result = self.synth.program_select(
                    CHANNEL_FOR_INSTRUMENT[instrument], soundfont_id, 0, program
                )
                if isinstance(result, int) and result < 0:
                    raise SynthesizerError(f"FluidSynth rejeitou o programa MIDI de {instrument}.")
        except SynthesizerError:
            self.shutdown()
            raise
        except (ImportError, OSError) as exc:
            self.shutdown()
            raise SynthesizerError(
                "FluidSynth indisponível. Instale o extra `audio` e a biblioteca nativa oficial "
                "compatível."
            ) from exc
        except (RuntimeError, TypeError, ValueError) as exc:
            self.shutdown()
            raise SynthesizerError(
                f"Falha ao iniciar FluidSynth sem driver de áudio: {exc}"
            ) from exc

    def note_on(self, channel: int, pitch: int, velocity: int) -> None:
        self._require_synth().noteon(channel, pitch, velocity)

    def note_off(self, channel: int, pitch: int) -> None:
        self._require_synth().noteoff(channel, pitch)

    def all_notes_off(self) -> None:
        synth = self.synth
        if synth is None:
            return
        for channel in sorted(set(CHANNEL_FOR_INSTRUMENT.values())):
            synth.cc(channel, 123, 0)

    def control_change(self, channel: int, controller: int, value: int) -> None:
        self._require_synth().cc(channel, controller, value)

    def render_s16(self, frames: int) -> Any:
        if isinstance(frames, bool) or not isinstance(frames, int) or frames < 1:
            raise ValueError("frames deve ser um inteiro positivo.")
        samples = self._require_synth().get_samples(frames)
        if len(samples) != frames * 2:
            raise SynthesizerError("FluidSynth retornou quantidade inesperada de amostras estéreo.")
        return samples

    def shutdown(self) -> None:
        synth, self.synth = self.synth, None
        if synth is not None:
            try:
                self.all_notes_off_on(synth)
            except Exception:
                pass
            try:
                synth.delete()
            except Exception:
                pass
        self._soundfont_id = None
        if self._dll_directory_handle is not None:
            try:
                self._dll_directory_handle.close()
            except Exception:
                pass
            self._dll_directory_handle = None

    def all_notes_off_on(self, synth: Any) -> None:
        for channel in sorted(set(CHANNEL_FOR_INSTRUMENT.values())):
            synth.cc(channel, 123, 0)

    def _require_synth(self) -> Any:
        if self.synth is None:
            raise SynthesizerError("FluidSynth já foi encerrado.")
        return self.synth
