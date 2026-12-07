"""Stateful Pedalboard DSP chain used by the PCM renderer thread."""

from __future__ import annotations

import importlib
import math
from typing import Any

from hardware_pulse.audio.pcm import EFFECT_NAMES, AudioControls


class DSPError(RuntimeError):
    """DSP module initialization or processing failed."""


class StatefulEffects:
    """Keep plugin state across render blocks and smooth control changes."""

    def __init__(self, sample_rate: int) -> None:
        try:
            self._np = importlib.import_module("numpy")
            pedalboard = importlib.import_module("pedalboard")
            self._lowpass = pedalboard.LowpassFilter(
                cutoff_frequency_hz=min(12_000, sample_rate * 0.45)
            )
            self._compressor = pedalboard.Compressor(threshold_db=-18, ratio=3)
            self._distortion = pedalboard.Distortion(drive_db=0)
            self._bitcrush = pedalboard.Bitcrush(bit_depth=16)
            self._delay = pedalboard.Delay(delay_seconds=0.25, feedback=0.15, mix=0.0)
            self._reverb = pedalboard.Reverb(room_size=0.35, wet_level=0.0)
            self._limiter = pedalboard.Limiter(threshold_db=-1.0, release_ms=50.0)
            self._board = pedalboard.Pedalboard(
                [
                    self._compressor,
                    self._lowpass,
                    self._distortion,
                    self._bitcrush,
                    self._delay,
                    self._reverb,
                    self._limiter,
                ]
            )
            self._plugins = {
                "compressor": self._compressor,
                "lowpass": self._lowpass,
                "distortion": self._distortion,
                "bitcrusher": self._bitcrush,
                "delay": self._delay,
                "reverb": self._reverb,
                "limiter": self._limiter,
            }
        except (ImportError, OSError, AttributeError, TypeError, ValueError) as exc:
            raise DSPError(f"Pedalboard/NumPy indisponível ou incompatível: {exc}") from exc
        self.sample_rate = sample_rate
        self.enabled = True
        self._smoothed = AudioControls()
        self._last_enabled: set[str] | None = None

    @property
    def board(self) -> Any:
        return self._board

    def process(self, samples: Any, controls: AudioControls) -> Any:
        np = self._np
        audio = np.asarray(samples, dtype=np.float32)
        if audio.ndim != 2 or audio.shape[0] != 2 or audio.shape[1] < 1:
            raise DSPError("DSP espera PCM float32 com formato (2, frames).")
        if not np.isfinite(audio).all():
            raise DSPError("A entrada DSP contém NaN ou infinito.")
        selected = set(
            EFFECT_NAMES if controls.enabled_effects is None else controls.enabled_effects
        )
        if not self.enabled or not controls.effects_enabled:
            selected.clear()

        previous = self._last_enabled
        transition = previous is not None and previous != selected
        if transition and not selected and previous:
            try:
                previous_audio = self._process_chain(audio, previous)
            except Exception as exc:
                raise DSPError(f"Falha ao processar a cadeia DSP anterior: {exc}") from exc
            for name in previous:
                self._plugins[name].reset()
            self._last_enabled = selected.copy()
            fade = np.linspace(0.0, 1.0, audio.shape[1], dtype=np.float32)[np.newaxis, :]
            return previous_audio * (1.0 - fade) + audio * fade

        changed = set() if previous is None else previous.symmetric_difference(selected)
        for name in changed:
            self._plugins[name].reset()
        self._last_enabled = selected.copy()

        alpha = 1.0 - math.exp(-(audio.shape[1] / self.sample_rate) / 0.25)
        self._smoothed = AudioControls(
            master_volume=self._smoothed.master_volume
            + alpha * (controls.master_volume - self._smoothed.master_volume),
            energy=self._smoothed.energy + alpha * (controls.energy - self._smoothed.energy),
            tension=self._smoothed.tension + alpha * (controls.tension - self._smoothed.tension),
            brightness=self._smoothed.brightness
            + alpha * (controls.brightness - self._smoothed.brightness),
            texture_density=self._smoothed.texture_density
            + alpha * (controls.texture_density - self._smoothed.texture_density),
            effects_enabled=True,
            muted=controls.muted,
            dimensions_used=controls.dimensions_used,
            enabled_effects=controls.enabled_effects,
        )
        current = self._smoothed
        self._lowpass.cutoff_frequency_hz = min(
            self.sample_rate * 0.45, 700.0 + current.brightness * 15_000.0
        )
        self._compressor.threshold_db = -24.0 + current.energy * 8.0
        self._distortion.drive_db = current.tension * 4.0
        self._bitcrush.bit_depth = max(8, 16 - round(current.tension * 8))
        self._delay.mix = current.texture_density * 0.08
        self._reverb.wet_level = 0.05 + current.texture_density * 0.18
        if not selected:
            return audio.copy()
        try:
            processed = self._process_chain(audio, selected)
            if transition:
                fade = np.linspace(0.0, 1.0, audio.shape[1], dtype=np.float32)[np.newaxis, :]
                return audio * (1.0 - fade) + processed * fade
            return processed
        except Exception as exc:
            raise DSPError(f"Falha ao processar bloco DSP: {exc}") from exc

    def _process_chain(self, audio: Any, selected: set[str]) -> Any:
        processed = audio
        for name in EFFECT_NAMES:
            if name in selected:
                processed = self._plugins[name].process(processed, self.sample_rate, reset=False)
        return processed
