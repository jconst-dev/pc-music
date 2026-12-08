"""Objective offline PCM checks (Phase 12.1.1): discontinuities, clipping, dropouts.

These checks never replace listening; they give reproducible numbers for the
Lead click investigation and the native A/B renders:

- **discontinuity candidates**: second differences far above the local level
  (a sudden slope change no band-limited instrument produces sample to sample).
  Natural hard attacks can also trigger them, so they are *candidates*; the
  useful signal is the comparison between renders of identical events (DSP
  bypass vs chain, preset A vs B) and whether candidates line up with the
  audio block boundaries (a block-processing defect) or not (event/preset).
- **clipping**: samples at or above ``clip_level`` full scale.
- **dropouts**: runs of exact digital silence surrounded by signal — the
  signature of an underrun or a dropped block, not of a musical rest (musical
  rests decay through reverb/release and are rarely bit-exact zero mid-signal).
"""

from __future__ import annotations

from typing import Any

import numpy as np

DEFAULT_CLIP_LEVEL = 0.999
DEFAULT_WINDOW = 512
DEFAULT_RATIO = 30.0
DEFAULT_FLOOR = 0.05
GROUP_FRAMES = 32


def _as_frames(samples: Any) -> np.ndarray:
    data = np.asarray(samples, dtype=np.float64)
    if data.ndim == 1:
        data = data[:, np.newaxis]
    if data.ndim != 2:
        raise ValueError("PCM deve ter forma (frames,) ou (frames, canais).")
    return data


def _discontinuities(channel: np.ndarray, *, window: int, ratio: float, floor: float) -> np.ndarray:
    if channel.size < 3:
        return np.empty(0, dtype=np.int64)
    d2 = np.abs(np.diff(channel, n=2))
    usable = d2.size - d2.size % window
    if usable:
        scale = np.median(d2[:usable].reshape(-1, window), axis=1)
        scale = np.repeat(scale, window)
    else:
        scale = np.empty(0)
    if usable < d2.size:
        scale = np.concatenate([scale, np.full(d2.size - usable, np.median(d2[usable:]))])
    flagged = np.flatnonzero((d2 > ratio * (scale + 1e-9)) & (d2 > floor))
    return flagged + 1  # d2[i] is centred on sample i + 1


def _group(positions: np.ndarray) -> list[int]:
    events: list[int] = []
    for position in positions.tolist():
        if not events or position - events[-1] > GROUP_FRAMES:
            events.append(position)
    return events


def _dropouts(mono_abs: np.ndarray, min_frames: int) -> list[tuple[int, int]]:
    silent = mono_abs == 0.0
    if not silent.any():
        return []
    edges = np.diff(np.concatenate([[0], silent.astype(np.int8), [0]]))
    starts = np.flatnonzero(edges == 1)
    ends = np.flatnonzero(edges == -1)
    runs = []
    for start, end in zip(starts.tolist(), ends.tolist(), strict=True):
        # Only runs with signal on both sides: leading/trailing silence is normal.
        if start == 0 or end >= mono_abs.size:
            continue
        if end - start >= min_frames:
            runs.append((start, end - start))
    return runs


def analyze_pcm(
    samples: Any,
    sample_rate: int,
    *,
    block_size: int | None = None,
    clip_level: float = DEFAULT_CLIP_LEVEL,
    window: int = DEFAULT_WINDOW,
    ratio: float = DEFAULT_RATIO,
    floor: float = DEFAULT_FLOOR,
    min_dropout_ms: float = 1.0,
    max_listed: int = 50,
) -> dict[str, Any]:
    """Analyse float PCM in [-1, 1] with shape (frames,) or (frames, channels)."""
    if sample_rate <= 0:
        raise ValueError("sample_rate precisa ser positivo.")
    data = _as_frames(samples)
    frames, channels = data.shape
    candidates: list[int] = []
    per_channel = []
    for index in range(channels):
        channel = data[:, index]
        positions = _discontinuities(channel, window=window, ratio=ratio, floor=floor)
        grouped = _group(positions)
        candidates.extend(grouped)
        per_channel.append(
            {
                "peak": float(np.max(np.abs(channel))) if frames else 0.0,
                "rms": float(np.sqrt(np.mean(channel**2))) if frames else 0.0,
                "dc_offset": float(np.mean(channel)) if frames else 0.0,
                "clipped_samples": int(np.count_nonzero(np.abs(channel) >= clip_level)),
                "discontinuity_candidates": len(grouped),
            }
        )
    events = sorted(set(candidates))
    events = _group(np.asarray(events, dtype=np.int64)) if events else []
    block_aligned = None
    if block_size:
        aligned = [p for p in events if min(p % block_size, block_size - p % block_size) <= 1]
        block_aligned = {
            "block_size": block_size,
            "aligned": len(aligned),
            "fraction": (len(aligned) / len(events)) if events else 0.0,
            "expected_fraction_if_random": min(1.0, 3.0 / block_size),
        }
    mono_abs = np.max(np.abs(data), axis=1) if frames else np.empty(0)
    dropouts = _dropouts(mono_abs, max(1, int(sample_rate * min_dropout_ms / 1000.0)))
    return {
        "frames": frames,
        "channels": channels,
        "sample_rate": sample_rate,
        "duration_s": frames / sample_rate,
        "peak": max((c["peak"] for c in per_channel), default=0.0),
        "clipped_samples": sum(c["clipped_samples"] for c in per_channel),
        "discontinuity_candidates": len(events),
        "discontinuity_frames": events[:max_listed],
        "discontinuity_seconds": [round(p / sample_rate, 5) for p in events[:max_listed]],
        "block_alignment": block_aligned,
        "dropouts": len(dropouts),
        "dropout_total_ms": sum(length for _, length in dropouts) / sample_rate * 1000.0,
        "dropout_list": [
            {"at_s": round(start / sample_rate, 5), "ms": round(length / sample_rate * 1000, 3)}
            for start, length in dropouts[:max_listed]
        ],
        "per_channel": per_channel,
        "parameters": {
            "clip_level": clip_level,
            "window": window,
            "ratio": ratio,
            "floor": floor,
            "min_dropout_ms": min_dropout_ms,
        },
    }


def read_wav(path: str) -> tuple[np.ndarray, int]:
    """Read 16-bit PCM or 32-bit float WAV into float frames (frames, channels)."""
    import wave

    try:
        with wave.open(path, "rb") as wav:
            channels = wav.getnchannels()
            width = wav.getsampwidth()
            rate = wav.getframerate()
            raw = wav.readframes(wav.getnframes())
        if width != 2:
            raise ValueError(f"Largura de amostra não suportada: {width * 8} bits.")
        data = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
        return data.reshape(-1, channels), rate
    except wave.Error:
        return _read_float_wav(path)


def _read_float_wav(path: str) -> tuple[np.ndarray, int]:
    import struct

    with open(path, "rb") as handle:
        blob = handle.read()
    if blob[:4] != b"RIFF" or blob[8:12] != b"WAVE":
        raise ValueError("Arquivo não é WAV RIFF.")
    offset, fmt, payload = 12, None, None
    while offset + 8 <= len(blob):
        chunk, size = (
            blob[offset : offset + 4],
            struct.unpack("<I", blob[offset + 4 : offset + 8])[0],
        )
        body = blob[offset + 8 : offset + 8 + size]
        if chunk == b"fmt ":
            fmt = struct.unpack("<HHIIHH", body[:16])
        elif chunk == b"data":
            payload = body
        offset += 8 + size + (size & 1)
    if fmt is None or payload is None or fmt[0] != 3 or fmt[5] != 32:
        raise ValueError("WAV suportado: PCM 16 bits ou float 32 bits.")
    channels, rate = fmt[1], fmt[2]
    data = np.frombuffer(payload, dtype="<f4").astype(np.float64)
    return data.reshape(-1, channels), rate
