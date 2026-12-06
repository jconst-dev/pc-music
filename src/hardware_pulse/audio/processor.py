"""PCM conversion, master gain smoothing, peak safety and level measurements."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any

from hardware_pulse.audio.effects import StatefulEffects
from hardware_pulse.audio.pcm import AudioControls, AudioFormat, PCMBlock


@dataclass(frozen=True, slots=True)
class ProcessedBlock:
    block: PCMBlock
    synthesis_ms: float
    dsp_ms: float
    peak: float
    rms: float
    clipped_samples: int
    non_finite_samples: int
    input_peak: float = 0.0
    input_full_scale_samples: int = 0
    post_dsp_peak: float = 0.0
    post_dsp_over_ceiling_samples: int = 0


class PCMProcessor:
    def __init__(self, audio_format: AudioFormat, effects: StatefulEffects) -> None:
        self.audio_format = audio_format
        self.effects = effects
        self._master_current = 0.0
        self.safety_ceiling = 0.98

    def process_s16(
        self,
        samples: Any,
        frames: int,
        controls: AudioControls,
        *,
        sequence: int,
        generated_at_monotonic: float,
        synthesis_ms: float,
    ) -> ProcessedBlock:
        np = self.effects._np
        raw = np.asarray(samples)
        if raw.size != frames * self.audio_format.channels:
            raise ValueError("O sintetizador retornou quantidade de amostras incompatível.")
        if raw.dtype != np.dtype("int16"):
            raise ValueError("FluidSynth deve retornar PCM intercalado signed int16.")
        input_peak = float(np.max(np.abs(raw.astype(np.int32))) / 32768.0)
        input_full_scale_samples = int(np.count_nonzero(np.abs(raw.astype(np.int32)) >= 32767))
        audio = raw.astype(np.float32, copy=False).reshape(frames, 2).T / np.float32(32768.0)

        started = time.perf_counter()
        processed = self.effects.process(audio, controls)
        processed = np.asarray(processed, dtype=np.float32)
        if processed.shape != (2, frames):
            raise ValueError("A cadeia DSP alterou a forma do bloco PCM.")
        post_dsp_peak = float(np.max(np.abs(processed)))
        post_dsp_over_ceiling_samples = int(
            np.count_nonzero(np.abs(processed) > self.safety_ceiling)
        )

        target_gain = 0.0 if controls.muted else controls.master_volume
        ramp = np.linspace(
            self._master_current,
            target_gain,
            frames,
            endpoint=True,
            dtype=np.float32,
        )
        processed *= ramp[np.newaxis, :]
        self._master_current = target_gain
        non_finite = int(processed.size - np.isfinite(processed).sum())
        if non_finite:
            raise ValueError("O processamento DSP gerou NaN ou infinito; bloco descartado.")

        clipped = int(np.count_nonzero(np.abs(processed) > self.safety_ceiling))
        if clipped:
            # The Pedalboard limiter is the dynamics processor; this clamp is final numeric safety.
            np.clip(processed, -self.safety_ceiling, self.safety_ceiling, out=processed)
        peak = float(np.max(np.abs(processed)))
        rms = float(np.sqrt(np.mean(np.square(processed), dtype=np.float64)))
        interleaved = processed.T.copy(order="C").tobytes(order="C")
        block = PCMBlock(
            audio_format=self.audio_format,
            frames=frames,
            data=interleaved,
            generated_at_monotonic=generated_at_monotonic,
            sequence=sequence,
        )
        dsp_ms = (time.perf_counter() - started) * 1000.0
        if not all(math.isfinite(value) for value in (peak, rms, synthesis_ms, dsp_ms)):
            raise ValueError("Métricas do bloco PCM contêm valor não finito.")
        return ProcessedBlock(
            block=block,
            synthesis_ms=synthesis_ms,
            dsp_ms=dsp_ms,
            peak=peak,
            rms=rms,
            clipped_samples=clipped,
            non_finite_samples=non_finite,
            input_peak=input_peak,
            input_full_scale_samples=input_full_scale_samples,
            post_dsp_peak=post_dsp_peak,
            post_dsp_over_ceiling_samples=post_dsp_over_ceiling_samples,
        )
