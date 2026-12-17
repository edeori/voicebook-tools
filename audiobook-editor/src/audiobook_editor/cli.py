"""audiobook-editor CLI.

  audiobook-editor analyze input.wav --language hu --out analysis.json [--html report.html]
  audiobook-editor transcribe input.wav --out transcript.json
  audiobook-editor reference-text book.pdf --out book.txt
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import audio_io, reporting
from .models import Word
from .retake_detection import DetectorConfig, collapse_asr_loops, detect_retakes


def _transcript(args) -> dict:
    cache = Path(args.transcript) if args.transcript else None
    if cache and cache.exists():
        print(f"Using cached transcript {cache}", file=sys.stderr)
        return json.loads(cache.read_text(encoding="utf-8"))
    from .asr import transcribe

    print(f"Transcribing {args.input} with {args.model} ...", file=sys.stderr)
    t = transcribe(Path(args.input), language=args.language, model=args.model, verbatim_prompt=not args.no_prompt,
                   segmented=args.segmented)
    print(f"ASR done: {t['audio_seconds']}s audio in {t['asr_seconds']}s (RTF {t['rtf']})", file=sys.stderr)
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        reporting.write_json(t, cache)
    return t


def cmd_transcribe(args) -> None:
    args.transcript = args.out
    if Path(args.out).exists():
        Path(args.out).unlink()
    _transcript(args)


def cmd_analyze(args) -> None:
    src = Path(args.input)
    info = audio_io.probe(src)
    transcript = _transcript(args)
    words = collapse_asr_loops([Word.from_dict(w) for w in transcript["words"]])
    transcript = {**transcript, "words": [w.to_dict() for w in words]}  # report indices match detector
    groups = detect_retakes(words, DetectorConfig())
    analysis = reporting.build_analysis(src.resolve(), info, transcript, groups)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    reporting.write_json(analysis, out)
    html_out = Path(args.html) if args.html else out.with_suffix(".html")
    reporting.write_html(analysis, html_out)
    s = analysis["summary"]
    print(f"{s['groups']} retake groups ({s['suggested']} suggested, {s['review_required']} review) -> {out}, {html_out}")


def cmd_auto_cut(args):
    from .arrangement import auto_cut
    try:
        chapters = None
        if args.chapter:
            chapters = []
            for value in args.chapter:
                index, seconds = value.split(":")
                chapters.append((int(index), float(seconds)))
        if args.desktop:
            from .app_job import run_job
            result = run_job(args)
        else:
            result = auto_cut(args.inputs, args.out, chapters=chapters, pause_model=args.pause_model,
                          manuscript=args.book, cache=args.transcript_dir, verify_pdf=True)
    except (OSError, ValueError, RuntimeError, KeyError, OverflowError) as error:
        raise SystemExit(f"Auto cut failed: {error}") from error
    for warning in result["warnings"]:
        print(f"CHECK: {warning}", file=sys.stderr)
    print(f"{len(result['tracks'])} tracks, {result['duration_seconds']:.3f}s -> {args.out}")


def cmd_export(args) -> None:
    from .export import export

    try:
        result = export(Path(args.analysis), args.approve, Path(args.out), draft=args.draft)
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        raise SystemExit(f"Export failed: {error}") from error
    print(f"{len(result['cuts'])} cuts, {result['output_frames']} frames -> {args.out}")


def cmd_model_review(args) -> None:
    from .training import review

    analysis = json.loads(Path(args.analysis).read_text())
    if not (args.model or args.book or args.pauses_only):
        raise SystemExit("Supply --model, --book or --pauses-only")
    if args.pauses_only and not args.pause_model:
        raise SystemExit("--pauses-only requires --pause-model")
    model = json.loads(Path(args.model).read_text()) if args.model else {}
    selected = None
    if args.book:
        from .manuscript import book_tokens, alignment, aligned_restarts
        words = analysis["transcript_words"]
        book = book_tokens(Path(args.book))
        mapping = alignment(words, book)
        if len(mapping) < max(3, len(words)*0.45):
            raise SystemExit("Insufficient manuscript alignment. Check the book and transcript.")
        selected = aligned_restarts(words, book, mapping, analysis["source_audio"])
    if args.pauses_only:
        selected = []
    result = review(analysis, model, selected=selected)
    if args.pause_model:
        from .pause_training import add_pauses
        result = add_pauses(result, json.loads(Path(args.pause_model).read_text()))
    out = Path(args.out)
    html = out.with_suffix(".html")
    if out.suffix != ".json" or out.exists() or html.exists():
        raise SystemExit("Choose an unused .json output and matching .html path")
    out.parent.mkdir(parents=True, exist_ok=True)
    reporting.write_json(result, out)
    reporting.write_html(result, html)
    print(f"{len(result['retake_groups'])} proposals -> {out}, {html}")


def cmd_reference(args) -> None:
    from .reference import extract_text

    text = extract_text(Path(args.input))
    Path(args.out).write_text(text, encoding="utf-8")
    print(f"{len(text.split())} words -> {args.out}")


def cmd_ground_truth(args) -> None:
    from .ground_truth import derive

    gt = derive(Path(args.raw), [Path(p) for p in args.corrected])
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    reporting.write_json(gt, Path(args.out))
    print(json.dumps(gt["summary"], indent=2), f"\ncovered raw range {gt['covered_raw_range']} -> {args.out}")


def cmd_evaluate(args) -> None:
    from .evaluation import evaluate

    analysis = json.loads(Path(args.analysis).read_text(encoding="utf-8"))
    gt = json.loads(Path(args.ground_truth).read_text(encoding="utf-8"))
    res = evaluate(analysis, gt)
    if args.out:
        reporting.write_json(res, Path(args.out))
    brief = {k: v for k, v in res.items() if k not in ("missed", "false_positives")}
    print(json.dumps(brief, indent=2))
    print(f"{len(res['missed'])} missed, {len(res['false_positives'])} false positives (details in --out)")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="audiobook-editor")
    sub = p.add_subparsers(dest="cmd", required=True)

    def asr_opts(sp):
        sp.add_argument("input")
        sp.add_argument("--language", default="hu")
        sp.add_argument("--model", default="large-v3", help="large-v3 | large-v3-turbo | medium | small | HF repo")
        sp.add_argument("--no-prompt", action="store_true", help="disable the verbatim/disfluency prompt")
        sp.add_argument("--segmented", action="store_true",
                        help="transcribe each pause-separated chunk independently (keeps repeated takes apart)")

    a = sub.add_parser("analyze", help="detect retakes; writes JSON + HTML review report")
    asr_opts(a)
    a.add_argument("--out", required=True)
    a.add_argument("--html")
    a.add_argument("--transcript", help="transcript cache JSON (read if exists, written otherwise)")
    a.set_defaults(func=cmd_analyze)

    m = sub.add_parser("model-review", help="score cached analysis with a local pilot model")
    m.add_argument("analysis")
    m.add_argument("--model", help="local repeat classifier when no manuscript is supplied")
    m.add_argument("--book", help="use conservative, manuscript-supported repeated phrases")
    m.add_argument("--pauses-only", action="store_true", help="suppress all speech edits")
    m.add_argument("--pause-model", help="optional trained pause and boundary model")
    m.add_argument("--out", required=True)
    m.set_defaults(func=cmd_model_review)

    batch = sub.add_parser("auto-cut", help="one editable Studio One project in input order")
    batch.add_argument("inputs", nargs="+", type=Path, help="audio files or prepared analysis JSONs")
    batch.add_argument("--desktop", action="store_true")
    batch.add_argument("--book-layout", action="store_true",
                       help="desktop book folders with normalized media names")
    batch.add_argument("--chapter", action="append", metavar="FILE:SECONDS",
                       help="repeat for every chapter including 1:0 (default one per file)")
    batch.add_argument("--pause-model", type=Path)
    batch.add_argument("--book", type=Path)
    batch.add_argument("--transcript-dir", type=Path)
    batch.add_argument("--out", required=True, type=Path)
    batch.set_defaults(func=cmd_auto_cut)

    x = sub.add_parser("export", help="export selected cuts to an editable Studio One .song or .wav, with JSON EDL")
    x.add_argument("analysis")
    selection = x.add_mutually_exclusive_group()
    selection.add_argument("--draft", action="store_true", help="place all proposals in an editable .song for DAW review")
    selection.add_argument("--approve", nargs="+", default=[], metavar="GROUP_ID")
    x.add_argument("--out", required=True)
    x.set_defaults(func=cmd_export)

    t = sub.add_parser("transcribe", help="ASR only")
    asr_opts(t)
    t.add_argument("--out", required=True)
    t.set_defaults(func=cmd_transcribe)

    r = sub.add_parser("reference-text", help="extract plain text from a book PDF/TXT")
    r.add_argument("input")
    r.add_argument("--out", required=True)
    r.set_defaults(func=cmd_reference)

    g = sub.add_parser("ground-truth", help="derive real edits by aligning corrected audio to the raw")
    g.add_argument("raw")
    g.add_argument("corrected", nargs="+", help="corrected file(s), in any order")
    g.add_argument("--out", required=True)
    g.set_defaults(func=cmd_ground_truth)

    e = sub.add_parser("evaluate", help="score analysis.json against ground_truth.json")
    e.add_argument("analysis")
    e.add_argument("ground_truth")
    e.add_argument("--out")
    e.set_defaults(func=cmd_evaluate)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
