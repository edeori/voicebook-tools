"""Read-only audio access. The source file is never modified."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

ASR_SAMPLE_RATE = 16_000


@dataclass
class AudioInfo:
    path: str
    sample_rate: int
    channels: int
    frames: int

    @property
    def duration(self) -> float:
        return self.frames / self.sample_rate


def probe(path: Path) -> AudioInfo:
    info = sf.info(str(path))
    return AudioInfo(str(path), info.samplerate, info.channels, info.frames)


def load_for_asr(path: Path) -> np.ndarray:
    """Mono float32 at 16 kHz. Timestamps on this signal map 1:1 to source seconds."""
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    if sr != ASR_SAMPLE_RATE:
        mono = soxr.resample(mono, sr, ASR_SAMPLE_RATE, quality="HQ")
    return np.ascontiguousarray(mono, dtype=np.float32)


def seconds_to_sample(seconds: float, sample_rate: int) -> int:
    return int(round(seconds * sample_rate))
