import json

import numpy as np
import pytest
import soundfile as sf

from audiobook_editor.cli import main


@pytest.fixture
def recording(tmp_path):
    source = tmp_path / "source.wav"
    samples = np.random.default_rng(42).integers(4000, 17000, (1000, 2), dtype=np.int16)
    sf.write(source, samples, 1000)
    analysis = tmp_path / "analysis.json"
    groups = [dict(id="rg1", suggested_cut=[[0.2, 0.4]]),
              dict(id="rg2", suggested_cut=[[0.7, 0.8]])]
    analysis.write_text(json.dumps(dict(source_audio=str(source), sample_rate=1000, channels=2,
                                        duration_seconds=1, retake_groups=groups)))
    return analysis, samples, tmp_path / "edited.wav"


@pytest.mark.parametrize("ids", [[], ["rg1"], ["rg2", "rg1"]])
def test_export_cli(recording, ids):
    analysis, samples, out = recording
    flags = ["--approve", *ids] if ids else []
    main(["export", str(analysis), "--out", str(out), *flags])
    data, rate = sf.read(out, dtype="int16")
    edl = json.loads(out.with_suffix(".edl.json").read_text())
    assert rate == 1000 and sf.info(out).subtype == "PCM_16"
    expected = samples.copy()
    for group, start, end in [("rg2", 700, 800), ("rg1", 200, 400)]:
        if group in ids:
            w = np.arange(1, 6)[:, None] / 6
            blend = np.floor(expected[start-5:start] * (1-w) + expected[end:end+5] * w)
            expected = np.concatenate((expected[:start-5], blend, expected[end+5:]))
    np.testing.assert_allclose(data, expected, atol=1)
    assert edl["output_frames"] == len(expected)
    assert edl["source_frames"] == len(samples)
    assert [cut["group_id"] for cut in edl["cuts"]] == sorted(ids)
    np.testing.assert_array_equal(sf.read(out.parent / "source.wav", dtype="int16")[0], samples)


@pytest.mark.parametrize("cuts", [[[0.4, 0.2]], [[-1, 0.2]], [[0.2, 1.2]],
                                  [[0.1, 0.5], [0.4, 0.8]], [[0, 1]]])
def test_invalid_cut_leaves_no_outputs(recording, cuts):
    path, _, out = recording
    doc = json.loads(path.read_text())
    doc["retake_groups"][0]["suggested_cut"] = cuts
    path.write_text(json.dumps(doc))
    with pytest.raises(SystemExit):
        main(["export", str(path), "--approve", "rg1", "--out", str(out)])
    assert not out.exists() and not out.with_suffix(".edl.json").exists()


def test_preserves_existing_source_and_sidecar(recording):
    path, _, out = recording
    for target in [out.parent / "source.wav", out.with_suffix(".edl.json")]:
        if not target.exists():
            target.write_bytes(b"existing")
        previous = target.read_bytes()
        dest = target if target.suffix == ".wav" else out
        with pytest.raises(SystemExit):
            main(["export", str(path), "--out", str(dest)])
        assert target.read_bytes() == previous


def test_quiet_boundaries(recording):
    path, samples, out = recording
    samples[180:190] = 0
    samples[380:390] = 0
    sf.write(out.parent / "source.wav", samples, 1000)
    main(["export", str(path), "--out", str(out), "--approve", "rg1"])
    cut, = json.loads(out.with_suffix(".edl.json").read_text())["cuts"]
    assert (cut["start_sample"], cut["end_sample"]) == (188, 388)


def test_studio_one_source_events(recording):
    from zipfile import ZipFile
    from xml.etree import ElementTree as ET
    analysis, samples, out = recording
    project = out.with_suffix(".song")
    main(["export", str(analysis), "--approve", "rg1", "--out", str(project)])
    with ZipFile(project) as archive:
        def read(name):
            return ET.fromstring(archive.read(name).replace(b"x:id=", b"role="))
        song = read("Song/song.xml")
        tracks = list(song.iter("MediaTrack"))
        mark, = [m for m in song.iter("MarkerEvent") if m.get("markerType")=="0"]
        assert mark.get("name")=="Vágás rg1" and float(mark.get("start"))==0.195
        clip = next(read("Song/mediapool.xml").iter("AudioClip"))
    assert [t.get("mute") for t in tracks] == ["0","1"]
    edited, raw = [list(t.iter("AudioEvent")) for t in tracks]
    assert [e.get("clipID") for e in edited+raw] == [clip.get("mediaID")]*3
    assert [tuple(round(float(e.get(k))*1000) for k in ("start","offset","length"))
            for e in edited+raw] == [(0,0,200),(195,400,600),(0,0,len(samples))]
    assert float(edited[0][0].get("fadeOut.length")) == float(edited[1][0].get("fadeIn.length")) == 0.005
    assert clip.find("Url").get("url") == "file://" + str(out.parent/"source.wav")


def test_draft_is_editable_only_and_records_decision_state(recording):
    analysis, _, wav = recording
    with pytest.raises(SystemExit):
        main(["export", str(analysis), "--draft", "--out", str(wav)])
    assert not wav.exists()
    main(["export", str(analysis), "--draft", "--out", str(wav.with_suffix(".song"))])
    edl = json.loads(wav.with_suffix(".edl.json").read_text())
    assert edl["decision_state"]=="proposed"
    assert [cut["group_id"] for cut in edl["cuts"]]==["rg1","rg2"]
