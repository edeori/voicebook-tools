import json
from types import SimpleNamespace

import numpy as np
import pymupdf
import pytest
import soundfile as sf
from test_arrangement import read_song

from audiobook_editor import postcheck as pc
from audiobook_editor.arrangement import auto_cut


def utterance(text):
    return [
        {"norm": w, "text": w, "start": i + 0.15, "end": i + 0.75, "probability": 0.98}
        for i, w in enumerate(text.split())
    ]


FULL = "egy kis kutya gyorsan szalad haza a nagy kertbe"
CUT = "egy kis kutya haza a nagy kertbe"


@pytest.mark.parametrize("case", ["restored", "absent", "uncertain", "rollback", "asr_dropout"])
def test_verify_export(tmp_path, monkeypatch, case):
    path = tmp_path / "source.wav"
    sf.write(path, np.full(9000, 0.2), 1000)
    pdf = tmp_path / "book.pdf"
    with pymupdf.open() as doc:
        doc.new_page().insert_text((50, 50), FULL)
        doc.save(pdf)
    analysis = tmp_path / "analysis.json"
    analysis.write_text(
        json.dumps(
            {
                "source_audio": str(path),
                "sample_rate": 1000,
                "channels": 1,
                "duration_seconds": 9,
                "transcript_words": utterance(FULL),
                "retake_groups": [{"id": "r1", "suggested_cut": [[3.0, 5.0]]}],
            }
        )
    )
    raw = utterance(CUT if case == "absent" else FULL)
    if case == "uncertain":
        raw[3]["probability"] = 0.1
    calls = []

    def recognize(x):
        calls.append(len(x))
        if len(calls) == 2:
            return raw
        if case == "asr_dropout" and len(calls) == 3 or case == "restored" and len(calls) == 4:
            return utterance(FULL)
        return utterance(CUT)

    monkeypatch.setattr(pc, "_recognize", recognize)
    out = tmp_path / "test.song"
    edl = auto_cut([analysis], out, manuscript=pdf, verify_pdf=True)
    assert calls[:2] == [round(6.995 * 16000), 9 * 16000]
    tracks, marks = read_song(out)
    assert len(list(tracks[0].iter("AudioEvent"))) == (1 if case == "restored" else 2)
    assert bool(edl["postcheck"]["restored"]) == (case == "restored")
    assert ("Hiány? · 1. oldal · gyorsan szalad" in marks) == (
        case in {"absent", "uncertain", "rollback"}
    )
    assert edl["duration_seconds"] == pytest.approx((9 if case == "restored" else 6.995) + 5)


def test_seams_and_silence(tmp_path, monkeypatch):
    src = tmp_path / "mono.wav"
    sf.write(src, np.full(48000, 0.2), 1000)
    segments = [
        {"start_sample": 0, "end_sample": 23000, "timeline_seconds": 5, "crossfade_samples": 0},
        {"start_sample": 23000, "end_sample": 48000, "timeline_seconds": 30, "crossfade_samples": 0},
    ]
    track = SimpleNamespace(source=src, audio=sf.info(src), segments=segments)
    lengths = []

    def recognize(x):
        lengths.append(len(x) // 16000)
        if len(lengths) == 1:
            assert not x[24 * 16000 : 24 * 16000 + 500].any()
        return [{"start": t, "end": t + 0.2, "norm": "alma"} for t in (0, 2, 24)]

    monkeypatch.setattr(pc, "_recognize", recognize)
    words = pc._listen(track, 5, 55, lambda _: None)
    assert lengths == [26, 28, 4]
    assert [w["start"] for w in words] == [5, 7, 29, 51, 53]


def test_document_edges_and_page_numbers():
    text = ("kezdet " + FULL + " 2 befejezés").split()
    gaps, matched, total = pc._gaps(utterance(FULL), text, [1] * (len(text) - 2) + [2, 2])
    assert [g["expected"] for g in gaps] == [["kezdet"], ["befejezés"]]
    assert len(matched) == total - 2


def test_gap_between_tracks_checks_both_sources_and_marks_left_edge(tmp_path, monkeypatch):
    tracks = []
    for i in range(2):
        src = tmp_path / f"{i}.wav"
        sf.write(src, np.full(4000, 0.1), 1000)
        segments = [
            {
                "start_sample": 0,
                "end_sample": 4000,
                "timeline_seconds": 10 * i + 0.5,
                "crossfade_samples": 0,
            }
        ]
        tracks.append(SimpleNamespace(source=src, audio=sf.info(src), segments=segments))
    calls = []

    def listen(track, a, b, progress, *, source=False):
        calls.append((track.source.stem, source))
        text = "egy kis kutya" if track is tracks[0] else "haza a nagy kertbe"
        return [dict(w, start=w["start"] + a, end=w["end"] + a) for w in utterance(text)]

    monkeypatch.setattr(pc, "_listen", listen)
    project = {"tracks": [{"cuts": []}, {"cuts": []}], "markers": [], "warnings": []}
    _, result = pc.verify(tracks, project, FULL.split(), [1] * 3 + [2] * 6, None, lambda _: None)
    assert calls == [("0", False), ("1", False), ("0", True), ("1", True)]
    assert result["markers"] == [(3.25, "Hiány? · 2. oldal · gyorsan szalad")]


def test_short_document_does_not_need_a_trigram():
    gaps, matched, _total = pc._gaps(utterance("egy kutya"), ["egy", "kis", "kutya"], [1] * 3)
    assert matched == {0, 2} and gaps[0]["expected"] == ["kis"]
