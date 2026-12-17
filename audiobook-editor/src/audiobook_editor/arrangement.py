"""One editable Studio One project for a sequence of source recordings."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np
import soundfile as sf

from .export import _cuts, _keep_segments, _publish
from .pickups import candidates, locate_pickups, pickup_label, select_pickups
from .studio_one import write_arrangement
from .navigation import pdf_index, locate, page_marks


def _active_edge(audio, start, end, reverse):
    # Scan all channels in bounded blocks. Count only quiet edge samples as padding.
    hop = max(1, round(audio.samplerate * 0.01))
    while start < end:
        size = min(end - start, hop * 100)
        pos = end - size if reverse else start
        audio.seek(pos)
        block = audio.read(size, always_2d=True)
        power = np.max(block ** 2, axis=1)
        if reverse:
            power = power[::-1]
        bins = np.arange(0, size, hop)
        rms2 = np.add.reduceat(power, bins) / np.minimum(hop, size - bins)
        active = np.flatnonzero(rms2 >= 10 ** (-48 / 10))
        if len(active):
            offset = int(active[0]) * hop
            return end - offset if reverse else start + offset
        if reverse:
            end -= size
        else:
            start += size
    raise ValueError(f"No audible material in chapter section of {audio.name}")


def _analysis(path, model, book, cache):
    if path.suffix.lower() == ".json":
        return json.loads(path.read_text())
    from .audio_io import probe
    from .reporting import build_analysis
    from .pause_training import add_pauses

    if not model and not book:
        raise ValueError("Raw audio needs a pause model or a manuscript")
    info = probe(path)
    transcript = {"words": []}
    if book:
        from .manuscript import alignment, aligned_restarts
        from .training import review
        cached = cache[path] if isinstance(cache,dict) else cache / (path.stem + ".json") if cache else None
        if cached and cached.exists():
            transcript = json.loads(cached.read_text())
            if (not Path(transcript["source"]).samefile(path) or
                    abs(transcript["duration"] - info.duration) > 0.001):
                raise ValueError(f"Transcript mismatch: {path}")
        else:
            from .asr import transcribe
            transcript = transcribe(path, language="hu", model="large-v3", segmented=True)
    analysis = build_analysis(path, info, transcript, [])
    if book:
        words = transcript["words"]
        mapping = alignment(words, book)
        if len(mapping) < max(3, len(words) * 0.45):
            raise ValueError(f"Insufficient manuscript alignment: {path}")
        choices = aligned_restarts(words, book, mapping, str(path))
        if model and model.get("format")=="voicebook-1":
            from .portable import confirmed
            choices=confirmed(path,words,book,choices,model["selector"])
            analysis["coverage_guard"]=True
        analysis = review(analysis, {}, selected=choices)
        analysis["_alignment"] = mapping
    if model and model.get("format")=="voicebook-1":
        from .pause_adapt import candidates as pauses, apply
        with sf.SoundFile(path) as audio:
            return apply(analysis,pauses(path,transcript["words"]),model,audio)
    return add_pauses(analysis, model) if model else analysis


def _section(audio, cuts, start, end, begins, finishes, cursor):
    local = [dict(c, start_sample=c["start_sample"] - start,
                  end_sample=c["end_sample"] - start)
             for c in cuts if start <= c["start_sample"] and c["end_sample"] <= end]
    rate = audio.samplerate
    segments = _keep_segments(local, end - start, rate)
    for seg in segments:
        seg["start_sample"] += start
        seg["end_sample"] += start
    lead = tail = 0
    for trim, reverse in [(begins, False), (finishes, True)]:
        if not trim:
            continue
        seg = segments[-1 if reverse else 0]
        edge = _active_edge(audio, seg["start_sample"], seg["end_sample"], reverse)
        # Retain short handles for soft consonants, counted inside the chapter padding.
        if reverse:
            tail = min(round(rate * 0.03), seg["end_sample"] - edge)
            seg["end_sample"] = edge + tail
        else:
            lead = min(round(rate * 0.03), edge - seg["start_sample"])
            seg["start_sample"] = edge - lead
    cursor -= lead / rate
    prev = 0
    for seg in segments:
        length = seg["end_sample"] - seg["start_sample"]
        fade = min(seg["crossfade_samples"], prev // 2, length // 2)
        seg["crossfade_samples"] = fade
        cursor -= fade / rate
        seg["timeline_seconds"] = cursor
        cursor += length / rate
        prev = length
    return segments, cursor - tail / rate


def auto_cut(paths, output, *, chapters=None, pause_model=None, manuscript=None, cache=None, pickup_evidence=None, sidecar=None,
             verify_pdf=False, progress=None):
    """Chapter starts are (1-based file number, source seconds). Default one per file."""
    sidecar = sidecar or output.with_suffix(".edl.json")
    if not paths or output.suffix.lower() != ".song":
        raise ValueError("Choose inputs and a .song output")
    if output.exists() or sidecar.exists():
        raise FileExistsError(f"Choose an unused project name: {output}")
    if chapters is None:
        chapters = [(n, 0) for n in range(1, len(paths) + 1)]
    if not chapters or chapters[0] != (1, 0) or chapters != sorted(set(chapters)) or chapters[-1][0] > len(paths):
        raise ValueError("Chapter starts must be ordered, beginning at 1:0")
    model = json.loads(pause_model.read_text()) if pause_model else None
    book = None
    numbers, titles = [], {}
    display = []
    if manuscript:
        from .manuscript import book_tokens
        if manuscript.suffix.lower() == ".pdf":
            book, numbers, titles = pdf_index(manuscript, display=display)
        else:
            book = book_tokens(manuscript)
        if not book:
            raise ValueError("Empty manuscript")
    analyses = [_analysis(path.resolve(strict=True), model, book, cache) for path in paths]

    def build(restore):
        return _plan(paths, analyses, chapters, book, numbers, titles, display, pickup_evidence, restore)

    tracks, edl = build(set())
    if numbers and verify_pdf:
        from .postcheck import verify
        tracks, edl = verify(tracks, edl, book, numbers, build, progress or (lambda _: None))
    markers, cursor = edl["markers"], edl["duration_seconds"]
    if pause_model:
        from hashlib import sha256
        edl["model_sha256"] = sha256(pause_model.read_bytes()).hexdigest()
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        song = Path(tmp) / output.name
        manifest = Path(tmp) / sidecar.name
        write_arrangement(song, output.stem, tracks, markers, cursor)
        manifest.write_text(json.dumps(edl, indent=2, ensure_ascii=False))
        _publish(manifest, sidecar)
        try:
            _publish(song, output)
        except OSError:
            sidecar.unlink()
            raise
    return edl


def _plan(paths, analyses, chapters, book, numbers, titles, display, pickup_evidence, restore):
    pickups = []
    tracks, markers, rows = [], [], []
    chapter_times, marked, warnings = [], set(), []
    cursor = 0.0
    for number, path in enumerate(paths, 1):
        analysis = analyses[number - 1]
        source = Path(analysis["source_audio"]).resolve(strict=True)
        with sf.SoundFile(source) as audio:
            rate = audio.samplerate
            if (rate != analysis["sample_rate"] or audio.channels != analysis["channels"]
                    or abs(len(audio) / rate - analysis["duration_seconds"]) > 0.00051):
                raise ValueError(f"Source differs from analysis: {source}")
            starts = [round(t * rate) for n, t in chapters if n == number]
            if any(not 0 <= t < len(audio) for t in starts) or len(set(starts)) != len(starts):
                raise ValueError(f"Invalid chapter time: {source}")
            words = analysis.get("transcript_words", [])
            headings, pages = {}, {}
            slips = []
            if numbers:
                from .manuscript import alignment
                mapping = analysis.get("_alignment")
                if mapping is None:
                    mapping = alignment(words, book)
                slips = list(candidates(words, mapping, book, numbers, display, rate))
                headings, pages = locate(audio, words, mapping, numbers, titles, starts)
                # Optional manually verified title for a cover rendered as PDF outlines.
                opening=analysis.get("opening_heading")
                if opening and 0 in starts and 0 not in headings:
                    from .navigation import quiet_gap,tokens
                    index=opening["last_word"]
                    if (index<0 or index+1>=len(words) or words[index]["start"]>10 or
                            tokens(opening["title"])[-1]!=words[index]["norm"] or opening["page"] not in numbers):
                        raise ValueError(f"Unverified opening title in {source}")
                    split=quiet_gap(audio,words[index]["end"],.25,1.8)
                    if split is None or not words[index]["start"]<split/rate<words[index+1]["end"]:
                        raise ValueError(f"No quiet opening title split in {source}")
                    headings[0]=(opening["title"],opening["page"],split)
                starts = sorted(set(starts).union(headings))
            splits = {split for _, _, split in headings.values()}
            boundaries = sorted({0, *starts, *splits, len(audio)})
            for start, (_, _, split) in headings.items():
                if boundaries[boundaries.index(start)+1] != split:
                    raise ValueError(f"Conflicting title and chapter positions in {source}")
            groups = analysis["retake_groups"]
            cuts = _cuts(audio, groups, [g["id"] for g in groups])
            # A learned pause trim must never replace a declared chapter break.
            # Keep the entire spoken heading and its quiet interval intact.
            protected = []
            for a, b in zip(boundaries, boundaries[1:]):
                if a in headings:
                    protected.append((a, b))
                    continue
                if a in starts or a in splits:
                    onset = _active_edge(audio, a, b, False)
                    # A confirmed false start may be the first utterance after a title.
                    # Include its leading quiet handle, then time the pause to the retained take.
                    first = next((c for c in cuts if a <= c["start_sample"] <= onset
                                  and onset < c["end_sample"] < b and
                                  not c["group_id"].startswith("pause")), None)
                    if a in splits and first is not None:
                        first["start_sample"] = a
                    else:
                        protected.append((a, onset))
                if b in starts or (number + 1, 0) in chapters or number == len(paths):
                    protected.append((_active_edge(audio, a, b, True), b))
            skipped = [c for c in cuts if
                       any(c["start_sample"] < t < c["end_sample"] for t in starts) or
                       any(c["start_sample"] < end and start < c["end_sample"]
                           for start,end in protected)]
            cuts = [c for c in cuts if c not in skipped]
            # A single suspected misreading is a pickup, never a reason to delete the take.
            blocked = [c for c in cuts if any(c["start_sample"] < r["end_sample"] and
                       r["start_sample"] < c["end_sample"] for r in slips)]
            cuts = [c for c in cuts if c not in blocked]
            coverage=None
            if analysis.get("coverage_guard"):
                from .coverage import guard
                cuts,coverage=guard(words,book,numbers,cuts,rate)
            cuts = [c for c in cuts if (number, c["start_sample"], c["end_sample"]) not in restore]
            segments = []
            for a, b in zip(boundaries, boundaries[1:]):
                begins = a in starts
                finishes = b < len(audio) or number == len(paths) or (number + 1, 0) in chapters
                if begins:
                    chapter_times.append(cursor)
                    if a in headings:
                        title, page, _ = headings[a]
                        markers.append((cursor, f"{title} · {page}. oldal"))
                        marked.add(page)
                    else:
                        if numbers:
                            warnings.append(f"{source.name} ({a/rate:.2f}s): unverified chapter title and pause")
                        if number > 1 or a:
                            markers.append((cursor, f"{len(chapter_times)}. fejezet"))
                    cursor += 0.5
                if a and (_active_edge(audio, a, b, False) == a and
                          _active_edge(audio, 0, a, True) == a):
                    raise ValueError(f"Place the chapter boundary in silence: {source} at {a/rate}s")
                part, cursor = _section(audio, cuts, a, b, begins or a in splits, finishes, cursor)
                if analysis.get("spaces") and a not in headings:
                    from .timing import insert_spaces
                    part,cursor=insert_spaces(part,analysis["spaces"],rate,cursor)
                segments.extend(part)
                if finishes:
                    cursor += 3.0 if b in splits else 4.5
            markers.extend(page_marks(words, pages, segments, rate, marked))
            for r in locate_pickups(slips, segments, rate, source, number):
                r["id"] = f"Baki? {len(pickups)+1:03}"
                pickups.append(r)
            tracks.append(SimpleNamespace(source=source, audio=sf.info(source),
                                          segments=segments, label=source.stem))
            rows.append(dict(source_audio=str(source), sample_rate=rate, cuts=cuts,
                             skipped_at_chapters=skipped, skipped_for_pickups=blocked, keep_segments=segments))
            if coverage is not None:
                rows[-1]["coverage"]=coverage
            if "decision_log" in analysis:
                rows[-1]["decision_log"] = analysis["decision_log"]
    pickups, hidden = select_pickups(pickups, pickup_evidence)
    markers.extend((r["project_seconds"], pickup_label(r)) for r in pickups)
    markers.sort()
    edl = dict(version=4, pickups=pickups, suppressed_pickups=hidden, decision_state="proposed", tracks=rows, duration_seconds=cursor,
               chapter_starts_seconds=chapter_times, markers=markers, warnings=warnings)
    return tracks, edl
