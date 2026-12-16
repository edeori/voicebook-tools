import numpy as np

from audiobook_editor.training import FEATURES, candidates, fit, score


def test_fit_converges_and_roundtrips():
    rows = [
        {"features": [x] + [0] * (len(FEATURES) - 1), "label": int(x > 0)}
        for x in [-3, -2, -1, 1, 2, 3]
    ]
    model = fit(rows)
    assert model["converged"] and model["iterations"] < 100
    assert score(model, rows[1]["features"]) < 0.5 < score(model, rows[-1]["features"])


def test_candidates_are_source_timed():
    words = [
        {"text": t, "norm": t, "start": n * 0.4, "end": n * 0.4 + 0.3}
        for n, t in enumerate(["az", "ajtó", "az", "ajtó", "zárva"])
    ]
    match = next(r for r in candidates(words) if r["word_start"] == 0 and r["restart"] == 2)
    assert match["start"] == 0 and match["end"] == 0.8
    assert np.isfinite(match["features"]).all()


def test_metrics_deduplicate_overlapping_cuts_and_word_timestamps():
    from audiobook_editor.training import event_metrics

    words = [{"start": 0, "end": 2}, {"start": 1, "end": 3}, {"start": 4, "end": 5}]
    checks = {"kept": [(0, 3)], "gaps": [(3, 5)]}
    res = event_metrics({"transcript_words": words}, checks, [(1, 4), (1.5, 4.5)])
    assert res["kept_word_seconds_at_risk"] == 2
    assert res["gaps_at_least_half_covered"] == 1
