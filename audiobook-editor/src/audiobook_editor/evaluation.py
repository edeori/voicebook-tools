"""Score detector output (analysis.json) against audio-derived ground truth (ground_truth.json).

Event-overlap scoring inside the raw range covered by the corrected files:
  - a ground-truth content cut is FOUND if any proposed cut overlaps it by >= min_overlap
    (fraction of the shorter interval)
  - a proposed cut is a TRUE POSITIVE if it overlaps a ground-truth content cut the same way
  - false-deletion risk: proposed cut seconds lying in audio the editor KEPT
"""

from __future__ import annotations

from .models import Word


def _ov(a: tuple[float, float], b: tuple[float, float]) -> float:
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0]))


def _hit(a, b, min_overlap: float) -> bool:
    shorter = max(1e-6, min(a[1] - a[0], b[1] - b[0]))
    return _ov(a, b) / shorter >= min_overlap


def evaluate(analysis: dict, gt: dict, min_overlap: float = 0.3) -> dict:
    lo, hi = gt["covered_raw_range"]
    truth = [(e["raw_start"], e["raw_end"]) for e in gt["edits"] if e["kind"] == "content_cut"]
    props = []
    for g in analysis["retake_groups"]:
        for c in g["suggested_cut"]:
            if lo <= c[0] <= hi:
                props.append({"cut": tuple(c), "group": g})
    found = [any(_hit(t, p["cut"], min_overlap) for p in props) for t in truth]
    tp = [any(_hit(p["cut"], t, min_overlap) for t in truth) for p in props]

    # Seconds of proposed cuts outside every real cut (and outside pause trims) = would delete kept audio.
    removed = [(e["raw_start"], e["raw_end"]) for e in gt["edits"] if e["kind"] in ("content_cut", "pause_trim")]
    risk = sum(max(0.0, (p["cut"][1] - p["cut"][0]) - sum(_ov(p["cut"], r) for r in removed)) for p in props)

    words = [Word.from_dict(w) for w in analysis["transcript_words"]]

    def text_in(a: float, b: float) -> str:
        return " ".join(w.text for w in words if a - 0.05 <= w.start < b + 0.05)

    missed = [
        {"raw_start": t[0], "raw_end": t[1], "duration": round(t[1] - t[0], 2), "asr_text": text_in(*t),
         "following_text": text_in(t[1], t[1] + 6)}
        for t, f in zip(truth, found) if not f
    ]
    false_pos = [
        {"cut": p["cut"], "group": p["group"]["id"], "status": p["group"]["status"], "kind": p["group"]["kind"],
         "takes": [t["text"] for t in p["group"]["takes"]]}
        for p, ok in zip(props, tp) if not ok
    ]
    by_status = {}
    for p, ok in zip(props, tp):
        s = by_status.setdefault(p["group"]["status"], {"proposed": 0, "true_positive": 0})
        s["proposed"] += 1
        s["true_positive"] += int(ok)
    n_t, n_p = len(truth), len(props)
    return {
        "ground_truth_content_cuts": n_t,
        "proposed_cuts": n_p,
        "recall": round(sum(found) / n_t, 3) if n_t else None,
        "precision": round(sum(tp) / n_p, 3) if n_p else None,
        "by_status": by_status,
        "false_deletion_risk_seconds": round(risk, 2),
        "missed": missed,
        "false_positives": false_pos,
    }
