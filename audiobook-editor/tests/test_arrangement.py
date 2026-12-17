import json
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import numpy as np
import pytest
import soundfile as sf

from audiobook_editor.cli import main
from audiobook_editor.studio_one import review_in_seconds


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
        song = read("Song/song.xml")
        review_in_seconds(song)
        tracks = list(song.iter("MediaTrack"))
        clips = list(read("Song/mediapool.xml").iter("AudioClip"))
        strips = list(read("Devices/audiomixer.xml").iter("AudioTrackChannel"))
        assert len(tracks) == len(clips) == len(strips)
        for t, c, strip in zip(tracks, clips, strips):
            assert t.find("UID").get("uid") == strip.find("UID").get("uid")
            assert all(e.get("clipID") == c.get("mediaID") for e in t.iter("AudioEvent"))
        marks = {m.get("name"): float(m.get("start")) for m in song.iter("MarkerEvent")}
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


def test_musical_time_and_file_tempo(tmp_path):
    a = recording(tmp_path, "first", 48000, cut=True)
    b = recording(tmp_path, "second", 44100, stereo=True)
    out = tmp_path / "book.song"
    main(["auto-cut", a, b, "--out", str(out)])
    with ZipFile(out) as archive:
        def read(name):
            return ET.fromstring(archive.read(name).replace(b"x:id=", b"role="))
        doc = read("Song/song.xml")
        clips = list(read("Song/mediapool.xml").iter("AudioClip"))
        assert len(clips) == 2
        for clip in clips:
            tempo = clip.find("AudioTempoMap")
            assert tempo.get("tempoApproved") == "1"
            assert tempo.find("AudioTempoMapSegment").attrib == {"offset": "0", "tempo": "0.5"}
        assert doc.find("Attributes").get("stretch") == "1"
        assert next(doc.iter("TempoMapSegment")).get("tempo") == "0.5"
        assert next(doc.iter("MarkerTrack")).get("timeFormat") == "2"
        rows = json.loads(out.with_suffix(".edl.json").read_text())
        for track, row in zip(doc.iter("MediaTrack"), rows["tracks"], strict=True):
            assert track.get("timeFormat") == track.get("tempoFollow") == "2"
            for ev, seg in zip(track.iter("AudioEvent"), row["keep_segments"], strict=True):
                assert ev.get("timeFormat") == "2" and ev.get("speed") == "1"
                assert float(ev.get("start")) * 60/144 == pytest.approx(seg["timeline_seconds"]/1.2)
                assert float(ev.get("offset")) * row["sample_rate"]/2 == pytest.approx(seg["start_sample"])
                assert float(ev.get("length")) * row["sample_rate"]/2 == pytest.approx(
                    seg["end_sample"] - seg["start_sample"])
        for mark in doc.iter("MarkerEvent"):
            assert mark.get("timeFormat") == "2"
            if mark.get("markerType") == "3":
                assert float(mark.get("start")) * 60/144 == pytest.approx(rows["duration_seconds"]/1.2)


def test_tempo_toolbar_references_transport_macros(tmp_path):
    from base64 import b64decode
    from audiobook_editor.macro_page import export_tempo_kit
    export_tempo_kit(tmp_path)
    assert list(tmp_path.glob("*.macropage")) == [tmp_path/"Hangoskonyv.macropage"]
    with ZipFile(tmp_path/"Hangoskonyv.macropage") as archive:
        page = ET.fromstring(archive.read("macropage.xml"))
    toolbar, = page.findall("CommandBar.Page")
    assert toolbar.get("title") == "Hangoskönyv"
    assert len(list(toolbar.iter("CommandBar.Button"))) == 6
    buttons = toolbar.findall(".//CommandBar.Button[@command.category='Macros']")
    for button, command in zip(buttons, ["Increment Tempo", "Decrement Tempo"], strict=True):
        title = b64decode(button.get("command.name").split()[1]).decode()
        macro = ET.parse(tmp_path/(title+".studioonemacro")).getroot()
        assert macro.get("title") == title
        assert [c.attrib for c in macro] == [{"category":"Transport", "name":command}]*24
