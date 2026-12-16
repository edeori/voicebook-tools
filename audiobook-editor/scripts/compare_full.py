"""Measure full candidate edits against the independent Studio One timelines and PDFs."""

import itertools
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from session_pauses import save

from audiobook_editor.export import export
from audiobook_editor.manuscript import (
    alignment,
    book_tokens,
    discrepancies,
    aligned_restarts,
    supported_restarts,
)
from audiobook_editor.pause_training import add_pauses
from audiobook_editor.reporting import write_html
from audiobook_editor.training import intersections, merge_intervals, review


def read(path):
    return json.loads(path.read_text())


def words(folder):
    duration = read(folder / "source.json")["duration"]
    return [w for t in range(0, int(np.ceil(duration)), 300) for w in read(folder / f"{t:05}.json")]


def compare(item, root, *, segmented=False):
    name = item["book"]
    folder = root / "teljes-ellenorzes" / name
    timing = read(folder / "idozes.json")
    (pdf,) = [
        f for f in Path(item["song"]).parent.parent.glob("*.pdf") if not f.name.startswith(".")
    ]
    book = book_tokens(pdf)
    mix = []
    for c in timing["chapters"]:
        for w in words(folder / f"mix{c['number']:02}"):
            t = c["start"]
            if t + w["start"] < timing["length"]:
                mix.append({**w, "start": t + w["start"], "end": t + w["end"]})
    raw = words(folder / "raw")
    target = folder
    if segmented:
        raw = [
            w
            for t in range(0, int(np.ceil(sf.info(item["source"]).duration)), 300)
            for w in read(folder / "szegmentalt" / f"{t:05}.json")["transcript_words"]
        ]
        target = folder / "masodik-meres"
        target.mkdir(exist_ok=True)
    maps = {}
    for title, transcript in [("mix", mix), ("raw", raw)]:
        mapping = alignment(transcript, book)
        maps[title] = mapping
        save(
            target / (title + "-pdf.json"),
            {
                "pdf": str(pdf),
                "words": len(transcript),
                "matched": len(mapping),
                "mapping": mapping,
                "check": discrepancies(transcript, book, mapping),
            },
        )
    source = Path(item["source"])
    info = sf.info(source)
    analysis = {
        "source_audio": str(source),
        "sample_rate": info.samplerate,
        "channels": info.channels,
        "duration_seconds": info.duration,
        "transcript_words": raw,
        "asr": {"model": "Whisper large-v3"},
    }
    proposed = []
    if segmented:
        proposed = aligned_restarts(raw, book, maps["raw"], source)
    elif name == "Hideg":
        proposed = supported_restarts(raw, book, maps["raw"])
    result = add_pauses(
        review(analysis, {}, selected=proposed),
        read(root / "kor-2" / (name + "-szunet-model.json")),
    )
    for g in result["retake_groups"]:
        if g["kind"] != "pause_trim":
            g["reasons"] = [
                "A PDF-ben egyszer szereplő, ismételt szövegrész. Ellenőrizd a határokat."
            ]
    folder = target
    dest = folder / "Automata.json"
    if dest.exists() and read(dest) != result:
        raise FileExistsError("Use a fresh output directory for changed proposals")
    save(dest, result)
    write_html(result, folder / "Automata.html")
    song = folder / "Automata.song"
    if not song.exists():
        export(dest, [], song, draft=True)
    edl = read(folder / "Automata.edl.json")
    cuts = [
        (c["start_sample"] / info.samplerate, c["end_sample"] / info.samplerate)
        for c in edl["cuts"]
    ]
    kept = merge_intervals(
        (e["offset"], e["offset"] + e["length"])
        for e in timing["events"]
        if e["file"] == str(source)
    )
    gaps = [(b, c) for (_, b), (c, _) in itertools.pairwise(kept) if c - b > 0.01]

    def length(spans):
        return sum(b - a for a, b in spans)

    verified_words = [(w["start"], w["end"]) for n, w in enumerate(raw) if n in maps["raw"]]
    risk = intersections(intersections(kept, cuts), verified_words)
    missed = []
    with sf.SoundFile(source) as handle:
        for a, b in gaps:
            overlap = length(intersections(cuts, [(a, b)])) / (b - a)
            handle.seek(round(a * info.samplerate))
            data = handle.read(round((b - a) * info.samplerate), always_2d=True)
            rms = float(10 * np.log10(1e-12 + np.mean(data**2)))
            count = sum(a < (w["start"] + w["end"]) / 2 < b for w in raw)
            missed.append(
                {
                    "start": a,
                    "end": b,
                    "covered": overlap,
                    "rms_db": rms,
                    "asr_words": count,
                    "noise_check": bool(
                        overlap < 0.5 and count == 0 and rms > -45 and b - a > 0.15
                    ),
                }
            )
    save(folder / "ellenorzendo.json", {"gaps": missed, "kept_pdf_word_intersections": risk})
    summary = {
        "seconds": info.duration,
        "reference_seconds": timing["length"],
        "origin": timing["origin"],
        "events": len(timing["events"]),
        "anchors": sum(e["anchors"] == 2 for e in timing["events"]),
        "raw_words": len(raw),
        "raw_matched": len(maps["raw"]),
        "mix_words": len(mix),
        "mix_matched": len(maps["mix"]),
        "proposed_restarts": len(proposed),
        "proposed_pauses": len(cuts) - len(proposed),
        "gaps": len(gaps),
        "nearly_complete": sum(r["covered"] >= 0.95 for r in missed),
        "kept_pdf_seconds": length(risk),
        "noise_checks": sum(r["noise_check"] for r in missed),
    }
    save(folder / "meres.json", summary)
    print(name, summary, flush=True)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    for item in read(root / "kor-2/felosztas.json")["test"]:
        if "--segmented" in sys.argv and item["book"] != "Hideg":
            continue
        compare(item, root, segmented="--segmented" in sys.argv)
