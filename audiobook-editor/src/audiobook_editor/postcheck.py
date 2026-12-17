"""Independent, bounded-memory Whisper pass over the final Studio One event timeline."""

from itertools import pairwise
from math import ceil

import numpy as np
import soundfile as sf
import soxr

from .asr import MODELS, _words_from_result
from .audio_io import ASR_SAMPLE_RATE
from .manuscript import alignment


def _recognize(samples):
    import mlx_whisper

    result = mlx_whisper.transcribe(
        samples,
        language="hu",
        path_or_hf_repo=MODELS["large-v3"],
        word_timestamps=True,
        temperature=0.0,
        condition_on_previous_text=False,
        verbose=None,
    )
    words = []
    _words_from_result(result, 0.0, words, drop_unlikely=True)
    return [w.to_dict() for w in words]


def _bounds(track):
    last = track.segments[-1]
    return (
        track.segments[0]["timeline_seconds"],
        last["timeline_seconds"] + (last["end_sample"] - last["start_sample"]) / track.audio.samplerate,
    )


def _render(audio, segments, start, end):
    """Render one timeline window at native rate. None selects unedited source time."""
    rate = audio.samplerate
    base = round(start * rate)
    stop = round(end * rate)
    out = np.zeros(stop - base, dtype=np.float32)
    if segments is None:
        audio.seek(base)
        out[:] = audio.read(len(out), dtype="float32", always_2d=True).mean(axis=1)
    else:
        for i, seg in enumerate(segments):
            pos = round(seg["timeline_seconds"] * rate)
            length = seg["end_sample"] - seg["start_sample"]
            a, b = max(0, base - pos), min(length, stop - pos)
            if a >= b:
                continue
            audio.seek(seg["start_sample"] + a)
            part = audio.read(b - a, dtype="float32", always_2d=True).mean(axis=1)
            fade = seg["crossfade_samples"]
            tail = segments[i + 1]["crossfade_samples"] if i + 1 < len(segments) else 0
            if fade and a < fade:
                part *= np.minimum(1, np.arange(a, b) / fade)
            if tail and b > length - tail:
                part *= np.minimum(1, (length - np.arange(a, b)) / tail)
            out[pos + a - base : pos + b - base] += part
    if rate != ASR_SAMPLE_RATE:
        out = soxr.resample(out, rate, ASR_SAMPLE_RATE)
    return out


def _listen(track, start, end, progress, *, source=False):
    """Cover every sample, with two seconds of context on either side of chunk seams."""
    words = []
    with sf.SoundFile(track.source) as audio:
        for index in range(ceil((end - start) / 24)):
            left = start + index * 24
            right = min(end, left + 24)
            a, b = max(start, left - 2), min(end, right + 2)
            if round(a * audio.samplerate) >= round(b * audio.samplerate):
                continue
            samples = _render(audio, None if source else track.segments, a, b)
            for w in _recognize(samples):
                centre = a + (w["start"] + w["end"]) / 2
                if left <= centre < right:
                    words.append(dict(w, start=a + w["start"], end=a + w["end"]))
            progress((right - start) / (end - start))
    return words


def _transcript(tracks, cache, report):
    words = []
    for n, track in enumerate(tracks, 1):
        a, b = _bounds(track)
        key = (
            n,
            tuple(
                (
                    s["start_sample"],
                    s["end_sample"],
                    s["crossfade_samples"],
                    round((s["timeline_seconds"] - a) * track.audio.samplerate),
                )
                for s in track.segments
            ),
        )
        if key not in cache:

            def progress(f, n=n):
                report(f"PDF · edited audio · {n}/{len(tracks)} · {f:.0%}")

            progress(0)
            cache[key] = (a, _listen(track, a, b, progress))
        origin, local = cache[key]
        words.extend(
            dict(w, track=n, start=w["start"] + a - origin, end=w["end"] + a - origin) for w in local
        )
    return words


def _gaps(words, book, pages):
    # Printed page counters and soft word splits must not generate a marker on every page.
    indices = [
        i for i, w in enumerate(book) if not (w == str(pages[i]) and (not i or pages[i - 1] != pages[i]))
    ]
    text = [book[i] for i in indices]
    matched = alignment(words, text)
    if not matched and words and text:
        # A tiny excerpt may have no unique three-word anchor.
        from rapidfuzz.distance import Levenshtein

        if max(len(words), len(text)) <= 350:
            for tag, a, b, c, _ in Levenshtein.opcodes([w["norm"] for w in words], text):
                if tag == "equal":
                    matched.update((i, c + i - a) for i in range(a, b))
    gaps = []
    for (i, p), (j, q) in pairwise([(-1, -1), *matched.items(), (len(words), len(text))]):
        missing, heard = text[p + 1 : q], words[i + 1 : j]
        if not missing or "".join(missing) == "".join(w["norm"] for w in heard):
            continue
        # A single substitution is covered by the separate pickup check.
        if matched and len(missing) <= len(heard) and len(missing) < 4:
            continue
        gaps.append(
            {
                "first": indices[p + 1],
                "page": pages[indices[p + 1]],
                "count": len(missing),
                "expected": missing,
                "positions": indices[p + 1 : q],
                "left": i,
                "right": j,
            }
        )
    return gaps, {indices[k] for k in matched.values()}, len(text)


def _source_time(track, t):
    rate = track.audio.samplerate
    seg = next((s for s in reversed(track.segments) if s["timeline_seconds"] <= t), track.segments[0])
    return min(
        seg["end_sample"] / rate, seg["start_sample"] / rate + max(0, t - seg["timeline_seconds"])
    )


def _hits(words, target):
    norms = [w["norm"] for w in words]
    return [
        i
        for i in range(len(words) - len(target) + 1)
        if norms[i] == target[0] and norms[i : i + len(target)] == target
    ]


def _repair(raw, row, target, n):
    """Only restore a whole deletion containing exactly the lost, anchored phrase."""
    hits = _hits(raw, target)
    if len(hits) != 1:
        return None
    i = hits[0]
    phrase = raw[i + 1 : i + len(target) - 1]
    if not phrase or any(w.get("probability", 0) < 0.8 for w in phrase):
        return None
    rate = row["sample_rate"]
    for cut in row["cuts"]:
        a, b = cut["start_sample"], cut["end_sample"]
        removed = [w for w in raw if a <= (w["start"] + w["end"]) * rate / 2 < b]
        if (
            removed == phrase
            and a / rate >= raw[i]["end"] - 0.03
            and b / rate <= raw[i + len(target) - 1]["start"] + 0.03
        ):
            return n, a, b
    return None


def _inspect(gap, words, tracks, rows):
    i, j = gap["left"], gap["right"]
    left = words[i] if i >= 0 else None
    right = words[j] if j < len(words) else None
    first = left["track"] if left else 1
    last = right["track"] if right else len(tracks)
    anchored = left is not None and right is not None and first == last
    target = ([left["norm"]] + gap["expected"] + [right["norm"]]) if anchored else gap["expected"]
    when = left["end"] if left else _bounds(tracks[0])[0]
    result = {
        "page": gap["page"],
        "first": gap["first"],
        "count": gap["count"],
        "excerpt": " ".join(gap["expected"][:10]),
        "project_seconds": when,
        "sources": [],
    }
    for n in range(first, last + 1):
        track = tracks[n - 1]
        a, b = _bounds(track)
        lo = max(a, left["end"] - 5) if n == first and left else a
        hi = min(b, right["start"] + 5) if n == last and right else b
        start = max(0, _source_time(track, lo) - 2) if lo > a else 0
        end = min(track.audio.duration, _source_time(track, hi) + 2) if hi < b else track.audio.duration
        raw = _listen(track, start, end, lambda _: None, source=True)
        result["sources"].append(
            {"track": n, "start": start, "end": end, "found": bool(_hits(raw, target))}
        )
        if anchored:
            # Change window boundaries to distinguish a Whisper dropout from a real deletion.
            local = _listen(track, lo, hi, lambda _: None)
            hits = _hits(local, target)
            if len(hits) == 1 and abs(local[hits[0]]["end"] - left["end"]) < 1.5:
                return result, "confirmed", None
            if not hits and j == i + 1:
                key = _repair(raw, rows[n - 1], target, n)
                if key:
                    return result, "candidate", key
    return result, "review", None


def verify(tracks, edl, book, pages, build, report):
    cache = {}

    def scan(current, plan, allow):
        words = _transcript(current, cache, report)
        gaps, matched, total = _gaps(words, book, pages)
        audit = {
            "pdf_tokens": total,
            "matched_tokens": len(matched),
            "transcript_words": len(words),
            "checks": [],
            "restored": [],
        }
        pending = {}
        for k, g in enumerate(gaps, 1):
            report(f"PDF · source check {k}/{len(gaps)} · p. {g['page']}")
            detail, status, key = _inspect(g, words, current, plan["tracks"])
            if key and allow:
                pending[key] = (detail, g["positions"])
            elif key:
                status = "review"
            audit["checks"].append(dict(detail, status=status))
        return audit, pending, matched

    audit, pending, before = scan(tracks, edl, True)
    if pending:
        report("PDF · rechecking restored audio")
        revised, plan = build(set(pending))
        checked, _, after = scan(revised, plan, False)
        # Accept a batch only if all candidate phrases returned and no new gap appeared.
        prior = {c["first"] for c in audit["checks"] if c["status"] == "review"}
        unresolved = {c["first"] for c in checked["checks"] if c["status"] == "review"}
        restored = {p for _, positions in pending.values() for p in positions}
        if unresolved <= prior and restored <= after and len(after) >= len(before) + len(restored):
            tracks, edl, audit = revised, plan, checked
            audit["restored"] = [
                dict(c, track=n, start_sample=a, end_sample=b) for (n, a, b), (c, _) in pending.items()
            ]
        else:
            for c in audit["checks"]:
                if c["status"] == "candidate":
                    c["status"] = "review"
    issues = [c for c in audit["checks"] if c["status"] == "review"]
    for c in issues:
        label = " ".join(c["excerpt"].split()[:4])
        edl["markers"].append((c["project_seconds"], f"Hiány? · {c['page']}. oldal · {label}"))
    edl["markers"].sort()
    if issues:
        edl["warnings"].append(f"PDF · {len(issues)} possible omissions marked ‘Hiány?’ in Studio One")
    edl["postcheck"] = audit
    return tracks, edl
