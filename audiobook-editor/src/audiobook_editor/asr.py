"""Offline ASR with word timestamps via mlx-whisper (Apple Silicon GPU).

Known risk: Whisper tends to "clean up" disfluencies, writing a re-read passage only once.
Two modes:
  whole      one transcribe() call over the file (fast, but merges repeated takes)
  segmented  split at pauses, transcribe every pause-separated chunk independently, so two
             readings of the same passage cannot be merged into one (slower, higher recall)
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np

from .audio_io import ASR_SAMPLE_RATE, load_for_asr
from .models import Word
from .normalization import normalize_token

MODELS = {
    "large-v3": "mlx-community/whisper-large-v3-mlx",
    "large-v3-turbo": "mlx-community/whisper-large-v3-turbo",
    "medium": "mlx-community/whisper-medium-mlx",
    "small": "mlx-community/whisper-small-mlx",
}

# Verbatim-style prompt: shows the model that restarts and cut-off words are written out.
# Whole-file mode only: on short chunks a prompt tends to leak into the output.
DISFLUENT_PROMPT = "Amikor belépett a... Amikor belépett a szobába, meglátta a fér... meglátta a férfit."


def speech_chunks(audio: np.ndarray, *, min_pause: float = 0.5, max_chunk: float = 25.0,
                  pad: float = 0.15) -> list[tuple[int, int]]:
    """Energy VAD: (start, end) sample ranges of speech separated by pauses >= min_pause."""
    sr, hop = ASR_SAMPLE_RATE, ASR_SAMPLE_RATE // 100  # 10 ms frames
    n = len(audio) // hop
    e = 10 * np.log10(np.mean(audio[: n * hop].reshape(n, hop) ** 2, axis=1) + 1e-12)
    floor = np.percentile(e, 10)
    speech = e > max(floor + 12.0, np.percentile(e, 90) - 35.0)
    # Close gaps shorter than min_pause, drop blips shorter than 80 ms.
    min_gap, frames = int(min_pause * 100), []
    k = 0
    while k < n:
        if not speech[k]:
            k += 1
            continue
        s = k
        while k < n and speech[k]:
            k += 1
        frames.append([s, k])
    merged: list[list[int]] = []
    for s, t in frames:
        if merged and s - merged[-1][1] < min_gap:
            merged[-1][1] = t
        else:
            merged.append([s, t])
    merged = [m for m in merged if m[1] - m[0] >= 8]
    # Over-long chunks (no pause long enough): split at the quietest frame near max_chunk.
    out: list[tuple[int, int]] = []
    lim = int(max_chunk * 100)
    for s, t in merged:
        while t - s > lim:
            w0, w1 = s + lim // 2, s + lim
            cut = w0 + int(np.argmin(e[w0:w1]))
            out.append((s, cut))
            s = cut
        out.append((s, t))
    p = int(pad * 100)
    return [(max(0, s - p) * hop, min(n, t + p) * hop) for s, t in out]


def _words_from_result(result: dict, offset: float, words: list[Word], *, drop_unlikely: bool) -> None:
    for seg in result.get("segments", []):
        if drop_unlikely and seg.get("no_speech_prob", 0) > 0.6 and seg.get("avg_logprob", 0) < -1.0:
            continue  # breath/click/noise chunk: Whisper hallucinates text on these
        for w in seg.get("words", []):
            text = w["word"].strip()
            norm = normalize_token(text)
            if not norm:
                continue
            words.append(Word(
                id=f"w{len(words) + 1}",
                start=round(offset + float(w["start"]), 3),
                end=round(offset + float(w["end"]), 3),
                text=text,
                norm=norm,
                probability=round(float(w.get("probability", 0.0)), 3),
            ))


def transcribe(audio_path: Path, *, language: str = "hu", model: str = "large-v3",
               verbatim_prompt: bool = True, segmented: bool = False, progress=None) -> dict:
    import mlx_whisper

    repo = MODELS.get(model, model)
    audio = load_for_asr(audio_path)
    duration = len(audio) / ASR_SAMPLE_RATE
    opts = dict(path_or_hf_repo=repo, language=language, word_timestamps=True, condition_on_previous_text=False)
    words: list[Word] = []
    t0 = time.time()
    if not segmented:
        result = mlx_whisper.transcribe(
            audio, initial_prompt=DISFLUENT_PROMPT if verbatim_prompt else None,
            verbose=False, **opts)  # verbose=False -> tqdm progress bar on stderr
        _words_from_result(result, 0.0, words, drop_unlikely=False)
        n_chunks = None
    else:
        chunks = speech_chunks(audio, min_pause=1.5 if progress else .5)
        n_chunks = len(chunks)
        for k, (s, t) in enumerate(chunks):
            result = mlx_whisper.transcribe(audio[s:t], verbose=None, **opts)
            _words_from_result(result, s / ASR_SAMPLE_RATE, words, drop_unlikely=True)
            if progress:
                progress(t / len(audio))
            if k % 25 == 0 or k == n_chunks - 1:
                el = time.time() - t0
                done = t / ASR_SAMPLE_RATE
                eta = el / max(done, 1e-6) * (duration - done)
                print(f"PROGRESS chunk {k + 1}/{n_chunks} audio {done / 60:.1f}/{duration / 60:.1f} min "
                      f"elapsed {el / 60:.1f} min eta {eta / 60:.1f} min", file=sys.stderr, flush=True)
    elapsed = time.time() - t0
    return {
        "model": repo,
        "mode": "segmented" if segmented else "whole",
        "chunks": n_chunks,
        "language": language,
        "audio_seconds": round(duration, 2),
        "asr_seconds": round(elapsed, 2),
        "rtf": round(elapsed / duration, 3) if duration else None,
        "words": [w.to_dict() for w in words],
    }
