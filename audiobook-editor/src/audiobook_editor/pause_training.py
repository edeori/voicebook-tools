"""Waveform-based pause selection and cut boundary estimates, in source seconds."""

import numpy as np
import soundfile as sf

from .training import fit

NAMES = ["log_duration", "quiet_db", "left_db", "right_db", "left_activity", "right_activity"]
HOP = 0.02


def pause_candidates(path, start=0, end=None):
    levels = []
    with sf.SoundFile(path) as audio:
        hop = round(audio.samplerate * HOP)
        audio.seek(round(start * audio.samplerate))
        remaining = (
            min(len(audio), round(end * audio.samplerate) if end else len(audio)) - audio.tell()
        )
        while remaining >= hop:
            data = audio.read(min(remaining // hop, 1000) * hop, dtype="float32", always_2d=True)
            rms = np.mean(data.reshape(-1, hop, audio.channels) ** 2, axis=(1, 2))
            levels.append(10 * np.log10(1e-12 + rms))
            remaining -= len(data)
        step = hop / audio.samplerate
    if not levels:
        return []
    db = np.concatenate(levels)
    threshold = min(-38, max(-65, np.percentile(db, 85) - 32))
    quiet = db < threshold
    edges = np.flatnonzero(np.diff(np.r_[False, quiet, False]))
    rows = []
    for a, b in edges.reshape(-1, 2):
        duration = (b - a) * step
        if not 0.24 <= duration <= 15 or a < 10 or b + 10 > len(db):
            continue
        left, right = db[max(0, a - 35) : a], db[b : b + 35]
        rows.append(
            {
                "start": start + a * step,
                "end": start + b * step,
                "features": [
                    float(v)
                    for v in (
                        np.log1p(duration),
                        np.median(db[a:b]),
                        np.max(left),
                        np.max(right),
                        np.mean(left > threshold),
                        np.mean(right > threshold),
                    )
                ],
            }
        )
    return rows


def label_pauses(rows, checks, source):
    labeled = []
    gaps = np.array(checks["gaps"]).reshape(-1, 2)
    kept = np.array(checks["kept"]).reshape(-1, 2)
    for r in rows:
        a, b = r["start"], r["end"]
        # A pause-only label requires both edit boundaries within the acoustic pause.
        hits = gaps[
            (gaps[:, 0] >= a - 0.04) & (gaps[:, 1] <= b + 0.04) & (gaps[:, 1] - gaps[:, 0] >= 0.08)
        ]
        if len(hits) == 1:
            x, y = hits[0]
            target = [float(max(0, x - a)), float(max(0, b - y))]
            label = 1
        elif any((kept[:, 0] <= a + 0.02) & (kept[:, 1] >= b - 0.02)):
            label, target = 0, None
        else:
            continue
        labeled.append(dict(**r, label=label, target=target, source=source))
    return labeled


def fit_pauses(rows):
    model = fit(rows)
    model["features"] = NAMES
    pos = [r for r in rows if r["label"]]
    # Predict the pause remaining on either side of the edit, in seconds.
    # Medians in duration bands reduce sensitivity to a single unusually long pause.
    bands = []
    for lo, hi in [(0, 0.75), (0.75, 1.5), (1.5, 3), (3, 16)]:
        batch = [r for r in pos if lo <= r["end"] - r["start"] < hi]
        if len(batch) < 5:
            batch = pos
        bands.append([hi, *np.median([r["target"] for r in batch], axis=0).tolist()])
    model["margins"] = bands
    return model


def predict_pause(row, model):
    z = (np.array(row["features"]) - model["mean"]) / model["scale"]
    prob = float(
        1 / (1 + np.exp(-np.clip(z @ model["coefficients"] + model["intercept"], -40, 40)))
    )
    a, b = row["start"], row["end"]
    _, left, right = next(band for band in model["margins"] if b - a <= band[0])
    x, y = a + max(0.04, left), b - max(0.04, right)
    return prob, x, y


def pause_metrics(rows, model):
    tp = fp = fn = 0
    risk = 0.0
    errors = []
    for r in rows:
        prob, x, y = predict_pause(r, model)
        selected = prob >= model["threshold"] and y > x + 0.06
        if r["label"]:
            if selected:
                tp += 1
                errors.extend(
                    (abs(x - r["start"] - r["target"][0]), abs(y - r["end"] + r["target"][1]))
                )
            else:
                fn += 1
        elif selected:
            fp += 1
            risk += y - x
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "kept_pause_seconds": round(risk, 3),
        "boundary_median_ms": round(1000 * np.median(errors), 1) if errors else None,
        "boundary_p90_ms": round(1000 * np.percentile(errors, 90), 1) if errors else None,
    }


def add_pauses(analysis, model):
    """Add non-overlapping quiet edits to the existing editable project review schema."""
    from bisect import bisect_left

    groups = list(analysis["retake_groups"])
    occupied = [tuple(c) for g in groups for c in g["suggested_cut"]]
    words = analysis["transcript_words"]
    starts = [w["start"] for w in words]
    start = analysis.get("window", {}).get("start", 0)
    end = analysis.get("analyzed_seconds", analysis["duration_seconds"])
    for row in pause_candidates(analysis["source_audio"], start, end):
        prob, a, b = predict_pause(row, model)
        if (
            prob < model["threshold"]
            or b < a + 0.06
            or any(a < y + 0.06 and x < b + 0.06 for x, y in occupied)
        ):
            continue
        index = bisect_left(starts, a)
        gid = f"pause{len(groups) + 1}"
        take = {
            "id": gid + "_context",
            "word_start": index,
            "word_end": min(len(words), index + 1),
            "start": a,
            "end": b,
            "text": "",
        }
        groups.append(
            {
                "id": gid,
                "kind": "pause_trim",
                "status": "REVIEW_REQUIRED",
                "takes": [take],
                "score": round(prob, 3),
                "suggested_keep_take_id": take["id"],
                "suggested_cut": [[a, b]],
                "reasons": ["Szünetrövidítés a kézi vágásokon tanult határokkal."],
            }
        )
    groups.sort(key=lambda g: g["suggested_cut"][0][0])
    return {
        **analysis,
        "retake_groups": groups,
        "summary": {
            "groups": len(groups),
            "suggested": 0,
            "review_required": len(groups),
            "suggested_cut_seconds": round(
                sum(b - a for g in groups for a, b in g["suggested_cut"]), 3
            ),
        },
    }
