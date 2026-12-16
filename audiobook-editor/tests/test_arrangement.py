import json
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import numpy as np
import pytest
import soundfile as sf

from audiobook_editor.cli import main


def recording(tmp_path, name, rate, stereo=False, cut=False):
    path = tmp_path / (name + ".wav")
    samples = np.zeros(2 * rate)
    samples[rate//5:rate*4//5] = .1
    samples[rate*6//5:rate*9//5] = -.1
    if stereo:
        samples = np.column_stack([np.zeros_like(samples), samples])
    sf.write(path, samples, rate)
    analysis = path.with_suffix(".json")
    groups = [dict(id="r1", suggested_cut=[[.4, .5]])] if cut else []
    analysis.write_text(json.dumps(dict(source_audio=str(path), sample_rate=rate,
                                        channels=2 if stereo else 1, duration_seconds=2,
                                        retake_groups=groups)))
    return str(analysis)


def read_song(path):
    with ZipFile(path) as archive:
        def read(name):
            return ET.fromstring(archive.read(name).replace(b"x:id=", b"role="))
        tracks = list(read("Song/song.xml").iter("MediaTrack"))
        clips = list(read("Song/mediapool.xml").iter("AudioClip"))
        strips = list(read("Devices/audiomixer.xml").iter("AudioTrackChannel"))
        assert len(tracks) == len(clips) == len(strips)
        for t, c, strip in zip(tracks, clips, strips):
            assert t.find("UID").get("uid") == strip.find("UID").get("uid")
            assert all(e.get("clipID") == c.get("mediaID") for e in t.iter("AudioEvent"))
        marks = {m.get("name"): float(m.get("start")) for m in read("Song/song.xml").iter("MarkerEvent")}
        return tracks, marks


def test_chapters(tmp_path):
    a = recording(tmp_path, "Z", 1000, cut=True)
    b = recording(tmp_path, "Á", 2000, stereo=True)
    out = tmp_path / "book.song"
    args = ["auto-cut", a, b, "--out", str(out)]
    main(args)
    tracks, marks = read_song(out)
    assert [t.get("name") for t in tracks] == ["Z", "Á"]
    assert [len(list(t.iter("AudioEvent"))) for t in tracks] == [2, 1]
    # Active content 1.6 s minus cut and 5 ms crossfade. 30 ms handles lie within padding.
    assert marks == pytest.approx({"Start": 0, "2. fejezet": 6.495, "End": 13.095})
    assert float(next(tracks[1].iter("AudioEvent")).get("start")) == pytest.approx(6.965)
    with pytest.raises(SystemExit):
        main(args)


def test_continuation_and_internal_chapter(tmp_path):
    a = recording(tmp_path, "first", 1000)
    b = recording(tmp_path, "second", 1000)
    out = tmp_path / "book.song"
    main(["auto-cut", a, b, "--chapter", "1:0", "--chapter", "2:1", "--out", str(out)])
    tracks, marks = read_song(out)
    event = next(tracks[0].iter("AudioEvent"))
    second = list(tracks[1].iter("AudioEvent"))
    assert len(second) == 2
    assert float(event.get("start")) + float(event.get("length")) == pytest.approx(float(second[0].get("start")))
    assert marks == pytest.approx({"Start": 0, "2. fejezet": 7.6, "End": 13.2})


@pytest.mark.parametrize("time", ["1:0.4", "1:2", "2:0", "1:0"])
def test_invalid_chapter(tmp_path, time):
    a = recording(tmp_path, "first", 1000)
    out = tmp_path / "book.song"
    with pytest.raises(SystemExit):
        main(["auto-cut", a, "--chapter", "1:0", "--chapter", time, "--out", str(out)])
    assert not list(tmp_path.glob("*.song")) and not list(tmp_path.glob("*.edl.json"))
