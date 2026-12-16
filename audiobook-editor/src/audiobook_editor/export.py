"""Render explicitly selected retakes in the original sample domain."""
import errno
import hashlib
import json
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf

from .audio_io import seconds_to_sample


def _quiet_boundary(audio, frame):
    """Prefer a nearby quiet 4 ms window up to 30 ms before the word onset."""
    width = max(1, round(0.004 * audio.samplerate))
    start = max(0, frame - round(0.030 * audio.samplerate))
    audio.seek(start)
    data = audio.read(frame - start, always_2d=True)
    if len(data) < width:
        return frame
    power = np.max(data ** 2, axis=1)
    energy = np.convolve(power, np.ones(width) / width, mode="valid")
    quiet = np.flatnonzero(energy <= 0.01 ** 2)
    if len(quiet):
        return start + int(quiet[-1]) + width // 2
    return frame


def _cuts(audio, groups, approved):
    ids = [g["id"] for g in groups]
    if len(set(ids)) != len(ids) or len(set(approved)) != len(approved):
        raise ValueError("Duplicate group ID")
    unknown = set(approved) - set(ids)
    if unknown:
        raise ValueError(f"Unknown group IDs: {sorted(unknown)}")
    cuts = []
    for group in groups:
        if group["id"] not in approved:
            continue
        if not group["suggested_cut"]:
            raise ValueError(f"No cut proposed for {group['id']}")
        for begin, end in group["suggested_cut"]:
            if not all(math.isfinite(x) for x in (begin, end)):
                raise ValueError("Invalid cut timestamp")
            a, b = [seconds_to_sample(x, audio.samplerate) for x in (begin, end)]
            if not 0 <= a < b <= len(audio):
                raise ValueError("Cut outside source or empty")
            left = _quiet_boundary(audio, a)
            right = _quiet_boundary(audio, b) if b < len(audio) else b
            if left >= right:
                raise ValueError("Refined cut has no duration")
            cuts.append(dict(group_id=group["id"], proposed_seconds=[begin, end],
                             start_sample=left, end_sample=right))
    cuts.sort(key=lambda c: c["start_sample"])
    return cuts


def _keep_segments(cuts, frames, rate):
    spans = []
    cursor = 0
    for cut in cuts:
        start, end = cut["start_sample"], cut["end_sample"]
        if start < cursor:
            raise ValueError("Selected cuts overlap")
        if cursor < start:
            spans.append((cursor, start))
        cursor = end
    if cursor < frames:
        spans.append((cursor, frames))
    if not spans:
        raise ValueError("No audio to keep")
    segments = []
    previous_length = 0
    for start, end in spans:
        length = end - start
        fade = min(round(rate * 0.005), length // 2, previous_length // 2)
        segments.append(dict(start_sample=start, end_sample=end, crossfade_samples=fade))
        previous_length = length
    return segments


def _render(audio, target, segments):
    for i, segment in enumerate(segments):
        start, end = segment["start_sample"], segment["end_sample"]
        fade = segment["crossfade_samples"]
        audio.seek(start)
        if fade:
            audio.seek(segments[i - 1]["end_sample"] - fade)
            tail = audio.read(fade, always_2d=True)
            audio.seek(start)
            head = audio.read(fade, always_2d=True)
            weight = np.arange(1, fade + 1)[:, None] / (fade + 1)
            target.write(tail * (1 - weight) + head * weight)
        next_fade = segments[i + 1]["crossfade_samples"] if i + 1 < len(segments) else 0
        remaining = end - start - fade - next_fade
        while remaining:
            block = audio.read(min(remaining, 65536), always_2d=True)
            if not len(block):
                raise ValueError("Unexpected end of source")
            target.write(block)
            remaining -= len(block)


def _publish(staged, destination):
    try:
        os.link(staged, destination)
    except OSError as error:
        if error.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM):
            raise
        # Removable exFAT volumes lack hard links. Reserve the unused name exclusively,
        # then atomically replace our empty reservation on the same filesystem.
        with destination.open("xb"):
            pass
        try:
            staged.replace(destination)
        except OSError:
            destination.unlink()
            raise


def export(analysis_path: Path, approved: list[str], output: Path, *, draft=False):
    song = output.suffix.lower() == ".song"
    if draft and (not song or approved):
        raise ValueError("A proposal draft needs a .song output and no approved IDs")
    if not song and output.suffix.lower() != ".wav":
        raise ValueError("Output must be a .song or .wav file")
    manifest = output.with_suffix(".edl.json")
    for path in (output, manifest):
        if path.exists():
            raise FileExistsError(f"Output already exists: {path}")
    raw = analysis_path.read_bytes()
    analysis = json.loads(raw)
    if draft:
        approved = [g["id"] for g in analysis["retake_groups"]]
    source = Path(analysis["source_audio"]).resolve(strict=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    with sf.SoundFile(source) as audio, TemporaryDirectory(dir=output.parent) as tmp:
        if (audio.samplerate != analysis["sample_rate"] or audio.channels != analysis["channels"]
                or abs(len(audio) / audio.samplerate - analysis["duration_seconds"]) > 0.00051):
            raise ValueError("Source audio format or duration differs from analysis")
        cuts = _cuts(audio, analysis["retake_groups"], approved)
        segments = _keep_segments(cuts, len(audio), audio.samplerate)
        staged = Path(tmp) / output.name
        if song:
            from .studio_one import write_song
            frames = write_song(staged, output.stem, source, audio, segments, cuts, draft=draft)
        else:
            with sf.SoundFile(staged, "w", samplerate=audio.samplerate, channels=audio.channels,
                              subtype=audio.subtype, format="WAV") as target:
                _render(audio, target, segments)
                frames = target.tell()
        edl = dict(version=1, decision_state="proposed" if draft else "selected", source_audio=str(source), sample_rate=audio.samplerate,
                   channels=audio.channels, source_frames=len(audio), output_frames=frames,
                   analysis_sha256=hashlib.sha256(raw).hexdigest(), cuts=cuts, keep_segments=segments)
        staged_manifest = Path(tmp) / "edl.json"
        staged_manifest.write_text(json.dumps(edl, indent=2), encoding="utf-8")
        _publish(staged_manifest, manifest)
        try:
            _publish(staged, output)
        except OSError:
            manifest.unlink()
            raise
    return edl
