"""Waveform candidates independent of the ASR and the Studio One edit labels."""

import numpy as np
import soundfile as sf
import soxr

FEATURES = [
    "seconds",
    "gap_before",
    "gap_after",
    "rms",
    "burst",
    "high_band",
    "flatness",
    "modulation",
    "prefix_similarity",
    "relative_length",
    "following_duration",
    "delay",
]


def frames(path):
    blocks = []
    with sf.SoundFile(path) as audio:
        for chunk in audio.blocks(blocksize=audio.samplerate * 30, dtype="float32", always_2d=True):
            x = soxr.resample(chunk.mean(axis=1), audio.samplerate, 8000)
            x = x[: len(x) // 160 * 160].reshape(-1, 160)
            if not len(x):
                continue
            power = np.abs(np.fft.rfft(x * np.hanning(160), axis=1)[:, 1:]) ** 2 + 1e-12
            bands = 10 * np.log10(power.reshape(-1, 16, 5).mean(axis=2))
            rms = 10 * np.log10(1e-12 + np.mean(x * x, axis=1))
            flatness = np.exp(np.log(power).mean(axis=1)) / power.mean(axis=1)
            blocks.append(np.column_stack((rms, flatness, bands)).astype("float32"))
    return np.concatenate(blocks)


def islands(data):
    db = data[:, 0]
    active = np.flatnonzero(db > np.clip(np.percentile(db, 85) - 30, -62, -38))
    if len(active) == 0:
        return []
    spans = []
    for group in np.split(active, np.flatnonzero(np.diff(active) > 10) + 1):
        if len(group) >= 4:
            spans.append((int(group[0]), int(group[-1] + 1)))
    return spans


def similarity(a, b):
    # Compare normalized spectral shapes at several plausible relative reading speeds.
    size = min(150, len(a), len(b))
    if size < 12:
        return 0.0
    positions = np.linspace(0, size - 1, 36)
    x = a[positions.astype(int)]
    values = []
    for speed in (0.85, 1.0, 1.15):
        indices = (positions * speed).astype(int)
        valid = indices < len(b)
        values.append(np.mean(np.sum(x[valid] * b[indices[valid]], axis=1)))
    return float(max(values))


def acoustic_rows(path):
    data = frames(path)
    spans = islands(data)
    spectrum = data[:, 2:]
    z = spectrum - spectrum.mean(axis=0)
    z -= z.mean(axis=1, keepdims=True)
    z /= np.maximum(1e-6, np.linalg.norm(z, axis=1, keepdims=True))
    for k in range(1, len(spans) - 1):
        a, b = spans[k]
        db = data[a:b, 0]
        if b - a > 2000:
            continue
        before = a - spans[k - 1][1]
        after = spans[k + 1][0] - b
        base = [
            (b - a) / 50,
            before / 50,
            after / 50,
            db.mean(),
            db.max() - db.mean(),
            spectrum[a:b, 9:].mean() - spectrum[a:b, :6].mean(),
            data[a:b, 1].mean(),
            np.std(db),
        ]
        for j in range(k + 1, min(k + 5, len(spans))):
            c, d = spans[j]
            if c - a > 2250:
                break
            sim = similarity(z[a:b], z[c:d])
            if j > k + 1 and sim < 0.35:
                continue
            yield {
                "start": a / 50,
                "end": b / 50,
                "restart": c / 50,
                "next_end": d / 50,
                "features": list(
                    map(float, base + [sim, (b - a) / (d - c), (d - c) / 50, (c - a) / 50])
                ),
            }


def label_rows(rows, checks, source):
    out = []
    for r in rows:
        a, b = r["start"], r["end"]
        c = r["restart"]
        # Never pass reference positions to the feature generator.
        removed = next(((x, y) for x, y in checks["gaps"] if x <= a + 0.03 and y >= b - 0.03), None)
        retained = any(x <= a + 0.03 and y >= b - 0.03 for x, y in checks["kept"])
        if removed and not retained:
            x, y = removed
            action = "isolated" if b - a <= 2 and x >= a - 1.5 and y <= b + 1.5 else "retake"
            target = [a - x, c - y]
            decision = f"cut-{x}"
        elif retained and not removed:
            action = "keep"
            target = None
            decision = f"keep-{a}"
        else:
            continue
        out.append(dict(**r, source=source, decision=decision, action=action, target=target))
    return out
