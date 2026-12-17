"""Rebase the selected RX timeline of a constant 120 BPM Studio One session."""

import copy
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

import soundfile as sf

from .studio_one import beats, node, set_file_tempo, write_song
from .training_labels import anchored


def xml(archive, name):
    return ET.fromstring(archive.read(name).replace(b"x:id=", b"x_id="))


def extract(item):
    path = Path(item["song"])
    source = Path(item["source"])
    with ZipFile(path) as archive:
        song = xml(archive, "Song/song.xml")
        pool = xml(archive, "Song/mediapool.xml")
    media = {c.get("mediaID"): c for c in pool.iter("AudioClip")}

    def locate(clip):
        url = clip.find("Url").get("url")
        return path.parent.parent / ("RX" if "/RX/" in url else "") / Path(url).name

    markers = sorted(
        (float(m.get("start", 0)) * 0.5, m.get("name")) for m in song.iter("MarkerEvent")
    )
    events = []
    for track in song.iter("MediaTrack"):
        if track.get("name") in ("validate", "check"):
            continue
        for e in track.findall("List[@x_id='Events']/AudioEvent"):
            clip = media[e.get("clipID")]
            if e.get("mute") == "1":
                continue
            if track.get("timeFormat") != "2" or e.get("speed", "1") != "1":
                raise ValueError("Unsupported track format")
            unit = {"0": 1, "2": 0.5}[e.get("timeFormat")]
            events.append(
                {
                    "file": str(locate(clip)),
                    "clock": float(e.get("start", 0)) * 0.5,
                    "offset": float(e.get("offset", 0)) * unit,
                    "length": float(e.get("length")) * unit,
                    "original": e,
                    "clip": clip,
                }
            )
    main = sorted([r for r in events if Path(r["file"]) == source], key=lambda r: r["clock"])
    origin = max(t for t, _ in markers if t <= main[0]["clock"])
    stop = max(r["clock"] + r["length"] for r in main)
    if any(
        float(t.get("tempo")) != 0.5
        for t in song.iter("TempoMapSegment")
        if float(t.get("start", 0)) < stop * 2
    ):
        raise ValueError("Variable tempo requires an explicit mapping")
    selected = sorted(
        [r for r in events if origin <= r["clock"] < stop - 1e-6], key=lambda r: r["clock"]
    )
    chapters = []
    for n, (t, name) in enumerate(markers, 1):
        if origin <= t < stop:
            (mix,) = path.parent.glob(f"Mixdown/Mixdown/Mixdown - {n:02} *.wav")
            chapters.append({"start": t - origin, "title": name, "mix": str(mix), "number": n})
    for r in selected:
        r["start"] = r["clock"] - origin
        chapter = next(c for c in reversed(chapters) if c["start"] <= r["start"])
        r["chapter"] = chapter["number"]
        r["mix_start"] = r["start"] - chapter["start"]
        with sf.SoundFile(r["file"]) as raw, sf.SoundFile(chapter["mix"]) as mix:
            if (
                abs(
                    raw.frames - int(r["clip"].find("Attributes[@x_id='format']").get("frameCount"))
                )
                > 1
            ):
                raise ValueError("Wrong linked source")
            duration = min(1.5, r["length"] * 0.4)
            r["anchors"] = sum(
                int(anchored(raw, mix, r["offset"] + d, r["mix_start"] + d, duration))
                for d in ((r["length"] - duration) * 0.15, (r["length"] - duration) * 0.85)
            )
    return selected, chapters, origin, stop - origin


def reference_song(item, dest):
    source = Path(item["source"])
    events, chapters, origin, length = extract(item)
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(dir=dest.parent) as tmp, sf.SoundFile(source) as raw:
        skeleton = Path(tmp) / "source.song"
        write_song(
            skeleton,
            dest.stem,
            source,
            raw,
            [{"start_sample": 0, "end_sample": len(raw), "crossfade_samples": 0}],
            [],
        )
        with ZipFile(skeleton) as archive:
            docs = {n: xml(archive, n) for n in archive.namelist()}
    song = docs["Song/song.xml"]
    edited, original = song.iter("MediaTrack")
    edited.set("name", "Kézi vágás – Studio One")
    next(docs["Devices/audiomixer.xml"].iter("AudioTrackChannel")).set("label", edited.get("name"))
    folder = next(docs["Song/mediapool.xml"].iter("MediaFolder"))
    folder[:] = []
    target = edited.find("List[@x_id='Events']")
    target[:] = []
    clips = {}
    for r in events:
        event = copy.deepcopy(r.pop("original"))
        media = r.pop("clip")
        if r["file"] not in clips:
            clip = copy.deepcopy(media)
            clip.find("Url").set("url", "file://" + r["file"])
            clip.set(
                "useCount",
                str(sum(e["file"] == r["file"] for e in events) + int(r["file"] == str(source))),
            )
            clips[r["file"]] = clip
            set_file_tempo(clip)
            folder.append(clip)
        if event.get("timeFormat") == "0":
            for curve in event.findall("Attributes"):
                for key in ("fadeIn.length", "fadeOut.length"):
                    if key in curve.attrib:
                        curve.set(key, beats(float(curve.get(key))))
        event.set("timeFormat", "2")
        for k in ("start", "offset", "length"):
            event.set(k, beats(r[k]))
        target.append(event)
    next(original.iter("AudioEvent")).set("clipID", clips[str(source)].get("mediaID"))
    markers = next(song.iter("MarkerTrack"))
    markers.find("MarkerEvent[@markerType='3']").set("start", beats(length))
    for chapter in chapters:
        node(
            markers,
            "MarkerEvent",
            markerType=0,
            timeFormat=2,
            start=beats(chapter["start"]),
            name=chapter["title"],
        )
    docs["metainfo.xml"].find("Attribute[@id='Media:Length']").set("value", str(length))
    with ZipFile(dest, "x", ZIP_DEFLATED) as out:
        for name, doc in docs.items():
            out.writestr(
                name,
                ET.tostring(doc, encoding="utf-8", xml_declaration=True).replace(
                    b"x_id=", b"x:id="
                ),
            )
    return {"origin": origin, "length": length, "chapters": chapters, "events": events}
