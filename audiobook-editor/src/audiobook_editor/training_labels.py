"""Read-only adapter for the two 120 BPM Studio One development sessions."""

import hashlib
import itertools
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import soundfile as sf

from .training import candidates, merge_intervals


def envelope(audio, start, duration):
    rate = audio.samplerate
    # 100 Hz log RMS, using actual source rate even at 44.1 kHz.
    count = int(duration * 100)
    audio.seek(round(start * rate))
    data = audio.read(round(count * rate / 100), always_2d=True)
    edges = np.rint(np.arange(count + 1) * rate / 100).astype(int)
    if not count or len(data) < edges[-1]:
        return np.array([])
    energy = np.mean(data**2, axis=1)
    return np.log(1e-10 + np.add.reduceat(energy, edges[:-1]) / np.diff(edges))


def anchored(raw, mix, raw_t, mix_t, duration):
    if mix_t < 0 or raw_t < 0:
        return False
    sample = envelope(raw, raw_t, duration)
    begin = max(0, mix_t - 0.18)
    available = min(duration + 0.36, len(mix) / mix.samplerate - begin)
    if available < duration or len(sample) < 25 or sample.std() < 0.45:
        return False
    target = envelope(mix, begin, available)
    if len(target) < len(sample):
        return False
    windows = np.lib.stride_tricks.sliding_window_view(target, len(sample))
    centered = windows - windows.mean(axis=1, keepdims=True)
    corr = (centered @ (sample - sample.mean())) / (
        np.linalg.norm(centered, axis=1) * np.linalg.norm(sample - sample.mean()) + 1e-10
    )
    return np.max(corr) >= 0.86


def marker_scale(song):
    track=song.find(".//MarkerTrack")
    if track is None:
        raise ValueError("Missing marker track")
    return {"0":1., "2":.5}[track.get("timeFormat")]


def verified_edits(item, analysis):
    path = Path(item["source"])
    root = Path(item["song"])
    with ZipFile(root) as archive:

        def read(name):
            return ET.fromstring(archive.read("Song/" + name + ".xml").replace(b"x:id=", b"x_id="))

        song, pool = read("song"), read("mediapool")
    with sf.SoundFile(path) as raw:
        clips = [
            c
            for c in pool.iter("AudioClip")
            if c.find("Url") is not None
            and c.find("Url").get("url", "").endswith("/RX/" + path.name)
        ]
        if len(clips) != 1:
            raise ValueError(f"Ambiguous source mapping: {path}")
        clip = clips[0]
        fmt = clip.find("Attributes[@x_id='format']")
        if (len(raw), raw.samplerate) != (int(fmt.get("frameCount")), int(fmt.get("sampleRate"))):
            raise ValueError(f"Studio One source format mismatch: {path}")
        if Path(analysis["source_audio"]).resolve() != path.resolve():
            # A cached pre-RX transcript is usable only with matching waveform timing.
            with sf.SoundFile(analysis["source_audio"]) as other:
                if raw.samplerate != other.samplerate or len(raw) != len(other):
                    raise ValueError("Cached transcript source duration mismatch")
                for t in (15, 120, len(raw) / raw.samplerate - 20):
                    if not anchored(raw, other, t, t, 3):
                        raise ValueError("Pre-RX audio alignment failed")
        # The marker track may use seconds even when audio tracks use beats.
        markers = sorted(
            float(m.get("start", 0)) * marker_scale(song)
            for m in song.iter("MarkerEvent")
            if m.get("markerType") != "3"
        )
        # Match ordered chapter renders if their numbering skips an index (e.g. 17 -> 19).
        ordered_mixes=sorted(root.parent.glob("Mixdown/Mixdown/Mixdown - [0-9][0-9] *.wav"))
        # These projects use 120 BPM throughout the chapters processed here.
        events = []
        for track in song.iter("MediaTrack"):
            for e in track.findall("List[@x_id='Events']/AudioEvent"):
                if e.get("clipID") != clip.get("mediaID") or e.get("mute", "0") == "1":
                    continue
                if (
                    e.get("timeFormat") not in ("0", "2")
                    or track.get("timeFormat") != "2"
                    or e.get("speed", "1") != "1"
                ):
                    raise ValueError("Unsupported Studio One timing")
                factor = 0.5 if e.get("timeFormat") == "2" else 1
                start = float(e.get("offset", 0)) * factor
                end = start + float(e.get("length")) * factor
                timeline = float(e.get("start", 0)) * 0.5
                events.append((start, end, timeline))
        events.sort()
        mixes = {}
        confirmed = []
        try:
            for start, end, timeline in events:
                if start > analysis.get("analyzed_seconds", analysis["duration_seconds"]) + 2:
                    continue
                index = max((i for i, t in enumerate(markers) if t <= timeline + 0.02), default=0)
                number = index + 1
                if number not in mixes:
                    paths = list(root.parent.glob(f"Mixdown/Mixdown/Mixdown - {number:02} *.wav"))
                    if len(ordered_mixes)==len(markers):
                        paths=[ordered_mixes[index]]
                    mixes[number] = sf.SoundFile(paths[0]) if len(paths) == 1 else None
                duration = min(1.5, (end - start) * 0.45)
                match = False
                if mixes[number] and duration >= 0.25:
                    positions = ((end - start - duration) * 0.2, (end - start - duration) * 0.8)
                    match = all(
                        anchored(
                            raw, mixes[number], start + d, timeline - markers[index] + d, duration
                        )
                        for d in positions
                    )
                confirmed.append((start, end, match))
        finally:
            for mix in mixes.values():
                if mix:
                    mix.close()
    kept = merge_intervals((a, b) for a, b, ok in confirmed if ok)
    # A nested event or a reused take can cover an apparent gap between neighbors.
    all_event_spans = merge_intervals((start, end) for start, end, _ in events)
    gaps = [
        (b, c)
        for (_, b, ok), (c, _, ok2) in itertools.pairwise(confirmed)
        if ok
        and ok2
        and c > b
        and not any(left < c and right > b for left, right in all_event_spans)
    ]

    return {
        "source": str(path),
        "events": len(confirmed),
        "verified_events": sum(ok for _, _, ok in confirmed),
        "verified_gaps": len(gaps),
        "kept": kept,
        "gaps": gaps,
        "song_sha256": hashlib.sha256(root.read_bytes()).hexdigest(),
    }


def examples(item):
    analysis = json.loads(Path(item["analysis"]).read_text())
    checks = verified_edits(item, analysis)
    gaps, kept = checks["gaps"], checks["kept"]

    def fraction(a, b, intervals):
        return min(1, sum(max(0, min(b, y) - max(a, x)) for x, y in intervals) / max(1e-9, b - a))

    suggested = {
        tuple(g["suggested_cut"][0])
        for g in analysis["retake_groups"]
        if g["status"] == "SUGGESTED"
    }
    rows = []
    for r in candidates(analysis["transcript_words"], extended=item.get("extended", False)):
        a, b = r["start"], r["end"]
        if fraction(b, r["next_end"], kept) < 0.8:
            continue
        containing = next(
            ((lo, hi) for lo, hi in gaps if max(0, min(b, hi) - max(a, lo)) >= 0.8 * (b - a)), None
        )
        if containing:
            label, decision = 1, f"gap:{containing[0]:.6f}"
        elif fraction(a, b, kept) >= 0.95:
            label, decision = 0, f"keep:{b:.6f}"
        else:
            continue
        rows.append(
            dict(
                **r,
                label=label,
                decision=decision,
                suggested=int((a, b) in suggested),
                source=item["source"],
                split=item["split"],
            )
        )
    return rows, checks
