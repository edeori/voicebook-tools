"""Local binary pilot: given a possible restart, score removing its first take."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
import hashlib
import json
from collections import Counter
from pathlib import Path

import numpy as np
from rapidfuzz.fuzz import ratio

from .normalization import ends_sentence, trails_off

FEATURES = [
    "log_words",
    "log_seconds",
    "restart_gap",
    "prefix_coverage",
    "text_similarity",
    "sentence_end",
    "trailing_off",
    "asr_probability",
]


def candidates(words, *, extended=False):
    """Offer clause starts and nearby repeated words, independently of the edit labels."""
    max_words = 80 if extended else 40
    for j in range(1, len(words)):
        current = words[j]
        prev = words[j - 1]
        pause = current["start"] - prev["end"]
        for i in range(j - 1, max(-1, j - max_words - 1), -1):
            first = words[i]
            seconds = current["start"] - first["start"]
            if seconds > (45 if extended else 20):
                break
            if (seconds > 20 or j - i > 40) and (
                j + 1 >= len(words)
                or first["norm"] != current["norm"]
                or words[i + 1]["norm"] != words[j + 1]["norm"]
            ):
                continue
            if seconds <= 0:
                continue
            clause = (
                i == 0
                or first["start"] - words[i - 1]["end"] >= 0.3
                or ends_sentence(words[i - 1]["text"])
            )
            if first["norm"] != current["norm"] and not (clause and pause >= 0.25):
                continue
            left = [w["norm"] for w in words[i:j]]
            right = [w["norm"] for w in words[j : j + len(left)]]
            prefix = 0
            for a, b in zip(left, right):
                if a != b:
                    break
                prefix += 1
            features = [
                np.log1p(len(left)),
                np.log1p(seconds),
                np.clip(pause, -1, 4),
                prefix / len(left),
                ratio(" ".join(left), " ".join(right)) / 100,
                int(ends_sentence(prev["text"])),
                int(trails_off(prev["text"])),
                np.mean([w.get("probability") or 0 for w in words[i:j]]),
            ]
            yield {
                "word_start": i,
                "restart": j,
                "start": first["start"],
                "end": current["start"],
                "next_end": current["end"],
                "features": list(map(float, features)),
            }


def fit(rows, max_iter=100):
    x = np.array([r["features"] for r in rows])
    y = np.array([r["label"] for r in rows])
    if set(y) != {0, 1}:
        raise ValueError("Both verified classes are required for fitting")
    # Equal weight per source and per observed decision within a source.
    # Alternative candidate boundaries for the same edit share that weight.
    keys = [(r.get("source", ""), r.get("decision", i)) for i, r in enumerate(rows)]
    alternatives = Counter(keys)
    decisions = Counter(source for source, _ in alternatives)
    weights = np.array([1 / (alternatives[k] * decisions[k[0]]) for k in keys])
    weights *= len(alternatives) / weights.sum()
    return fit_arrays(x, y, weights, FEATURES, max_iter)


def fit_arrays(x, y, weights, names, max_iter=100):
    """Same regularized Newton solver, also available for dense temporal data."""
    if len(x) != len(y) or weights.shape != y.shape or not np.all(weights > 0):
        raise ValueError("Invalid feature matrix or weights")
    mean = np.average(x, axis=0, weights=weights)
    scale = np.sqrt(np.average((x - mean) ** 2, axis=0, weights=weights))
    scale[scale < 1e-8] = 1
    x = np.column_stack((np.ones(len(x)), (x - mean) / scale))
    beta = np.zeros(x.shape[1])
    penalty = np.diag([0.0] + [1.0] * (x.shape[1] - 1))
    for step in range(1, max_iter + 1):
        p = 1 / (1 + np.exp(-np.clip(x @ beta, -40, 40)))
        hessian = (x.T * (weights * p * (1 - p))) @ x + penalty
        delta = np.linalg.solve(hessian, x.T @ (weights * (p - y)) + penalty @ beta)
        # Damping prevents a rare positive class from sending a Newton step past the minimum.
        loss = (
            np.dot(weights, np.logaddexp(0, x @ beta) - y * (x @ beta))
            + 0.5 * beta @ penalty @ beta
        )
        for _ in range(24):
            trial = beta - delta
            logits = x @ trial
            trial_loss = (
                np.dot(weights, np.logaddexp(0, logits) - y * logits)
                + 0.5 * trial @ penalty @ trial
            )
            if trial_loss <= loss + 1e-10:
                break
            delta *= 0.5
        beta -= delta
        if np.max(abs(delta)) < 1e-6:
            break
    return {
        "features": names,
        "mean": mean.tolist(),
        "scale": scale.tolist(),
        "coefficients": beta[1:].tolist(),
        "intercept": beta[0],
        "iterations": step,
        "converged": bool(np.max(abs(delta)) < 1e-6),
        "threshold": 0.5,
    }


def score(model, features):
    if model["features"] != FEATURES:
        raise ValueError("Incompatible model features")
    z = (np.array(features) - model["mean"]) / model["scale"]
    return float(
        1 / (1 + np.exp(-np.clip(z @ model["coefficients"] + model["intercept"], -40, 40)))
    )


def predictions(analysis, model):
    ranked = []
    for row in candidates(analysis["transcript_words"], extended=model.get("extended", False)):
        guard = model.get("repeat_evidence", {})
        if row["restart"] - row["word_start"] < guard.get("min_words", 1):
            continue
        pause, prefix, similarity = row["features"][2:5]
        if (
            similarity < guard.get("similarity", 0)
            or prefix < guard.get("prefix", 0)
            or pause < guard.get("pause", -1)
        ):
            continue
        probability = score(model, row["features"])
        if probability >= model["threshold"]:
            left, right = model.get("boundary_adjustment", (0.0, 0.0))
            start, end = row["start"] + left, row["end"] + right
            if end - start >= 0.06:
                ranked.append({**row, "start": start, "end": end, "score": probability})
    chosen = []
    for row in sorted(ranked, key=lambda r: -r["score"]):
        if not any(row["start"] < r["end"] and r["start"] < row["end"] for r in chosen):
            chosen.append(row)
    return sorted(chosen, key=lambda r: r["start"])


def review(analysis, model, *, selected=None):
    """Emit the same review/export schema as the deterministic detector."""
    words = analysis["transcript_words"]
    groups = []
    if selected is None:
        selected = predictions(analysis, model)
    for index, row in enumerate(selected, 1):
        group = f"model{index}"
        i, j = row["word_start"], row["restart"]
        takes = []
        for n, (lo, hi) in enumerate([(i, j), (j, min(len(words), j + j - i))], 1):
            takes.append(
                {
                    "id": f"{group}_t{n}",
                    "word_start": lo,
                    "word_end": hi,
                    "start": words[lo]["start"],
                    "end": words[hi - 1]["end"],
                    "text": " ".join(w["text"] for w in words[lo:hi]),
                }
            )
        groups.append(
            {
                "id": group,
                "kind": "restart_candidate",
                "status": "REVIEW_REQUIRED",
                "takes": takes,
                "score": round(row["score"], 4),
                "suggested_keep_take_id": takes[-1]["id"],
                "suggested_cut": [[row["start"], row["end"]]],
                "reasons": ["Local pilot model. Listen to both takes before approving."],
            }
        )
    return {
        **analysis,
        "retake_groups": groups,
        "summary": {
            "groups": len(groups),
            "suggested": 0,
            "review_required": len(groups),
            "suggested_cut_seconds": round(
                sum(g["suggested_cut"][0][1] - g["suggested_cut"][0][0] for g in groups), 3
            ),
        },
    }


def merge_intervals(intervals):
    merged = []
    for a, b in sorted(intervals):
        if b <= a:
            continue
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(b, merged[-1][1])
        else:
            merged.append([a, b])
    return merged


def intersections(left, right):
    left, right = merge_intervals(left), merge_intervals(right)
    i = j = 0
    result = []
    while i < len(left) and j < len(right):
        a, b = left[i]
        c, d = right[j]
        if max(a, c) < min(b, d):
            result.append((max(a, c), min(b, d)))
        if b <= d:
            i += 1
        else:
            j += 1
    return result


def event_metrics(analysis, checks, proposals):
    words = [(w["start"], w["end"]) for w in analysis["transcript_words"]]
    speech = intersections(words, checks["kept"])
    # These are transcript-supported gaps, not manually identified flubs.
    word_spans = merge_intervals(words)
    starts = [a for a, _ in word_spans]
    ends = [b for _, b in word_spans]
    lo = analysis.get("window", {}).get("start", 0)
    hi = analysis.get("analyzed_seconds", analysis.get("duration_seconds", float("inf")))
    targets = []
    for a, b in checks["gaps"]:
        if a < lo or b > hi:
            continue
        overlap = word_spans[bisect_right(ends, a) : bisect_left(starts, b)]
        if sum(min(y, b) - max(x, a) for x, y in overlap) >= 0.2:
            targets.append((a, b))
    selected = merge_intervals(proposals)
    found = sum(
        any(max(0, min(d, b) - max(c, a)) >= 0.5 * (b - a) for c, d in selected) for a, b in targets
    )
    return {
        "proposals": len(proposals),
        "verified_gaps_with_words": len(targets),
        "gaps_at_least_half_covered": found,
        "kept_word_seconds_at_risk": round(
            sum(b - a for a, b in intersections(selected, speech)), 3
        ),
    }


def run(manifest, output):
    from .training_labels import examples

    entries = json.loads(Path(manifest).read_text())
    splits = {}
    all_rows = []
    audit = []
    for item in entries:
        source = str(Path(item["source"]).resolve(strict=True))
        if item["split"] not in ("train", "validation"):
            raise ValueError(f"Unknown split for {source}")
        with Path(source).open("rb") as handle:
            checksum = hashlib.file_digest(handle, "sha256").hexdigest()
        if checksum in splits:
            raise ValueError(f"Duplicate source: {source}")
        splits[checksum] = item["split"]
        rows, checks = examples(item)
        checks["source_sha256"] = checksum
        checks["analysis_sha256"] = hashlib.sha256(Path(item["analysis"]).read_bytes()).hexdigest()
        all_rows.extend(rows)
        audit.append(checks)
    train = [r for r in all_rows if r["split"] == "train"]
    model = fit(train)
    model.update(
        version=1,
        algorithm="L2 logistic regression",
        max_iterations=100,
        train_rows=len(train),
        train_positive=sum(r["label"] for r in train),
        training_sources=[
            c["source_sha256"] for entry, c in zip(entries, audit) if entry["split"] == "train"
        ],
    )

    summaries = []
    for item, checks in zip(entries, audit):
        rows = [r for r in all_rows if r["source"] == item["source"]]
        for r in rows:
            r["model_score"] = score(model, r["features"])

        def counts(rows, key, threshold):
            return {
                k: sum(int(r[key] >= threshold) == pred and r["label"] == truth for r in rows)
                for k, pred, truth in [("tp", 1, 1), ("fp", 1, 0), ("tn", 0, 0), ("fn", 0, 1)]
            }

        analysis = json.loads(Path(item["analysis"]).read_text())
        model_cuts = [(r["start"], r["end"]) for r in predictions(analysis, model)]
        old_cuts = [
            c
            for g in analysis["retake_groups"]
            if g["status"] == "SUGGESTED"
            for c in g["suggested_cut"]
        ]
        comparison = {
            "pilot": event_metrics(analysis, checks, model_cuts),
            "suggested": event_metrics(analysis, checks, old_cuts),
        }
        summaries.append(
            {
                "events": comparison,
                "source": item["source"],
                "split": item["split"],
                "rows": len(rows),
                "model": counts(rows, "model_score", 0.5),
                "suggested": counts(rows, "suggested", 1),
            }
        )
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    for name, obj in [
        ("model", model),
        ("examples", all_rows),
        ("report", {"audit": audit, "files": summaries}),
    ]:
        dest = output / (name + ".json")
        temp = dest.with_suffix(".tmp")
        temp.write_text(json.dumps(obj, indent=2, ensure_ascii=False))
        temp.replace(dest)
    return summaries


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.manifest, args.out), indent=2))
