import json
import numpy as np
import pymupdf
import pytest
import soundfile as sf

from audiobook_editor.arrangement import auto_cut
from audiobook_editor.navigation import page_marks, spoken_title
from test_arrangement import read_song


@pytest.mark.parametrize("gap", [0.6, 4.0])
def test_title_duration_and_page_mark_after_edit(tmp_path, gap):
    pdf = tmp_path / "book.pdf"
    with pymupdf.open() as doc:
        for i in range(48):
            doc.new_page()
        page = doc.new_page()
        page.insert_text((50, 50), "Epilógus", fontsize=18)
        page.insert_text((50, 100), "Itt indul a szöveg.", fontsize=11)
        doc.new_page().insert_text((50, 100), "Most pedig folytatjuk az utat.", fontsize=11)
        doc.save(pdf)
    wav = tmp_path / "one.wav"
    body = 1 + gap
    signal = np.r_[np.zeros(200), np.full(800, .2), np.zeros(round(gap*1000)), np.full(4000, .1)]
    sf.write(wav, signal, 1000)
    words = [dict(norm=w, start=t, end=t+.2) for w,t in zip(
        "epilógus itt indul a szöveg most pedig folytatjuk az utat".split(),
        [.2, body, body+.2, body+.4, body+.6, body+2, body+2.2, body+2.4, body+2.6, body+2.8])]
    words[0]["end"] = 1.
    analysis = tmp_path / "one.json"
    analysis.write_text(json.dumps(dict(source_audio=str(wav), sample_rate=1000, channels=1,
        duration_seconds=len(signal)/1000, transcript_words=words,
        retake_groups=[dict(id="pause", suggested_cut=[[1.1, 1.5]]),
                       dict(id="edit", suggested_cut=[[body+1, body+1.5]])])))
    output = tmp_path / "book.song"
    result = auto_cut([analysis], output, manuscript=pdf)
    tracks, marks = read_song(output)
    assert result["chapter_starts_seconds"] == [0]
    assert marks["Epilógus · 49. oldal"] == 0
    assert marks["50. oldal"] == pytest.approx(.5+.8+3+2-.505)
    title, text, _ = tracks[0].iter("AudioEvent")
    end = float(title.get("start")) + float(title.get("length")) - .03
    assert float(text.get("start")) + .03 - end == pytest.approx(3)


def test_numbered_heading_with_subtitle():
    words = [dict(norm=w) for w in "4 fejezet az eltévet lovas egy huszártiszt útja első mondat".split()]
    assert spoken_title(words, 0, "4. Az eltévedt lovas. Egy huszártiszt útja") == 7
    assert spoken_title(words, 0, "5. fejezet") is None


def test_removed_words_and_duplicate_pages():
    words = [{"start": i} for i in range(4)]
    segments = [dict(start_sample=100, end_sample=400, timeline_seconds=20)]
    assert list(page_marks(words, {0:50, 1:50, 2:50, 3:100}, segments, 100, {100})) == [(20, "50. oldal")]


def test_year_suffix_is_part_of_title():
    words = [dict(norm=w.strip("-"), text=w) for w in "háború 1919 -től 1922 -ig modern".split()]
    assert spoken_title(words, 0, "Háború 1919–1922") == 4


def test_part_and_first_heading_share_page(monkeypatch):
    from audiobook_editor.navigation import locate
    from types import SimpleNamespace
    words = [dict(start=i*2,end=i*2+1,norm=w) for i,w in enumerate(
        "előszó 1 rész bevezető kalandozások első fejezet történet egy diplomatáról itt kezdődik".split())]
    monkeypatch.setattr("audiobook_editor.navigation.quiet_gap",
                        lambda audio,t,before,after: round(t*1000))
    headings,_ = locate(SimpleNamespace(samplerate=1000), words, {3:0,4:1,7:2},
                        [9,9,9], {9:"I. Bevezető kalandozások 1. Történet egy diplomatáról"}, [0])
    assert list(headings.values())[0][1:] == (9,19000)
