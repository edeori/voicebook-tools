"""Learn review scores from audio, manuscript matches and verified edit decisions."""

from bisect import bisect_left

import numpy as np
from rapidfuzz.fuzz import ratio

from .acoustic import FEATURES, acoustic_rows
from .manuscript import alignment, discrepancies
from .normalization import ends_sentence
from .training import fit

TEXT = [
    "words",
    "aligned_fraction",
    "next_aligned",
    "phrase_similarity",
    "untranscribed",
    "sentence_end",
    "next_sentence_end",
    "manuscript_delta",
    "next_book_match",
    "word_edge_clearance",
]


def text_rows(rows, words, mapping, book):
    centers = [(w["start"] + w["end"]) / 2 for w in words]
    order = sorted(range(len(words)), key=centers.__getitem__)
    times = [centers[i] for i in order]
    for r in rows:
        a, b, c = r["start"], r["end"], r["restart"]
        i, j, k = [bisect_left(times, t) for t in (a, b, c)]
        active = order[i:j]
        after = order[k : k + max(3, len(active))]
        left = [words[n]["norm"] for n in active]
        right = [words[n]["norm"] for n in after]
        count = max(1, len(active))
        last = next((mapping[n] for n in reversed(order[max(0, i - 8) : i]) if n in mapping), None)
        following = next((mapping[n] for n in after if n in mapping), None)
        expected = book[last + 1 : last + 1 + len(after)] if last is not None else []
        clearance = min(
            a - words[order[i - 1]]["end"] if i else 1,
            words[order[k]]["start"] - c if k < len(order) else 1,
        )
        features = [
            len(left),
            sum(n in mapping for n in active) / count,
            sum(n in mapping for n in after) / max(1, len(after)),
            ratio(left, right[: len(left)]) / 100 if left else 0,
            int(not left),
            int(bool(active) and ends_sentence(words[active[-1]]["text"])),
            int(bool(after) and ends_sentence(words[after[-1]]["text"])),
            np.clip(following - last - 1, -5, 20)
            if last is not None and following is not None
            else 20,
            ratio(expected, right) / 100 if expected and right else 0,
            np.clip(clearance, -1, 1),
        ]
        yield dict(
            **{k: v for k, v in r.items() if k != "features"},
            features=r["features"] + list(map(float, features)),
        )


def train_model(rows, features):
    trained = fit(rows)
    if not trained["converged"]:
        raise ValueError("Nonconvergent fit")
    trained.update(features=features, examples=len(rows), positives=sum(r["label"] for r in rows))
    return trained


def predict(model, row):
    z = (np.array(row["features"]) - model["mean"]) / model["scale"]
    return float(
        1 / (1 + np.exp(-np.clip(z @ model["coefficients"] + model["intercept"], -40, 40)))
    )


def checks_for_review(source, words, book, models):
    mapping = alignment(words, book)
    rows = acoustic_rows(source)
    if len(models["repeat"]["features"]) > len(FEATURES):
        rows = text_rows(rows, words, mapping, book)
    by_start = {}
    for row in rows:
        for kind in ("repeat", "isolated"):
            if kind not in models:
                continue
            model = models[kind]
            if kind == "isolated" and row["end"] - row["start"] > 2:
                continue
            if len(model["features"]) != len(row["features"]):
                continue
            if (
                kind == "isolated"
                and len(model["features"]) > len(FEATURES)
                and not row["features"][len(FEATURES) + 4]
            ):
                continue
            probability = predict(model, row)
            if probability < model["threshold"]:
                continue
            key = row["start"]
            if key not in by_start or probability > by_start[key]["score"]:
                by_start[key] = {
                    "start": key,
                    "end": row["end"],
                    "restart": row["restart"],
                    "kind": kind,
                    "score": probability,
                }
    return {
        "review": list(by_start.values()),
        "pdf_checks": discrepancies(words, book, mapping),
        "words": len(words),
        "aligned": len(mapping),
    }


def sentence_audit(words, book, mapping, cuts):
    """Report each utterance that a proposal would split or remove without a matching copy."""
    from .training import intersections

    transcript = []
    start = 0
    for i, w in enumerate(words):
        if not ends_sentence(w["text"]) and i + 1 < len(words):
            continue
        indexes = [k for k in range(start, i + 1) if k in mapping]
        if indexes:
            a, b = mapping[indexes[0]], mapping[indexes[-1]] + 1
            crossed = [
                k for k in indexes if intersections([(words[k]["start"], words[k]["end"])], cuts)
            ]
            transcript.append(
                {
                    "start": words[start]["start"],
                    "end": w["end"],
                    "book_start": a,
                    "book_end": b,
                    "aligned": len(indexes),
                    "expected": " ".join(book[a:b]),
                    "affected_words": crossed,
                }
            )
        else:
            transcript.append(
                {
                    "start": words[start]["start"],
                    "end": w["end"],
                    "aligned": 0,
                    "affected_words": [],
                }
            )
        start = i + 1
    return transcript
