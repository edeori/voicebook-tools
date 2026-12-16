import errno

import numpy as np
import pytest
import soundfile as sf

from audiobook_editor.export import _publish
from audiobook_editor.pause_training import (
    label_pauses,
    pause_candidates,
    predict_pause,
)


def test_removable_drive_publish_is_exclusive(tmp_path, monkeypatch):
    def unsupported(*args):
        raise OSError(errno.ENOTSUP, "no hard links")

    monkeypatch.setattr("os.link", unsupported)
    source, dest = tmp_path / "source", tmp_path / "dest"
    source.write_bytes(b"song")
    _publish(source, dest)
    assert dest.read_bytes() == b"song"
    source.write_bytes(b"another")
    with pytest.raises(FileExistsError):
        _publish(source, dest)
    assert dest.read_bytes() == b"song"


def test_pause_boundaries_and_partial_file_time(tmp_path):
    p = tmp_path / "source.wav"
    samples = np.full(32000, 0.2, dtype="float32")
    samples[16000:24000] = 0
    sf.write(p, samples, 8000)
    (row,) = pause_candidates(p, start=1.5, end=3.5)
    assert (row["start"], row["end"]) == (2, 3)
    checks = {"gaps": [(2.2, 2.8)], "kept": [(1, 2.2), (2.8, 4)]}
    (labeled,) = label_pauses([row], checks, "source")
    assert labeled["label"] == 1
    assert np.allclose(labeled["target"], [0.2, 0.2])
    model = {
        "mean": [0] * 6,
        "scale": [1] * 6,
        "coefficients": [0] * 6,
        "intercept": 0,
        "margins": [[16, 0.2, 0.2]],
    }
    assert predict_pause(row, model) == (0.5, 2.2, 2.8)


def test_excerpt_excludes_unobservable_reference_boundaries():
    from audiobook_editor.training import event_metrics

    analysis = dict(
        window=dict(start=5), analyzed_seconds=10, transcript_words=[dict(start=5, end=10)]
    )
    checks = dict(gaps=[(4, 6), (7, 8), (9, 11)], kept=[])
    metrics = event_metrics(analysis, checks, [(7, 8)])
    assert metrics["verified_gaps_with_words"] == metrics["gaps_at_least_half_covered"] == 1
