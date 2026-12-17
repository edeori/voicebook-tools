"""Write a Studio One 7 song with editable source events."""

from bisect import bisect_left
from types import SimpleNamespace
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from .macro_page import arrangement_toolbar


def uid():
    return "{" + str(uuid4()).upper() + "}"


def node(parent, tag, role=None, **attrs):
    if role:
        attrs["x:id"] = role
    return ET.SubElement(parent, tag, {key: str(value) for key, value in attrs.items()})


def write_song(path: Path, title, source: Path, audio, segments, cuts, *, draft=False):
    cursor = 0
    for seg in segments:
        cursor -= seg["crossfade_samples"]
        seg["timeline_seconds"] = cursor / audio.samplerate
        cursor += seg["end_sample"] - seg["start_sample"]
    track = SimpleNamespace(source=source, audio=audio, segments=segments,
                            label="Javasolt vágások" if draft else "Vágott narráció")
    offsets = [seg["start_sample"] for seg in segments]
    markers = []
    for cut in cuts:
        index = bisect_left(offsets, cut["end_sample"])
        when = segments[index]["timeline_seconds"] if index < len(segments) else cursor / audio.samplerate
        markers.append((when, ("Javaslat " if draft else "Vágás ") + cut["group_id"]))
    write_arrangement(path, title, [track], markers, cursor / audio.samplerate, raw=True)
    return cursor


def write_arrangement(path, title, items, chapter_marks, duration, *, raw=False):
    main = uid()
    rate = items[0].audio.samplerate
    song = ET.Element("Song")
    root = node(song, "Attributes", "Root", timeFormat=0, defaultTimeFormat=0)
    context = node(root, "Attributes", "timeContext", sampleRate=rate)
    tempo = node(context, "TempoMap", "tempoMap")
    node(tempo, "TempoMapSegment", start=0, end="1e200", tempo="0.5", curveType=0)
    tracks = node(root, "List", "Tracks")
    mixer = ET.Element("AudioMixer")
    channels = node(mixer, "Attributes", "channels", name="Channels", flags=1)
    outputs = node(channels, "ChannelGroup", name="AudioOutput", flags=1)
    bus = node(outputs, "AudioOutputChannel", name="Channel01", label="Main", gain=1)
    node(bus, "UID", "uniqueID", uid=main)
    node(bus, "SpeakerSetup", "speakerType", type="Stereo")
    inputs = node(channels, "ChannelGroup", name="AudioTrack", flags=1)

    def event_list(label, number, mute):
        channel = uid()
        track = node(
            tracks,
            "MediaTrack",
            mediaType="Audio",
            trackID=uid(),
            trackNumber=number,
            version=1,
            timeFormat=0,
            tempoFollow=0,
            name=label,
            mute=mute,
        )
        node(track, "SpeakerSetup", "trackFormat", type=speaker)
        node(track, "UID", "channelID", uid=channel)
        strip = node(
            inputs,
            "AudioTrackChannel",
            name=f"Channel{number:02}",
            label=label,
            gain=1,
            pan="0.5",
            mute=mute,
        )
        node(strip, "UID", "uniqueID", uid=channel)
        node(strip, "SpeakerSetup", "speakerType", type=speaker)
        node(strip, "Connection", "destination", objectID=main + "/Input", friendlyName="Main")
        return node(track, "List", "Events")

    def add_event(events, start, offset, length):
        return node(
            events,
            "AudioEvent",
            clipID=media_id,
            name=source.stem,
            timeFormat=0,
            start=format(start, ".15g"),
            offset=seconds(offset),
            length=seconds(length),
            speed=1,
        )

    pool = ET.Element("MediaPool")
    folder = node(node(pool, "Attributes", "rootFolder"), "MediaFolder", name="Audio")
    depths = []
    for number, item in enumerate(items, 1):
        source, audio, segments = item.source, item.audio, item.segments
        media_id = uid()
        rate = audio.samplerate
        speaker = {1: "Mono", 2: "Stereo"}.get(audio.channels)
        if speaker is None:
            raise ValueError("Song export supports mono and stereo narration")
        depth = {
            "PCM_16": 16,
            "PCM_24": 24,
            "PCM_32": 32,
            "FLOAT": 32,
            "DOUBLE": 64,
            "PCM_U8": 8,
            "PCM_S8": 8,
        }.get(audio.subtype)
        if depth is None:
            raise ValueError(f"Unsupported source subtype: {audio.subtype}")
        depths.append(depth)
        def seconds(frames):
            return format(frames / rate, ".15g")

        edited = event_list(item.label, number, 0)
        for i, segment in enumerate(segments):
            length = segment["end_sample"] - segment["start_sample"]
            fade = segment["crossfade_samples"]
            event = add_event(edited, segment["timeline_seconds"], segment["start_sample"], length)
            next_fade = segments[i + 1]["crossfade_samples"] if i + 1 < len(segments) else 0
            if fade or next_fade:
                node(
                    event,
                    "Attributes",
                    "volumeCurve",
                    **{"fadeIn.length": seconds(fade), "fadeOut.length": seconds(next_fade)},
                )
        if raw:
            add_event(event_list("Teljes forrás", 2, 1), 0, 0, len(audio))
        clip = node(folder, "AudioClip", mediaID=media_id, useCount=len(segments) + int(raw))
        node(clip, "Url", "path", type=1, url="file://" + str(source.resolve()))
        node(
            clip,
            "Attributes",
            "format",
            frameCount=audio.frames,
            sampleRate=rate,
            numChannels=audio.channels,
            bitDepth=depth,
        )
    markers = node(tracks, "MarkerTrack", version=1, trackID=uid(), timeFormat=0)
    node(markers, "MarkerEvent", markerType=2, timeFormat=0, start=0, name="Start")
    node(markers, "MarkerEvent", markerType=3, timeFormat=0, start=format(duration, ".15g"), name="End")
    for when, label in chapter_marks:
        node(markers, "MarkerEvent", markerType=0, timeFormat=0,
             start=format(when, ".15g"), name=label)
    meta = ET.Element("MetaInformation")
    for key, value in {
        "Document:MimeType": "application/x.presonus-song",
        "Document:FormatVersion": 8,
        "Document:Title": title,
        "Media:SampleRate": items[0].audio.samplerate,
        "Media:Tempo": 120,
        "Media:Length": format(duration, ".15g"),
        "Media:TrackCount": len(items) + int(raw),
        "Media:BitDepth": max(depths),
    }.items():
        node(meta, "Attribute", id=key, value=value)
    with ZipFile(path, "x", ZIP_DEFLATED) as archive:
        for name, element in [
            ("metainfo.xml", meta),
            ("Workspace/perspective.xml", arrangement_toolbar()),
            ("Song/song.xml", song),
            ("Song/mediapool.xml", pool),
            ("Devices/audiomixer.xml", mixer),
        ]:
            archive.writestr(name, ET.tostring(element, encoding="utf-8", xml_declaration=True))
