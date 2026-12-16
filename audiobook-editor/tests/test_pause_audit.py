import sys
from pathlib import Path
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pause_audit import shift, anchors, summarize


def test_timeline_changes_include_inserted_space_and_cancel_file_offset():
    # A half-second source cut with 0.8 seconds inserted grows the pause by 0.3s.
    events = [(100, 0, 1), (101.8, 1.5, 2)]
    assert shift(events, 1.8) - shift(events, .8) == pytest.approx(.3)
    assert shift(events, 1.1) is None
    assert shift(events + [(104, 0, .9)], .5) is None


def test_anchors_and_direction():
    power = np.r_[1, np.zeros(12), 1, np.zeros(6), 1]
    assert list(anchors(power, .01)) == [(.005, .135)]
    rows = [dict(manual=-.3, auto=-.2), dict(manual=.4, auto=-.4), dict(manual=-.2, auto=0)]
    stats = summarize(rows, "auto")
    assert stats["shortened"] == stats["proposed"] == 2
    assert stats["correct"] == stats["opposite"] == stats["close"] == 1
