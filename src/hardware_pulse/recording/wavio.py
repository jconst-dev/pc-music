"""Incremental WAV writing for live recording and offline rendering.

Formats: ``pcm16`` (optional TPDF dither), ``pcm24``, ``float32``
(WAVE_FORMAT_IEEE_FLOAT with a ``fact`` chunk); 1 or 2 channels. The source is
always float32 in [-1, 1] (the post-DSP PCM of the engine); converting to 24
bits or float does not add information beyond the 16-bit FluidSynth output —
it only avoids a second quantisation after DSP/master gain.

The file is written as ``<name>.part`` and the header is rewritten after each
flush, so a crash leaves a valid (partial) WAV; :meth:`IncrementalWavWriter.finalize`
renames it atomically. :func:`inspect_wav` validates a file independently of
the writer.
"""

from __future__ import annotations

import os
import struct
from pathlib import Path
from typing import Any

FORMATS = {
    # name: (format tag, bits, bytes per sample)
    "pcm16": (1, 16, 2),
    "pcm24": (1, 24, 3),
    "float32": (3, 32, 4),
}
PART_SUFFIX = ".part"


def header_bytes(fmt: str, channels: int, sample_rate: int, data_bytes: int) -> bytes:
    tag, bits, width = FORMATS[fmt]
    block_align = width * channels
    fmt_chunk = struct.pack(
        "<HHIIHH", tag, channels, sample_rate, sample_rate * block_align, block_align, bits
    )
    chunks = b"fmt " + struct.pack("<I", len(fmt_chunk)) + fmt_chunk
    if tag == 3:
        # Non-PCM formats need cbSize and a fact chunk (sample frames).
        chunks = b"fmt " + struct.pack("<I", len(fmt_chunk) + 2) + fmt_chunk + b"\x00\x00"
        chunks += b"fact" + struct.pack("<II", 4, data_bytes // block_align)
    riff_size = 4 + len(chunks) + 8 + data_bytes + (data_bytes & 1)
    return (
        b"RIFF"
        + struct.pack("<I", riff_size)
        + b"WAVE"
        + chunks
        + b"data"
        + struct.pack("<I", data_bytes)
    )


class IncrementalWavWriter:
    """Append float32 frames and keep a valid header on disk."""

    def __init__(
        self,
        path: Path,
        *,
        sample_rate: int,
        channels: int = 2,
        fmt: str = "pcm16",
        dither: bool = True,
        seed: int = 0x5EED,
    ) -> None:
        if fmt not in FORMATS:
            raise ValueError(f"formato WAV deve ser um de {sorted(FORMATS)}")
        if channels not in (1, 2):
            raise ValueError("Somente mono ou estéreo.")
        self.final_path = Path(path)
        self.path = self.final_path.with_name(self.final_path.name + PART_SUFFIX)
        self.sample_rate = sample_rate
        self.channels = channels
        self.fmt = fmt
        self.dither = dither and fmt == "pcm16"
        self.frames = 0
        self.data_bytes = 0
        self.clipped_samples = 0
        self.peak = 0.0
        self._seed = seed
        self._rng = None
        self._handle = None

    def open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # "xb": never overwrite an existing partial or final file.
        self._handle = open(self.path, "xb")
        self._handle.write(header_bytes(self.fmt, self.channels, self.sample_rate, 0))

    def write(self, frames: Any) -> None:
        """``frames``: float32 array shaped (n, channels) or (n,) for mono/interleaved."""
        import numpy as np

        if self._handle is None:
            raise RuntimeError("WAV não aberto.")
        audio = np.asarray(frames, dtype=np.float32).reshape(-1, self.channels)
        if audio.size == 0:
            return
        peak = float(np.max(np.abs(audio)))
        self.peak = max(self.peak, peak)
        self.clipped_samples += int(np.count_nonzero(np.abs(audio) > 1.0))
        if self.fmt == "float32":
            payload = audio.astype("<f4").tobytes()
        elif self.fmt == "pcm16":
            scaled = audio.astype(np.float64) * 32767.0
            if self.dither:
                if self._rng is None:
                    self._rng = np.random.default_rng(self._seed)
                # TPDF dither, +-1 LSB peak (sum of two uniform +-0.5 LSB).
                scaled += self._rng.random(scaled.shape) - self._rng.random(scaled.shape)
            payload = np.clip(np.rint(scaled), -32768, 32767).astype("<i2").tobytes()
        else:  # pcm24
            ints = np.clip(np.rint(audio.astype(np.float64) * 8388607.0), -8388608, 8388607)
            ints = ints.astype("<i4").reshape(-1)
            payload = ints.view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
        self._handle.write(payload)
        self.data_bytes += len(payload)
        self.frames += audio.shape[0]

    def flush(self) -> None:
        if self._handle is None:
            return
        position = self._handle.tell()
        self._handle.seek(0)
        self._handle.write(header_bytes(self.fmt, self.channels, self.sample_rate, self.data_bytes))
        self._handle.seek(position)
        self._handle.flush()

    def close(self) -> None:
        if self._handle is None:
            return
        if self.data_bytes & 1:
            self._handle.write(b"\x00")  # RIFF pad byte (24-bit mono)
        self.flush()
        os.fsync(self._handle.fileno())
        self._handle.close()
        self._handle = None

    def finalize(self) -> Path:
        """Close and atomically publish; refuses to overwrite an existing file."""
        self.close()
        if self.final_path.exists():
            raise FileExistsError(f"Já existe: {self.final_path.name}")
        os.replace(self.path, self.final_path)
        return self.final_path

    def discard(self) -> None:
        self.close()
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass

    def snapshot(self) -> dict[str, Any]:
        return {
            "format": self.fmt,
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "frames": self.frames,
            "seconds": self.frames / self.sample_rate,
            "bytes": self.data_bytes,
            "dither": "tpdf" if self.dither else None,
            "peak": round(self.peak, 6),
            "clipped_samples": self.clipped_samples,
        }


def inspect_wav(path: Path) -> dict[str, Any]:
    """Parse RIFF chunks without trusting the writer; reports inconsistencies."""
    data = Path(path).read_bytes()[:4096]
    size = Path(path).stat().st_size
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("Não é RIFF/WAVE.")
    position = 12
    info: dict[str, Any] = {"file_bytes": size}
    while position + 8 <= len(data):
        chunk, length = (
            data[position : position + 4],
            struct.unpack("<I", data[position + 4 : position + 8])[0],
        )
        body = position + 8
        if chunk == b"fmt ":
            tag, channels, rate, byte_rate, block_align, bits = struct.unpack(
                "<HHIIHH", data[body : body + 16]
            )
            info.update(
                format_tag=tag,
                channels=channels,
                sample_rate=rate,
                byte_rate=byte_rate,
                block_align=block_align,
                bits=bits,
            )
        elif chunk == b"data":
            info["data_offset"] = body
            info["data_bytes"] = length
            break
        position = body + length + (length & 1)
    if "data_bytes" not in info or "block_align" not in info:
        raise ValueError("Chunks fmt/data ausentes.")
    expected = info["data_offset"] + info["data_bytes"]
    info["frames"] = info["data_bytes"] // info["block_align"]
    info["seconds"] = info["frames"] / info["sample_rate"]
    info["consistent"] = (
        info["byte_rate"] == info["sample_rate"] * info["block_align"]
        and info["data_bytes"] % info["block_align"] == 0
        and expected <= size
    )
    return info


def salvage_partial_wav(part: Path, final: Path) -> dict[str, Any]:
    """Finalise a ``.part`` left by a crash using only bytes present on disk.

    The data size is truncated to whole frames actually written; the header is
    rewritten to match; nothing is padded or synthesised. Refuses to overwrite.
    """
    part, final = Path(part), Path(final)
    if final.exists():
        raise ValueError("destino já existe")
    info = inspect_wav(part)
    tag = info["format_tag"]
    fmt = next(
        (name for name, (t, bits, _w) in FORMATS.items() if t == tag and bits == info["bits"]),
        None,
    )
    if fmt is None:
        raise ValueError("formato desconhecido")
    available = info["file_bytes"] - info["data_offset"]
    data_bytes = (available // info["block_align"]) * info["block_align"]
    header = header_bytes(fmt, info["channels"], info["sample_rate"], data_bytes)
    if len(header) != info["data_offset"]:
        raise ValueError("cabeçalho incompatível")
    with open(part, "r+b") as handle:
        handle.seek(0)
        handle.write(header)
        handle.truncate(info["data_offset"] + data_bytes)
        if data_bytes & 1:
            handle.seek(0, os.SEEK_END)
            handle.write(b"\x00")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(part, final)
    frames = data_bytes // info["block_align"]
    return {
        "format": fmt,
        "frames": frames,
        "seconds": frames / info["sample_rate"],
        "sample_rate": info["sample_rate"],
        "channels": info["channels"],
    }
