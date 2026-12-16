"""Ground truth from (raw, corrected) pairs, derived from AUDIO only (independent of the ASR under test).

The corrected files are assumed to be the raw recording with regions removed (and possibly silence
inserted, gain/EQ/denoise applied, resampled, split into several files). Each corrected file is
aligned to the raw by log-mel cross-correlation of short windows. The offset (raw_t - corrected_t)
is piecewise constant, and every jump marks an edit:

  offset jumps up    -> a raw region was removed (cut)
  offset jumps down  -> material was inserted in the corrected file (e.g. room tone)

Removed regions are classified as `pause_trim` (mostly silence) or `content_cut` (speech removed:
retakes, flubs, noises). Only content cuts are retake ground truth.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from .audio_io import ASR_SAMPLE_RATE, load_for_asr

HOP = 160  # 10 ms at 16 kHz
FPS = ASR_SAMPLE_RATE // HOP
N_FFT = 512
N_MELS = 40


def _mel_filterbank(sr: int, n_fft: int, n_mels: int) -> np.ndarray:
    def hz2mel(f):
        return 2595.0 * np.log10(1.0 + f / 700.0)

    def mel2hz(m):
        return 700.0 * (10 ** (m / 2595.0) - 1.0)

    mels = np.linspace(hz2mel(60.0), hz2mel(7600.0), n_mels + 2)
    bins = np.floor((n_fft + 1) * mel2hz(mels) / sr).astype(int)
    fb = np.zeros((n_mels, n_fft // 2 + 1), dtype=np.float32)
    for m in range(1, n_mels + 1):
        l, c, r = bins[m - 1], bins[m], bins[m + 1]
        for k in range(l, c):
            fb[m - 1, k] = (k - l) / max(c - l, 1)
        for k in range(c, r):
            fb[m - 1, k] = (r - k) / max(r - c, 1)
    return fb


@dataclass
class Features:
    mel: np.ndarray  # (T, N_MELS), z-normalized per band over the file
    energy_db: np.ndarray  # (T,) frame energy in dB (un-normalized)

    @property
    def frames(self) -> int:
        return len(self.energy_db)


def features(path: Path) -> Features:
    x = load_for_asr(path)
    fb = _mel_filterbank(ASR_SAMPLE_RATE, N_FFT, N_MELS)
    win = np.hanning(N_FFT).astype(np.float32)
    n = 1 + max(0, (len(x) - N_FFT) // HOP)
    out = np.empty((n, N_MELS), dtype=np.float32)
    energy = np.empty(n, dtype=np.float32)
    chunk = 20000
    for s in range(0, n, chunk):
        e = min(n, s + chunk)
        idx = (np.arange(s, e)[:, None] * HOP) + np.arange(N_FFT)[None, :]
        frames = x[idx] * win
        spec = np.abs(np.fft.rfft(frames, axis=1)) ** 2
        out[s:e] = np.log(spec @ fb.T + 1e-10)
        energy[s:e] = 10 * np.log10(np.mean(frames**2, axis=1) + 1e-12)
    out = (out - out.mean(axis=0)) / (out.std(axis=0) + 1e-6)
    return Features(out, energy)


def _ncc_search(win: np.ndarray, ref: np.ndarray) -> tuple[int, float]:
    """Best lag of `win` (L,B) inside `ref` (N,B) by normalized cross-correlation."""
    L, N = len(win), len(ref)
    if N < L:
        return 0, -1.0
    size = 1 << int(np.ceil(np.log2(N + L)))
    num = np.fft.irfft(
        np.fft.rfft(ref, size, axis=0) * np.conj(np.fft.rfft(win, size, axis=0)), size, axis=0
    ).sum(axis=1)[: N - L + 1]
    sq = np.concatenate([[0.0], np.cumsum((ref.astype(np.float64) ** 2).sum(axis=1))])
    ref_norm = np.sqrt(np.maximum(sq[L:] - sq[:-L], 1e-9))
    ncc = num / (ref_norm * np.sqrt((win.astype(np.float64) ** 2).sum()) + 1e-9)
    k = int(np.argmax(ncc))
    return k, float(ncc[k])


@dataclass
class WindowMatch:
    corr_frame: int
    offset: int | None  # raw_frame - corr_frame
    score: float


def _match_windows(raw: Features, corr: Features, win_s=3.0, step_s=0.5, min_score=0.6) -> list[WindowMatch]:
    L, step = int(win_s * FPS), int(step_s * FPS)
    speech_thr = np.percentile(corr.energy_db, 90) - 30  # frames well above the noise floor
    matches: list[WindowMatch] = []
    prev: int | None = None
    for c in range(0, max(1, corr.frames - L), step):
        if np.mean(corr.energy_db[c : c + L] > speech_thr) < 0.3:
            matches.append(WindowMatch(c, None, 0.0))  # mostly silence: can't be located reliably
            continue
        w = corr.mel[c : c + L]
        best = None
        if prev is not None:  # local search first: edits only remove a little at a time
            lo = max(0, c + prev - 10 * FPS)
            hi = min(raw.frames, c + prev + 180 * FPS + L)
            k, s = _ncc_search(w, raw.mel[lo:hi])
            if s >= min_score:
                best = (lo + k - c, s)
        if best is None:
            k, s = _ncc_search(w, raw.mel)
            best = (k - c, s) if s >= min_score else None
        if best is None:
            matches.append(WindowMatch(c, None, 0.0))
        else:
            prev = best[0]
            matches.append(WindowMatch(c, best[0], best[1]))
    return matches


@dataclass
class Piece:
    corr_file: str
    corr_start: float
    corr_end: float
    raw_start: float
    raw_end: float


def _split_point(raw: Features, corr: Features, a: int, b: int, o1: int, o2: int) -> int:
    """Corrected frame in [a, b) where the source switches from offset o1 to offset o2."""
    lo, hi = max(0, a), min(corr.frames, b)
    lo = max(lo, -o1, -o2)
    hi = min(hi, raw.frames - o1, raw.frames - o2)
    if hi - lo < 2:
        return (a + b) // 2
    c = corr.mel[lo:hi]
    d1 = np.sum((c - raw.mel[lo + o1 : hi + o1]) ** 2, axis=1)
    d2 = np.sum((c - raw.mel[lo + o2 : hi + o2]) ** 2, axis=1)
    cost = np.concatenate([[0.0], np.cumsum(d1)]) + (np.sum(d2) - np.concatenate([[0.0], np.cumsum(d2)]))
    return lo + int(np.argmin(cost))


def _monotonic_chain(runs: list[list[WindowMatch]]) -> list[list[WindowMatch]]:
    """Keep the heaviest chain of runs whose raw positions increase.

    Within one corrected file the editor only removes/inserts material and never reorders it, so a
    run that maps backwards in the raw (typically windows straddling inserted silence) is spurious.
    """
    n = len(runs)
    raw_first = [r[0].corr_frame + r[0].offset for r in runs]
    raw_last = [r[-1].corr_frame + r[-1].offset for r in runs]
    best = [len(r) for r in runs]
    prev = [-1] * n
    for k in range(n):
        for p in range(k):
            if raw_first[k] > raw_last[p] - 3 * FPS and runs[k][0].offset > runs[p][-1].offset - 5 * FPS:
                if best[p] + len(runs[k]) > best[k]:
                    best[k], prev[k] = best[p] + len(runs[k]), p
    k = int(np.argmax(best))
    chain = []
    while k != -1:
        chain.append(runs[k])
        k = prev[k]
    return chain[::-1]


def align_file(raw: Features, corr: Features, name: str, tol_frames: int = 3) -> list[Piece]:
    ms = [m for m in _match_windows(raw, corr) if m.offset is not None]
    if not ms:
        return []
    # Group consecutive windows with (nearly) equal offsets into runs; drop 1-window outliers.
    runs: list[list[WindowMatch]] = [[ms[0]]]
    for m in ms[1:]:
        if abs(m.offset - runs[-1][-1].offset) <= tol_frames:
            runs[-1].append(m)
        else:
            runs.append([m])
    runs = [r for r in runs if len(r) >= 2] or runs
    runs = _monotonic_chain(runs)
    # A short run whose neighbours share one offset is a mis-located window, not a real edit
    # (it would mean removing and re-inserting the same fraction of a second).
    k = 1
    while k + 1 < len(runs):
        if len(runs[k]) <= 4 and abs(runs[k - 1][-1].offset - runs[k + 1][0].offset) <= tol_frames:
            runs[k - 1:k + 2] = [runs[k - 1] + runs[k + 1]]
        else:
            k += 1
    L = int(3.0 * FPS)
    pieces: list[Piece] = []
    start = 0
    for k, run in enumerate(runs):
        off = int(np.median([m.offset for m in run]))
        if k + 1 < len(runs):
            nxt = runs[k + 1]
            off2 = int(np.median([m.offset for m in nxt]))
            end = _split_point(raw, corr, run[-1].corr_frame, nxt[0].corr_frame + L, off, off2)
        else:
            end = corr.frames
        if end > start:
            pieces.append(Piece(name, start / FPS, end / FPS, (start + off) / FPS, (end + off) / FPS))
        start = end
    return pieces


@dataclass
class Edit:
    kind: str  # content_cut | pause_trim | inserted
    raw_start: float
    raw_end: float
    duration: float
    speech_ratio: float


def derive(raw_path: Path, corrected_paths: list[Path]) -> dict:
    raw = features(raw_path)
    speech_thr = np.percentile(raw.energy_db, 90) - 30
    pieces: list[Piece] = []
    for p in corrected_paths:
        pieces += align_file(raw, features(p), p.name)
    pieces.sort(key=lambda p: p.raw_start)
    edits: list[Edit] = []
    for a, b in zip(pieces, pieces[1:]):
        gap = b.raw_start - a.raw_end
        if gap > 0.05:
            seg = raw.energy_db[int(a.raw_end * FPS) : int(b.raw_start * FPS)]
            ratio = float(np.mean(seg > speech_thr)) if len(seg) else 0.0
            kind = "content_cut" if ratio >= 0.15 else "pause_trim"
            edits.append(Edit(kind, round(a.raw_end, 3), round(b.raw_start, 3), round(gap, 3), round(ratio, 2)))
        elif gap < -0.05 and a.corr_file == b.corr_file:
            edits.append(Edit("inserted", round(b.raw_start, 3), round(a.raw_end, 3), round(-gap, 3), 0.0))
    covered = (pieces[0].raw_start, pieces[-1].raw_end) if pieces else (0.0, 0.0)
    cuts = [e for e in edits if e.kind == "content_cut"]
    return {
        "raw": str(raw_path),
        "corrected": [str(p) for p in corrected_paths],
        "raw_duration": round(raw.frames / FPS, 2),
        "covered_raw_range": [round(covered[0], 3), round(covered[1], 3)],
        "summary": {
            "pieces": len(pieces),
            "content_cuts": len(cuts),
            "content_cut_seconds": round(sum(e.duration for e in cuts), 2),
            "pause_trims": sum(e.kind == "pause_trim" for e in edits),
            "pause_trim_seconds": round(sum(e.duration for e in edits if e.kind == "pause_trim"), 2),
            "inserted": sum(e.kind == "inserted" for e in edits),
        },
        "edits": [asdict(e) for e in edits],
        "pieces": [asdict(p) for p in pieces],
    }
