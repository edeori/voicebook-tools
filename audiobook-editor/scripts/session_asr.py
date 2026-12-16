"""Generate reproducible excerpt analyses without materializing another audio file."""

import argparse
import json
import os
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

from audiobook_editor import asr, audio_io, reporting
from audiobook_editor.retake_detection import collapse_asr_loops, detect_retakes


def read_window(source, output, start, duration, *, min_pause=.5):
    import mlx_whisper

    identity = {
        "source": str(source.resolve()),
        "size": source.stat().st_size,
        "mtime_ns": source.stat().st_mtime_ns,
        "start": start,
        "duration": duration,
        "model": asr.MODELS["large-v3"],
    }
    if min_pause!=.5:
        identity["min_pause"]=min_pause
    if output.exists():
        if json.loads(output.read_text())["window"] != identity:
            raise ValueError(f"Stale transcript cache: {output}")
        return
    with sf.SoundFile(source) as handle:
        frame = round(start * handle.samplerate)
        handle.seek(frame)
        signal = handle.read(round(duration * handle.samplerate), dtype="float32", always_2d=True)
        signal = soxr.resample(signal.mean(axis=1), handle.samplerate, asr.ASR_SAMPLE_RATE)
    words = []
    before = time.monotonic()
    for left, right in asr.speech_chunks(np.ascontiguousarray(signal), min_pause=min_pause):
        result = mlx_whisper.transcribe(
            signal[left:right],
            language="hu",
            word_timestamps=True,
            condition_on_previous_text=False,
            path_or_hf_repo=identity["model"],
            verbose=None,
        )
        asr._words_from_result(
            result, start + left / asr.ASR_SAMPLE_RATE, words, drop_unlikely=True
        )
    words = collapse_asr_loops(words)
    transcript = {
        "words": [w.to_dict() for w in words],
        "language": "hu",
        "model": identity["model"],
        "audio_seconds": len(signal) / asr.ASR_SAMPLE_RATE,
        "asr_seconds": time.monotonic() - before,
    }
    doc = reporting.build_analysis(
        source, audio_io.probe(source), transcript, detect_retakes(words)
    )
    doc.update(window=identity, analyzed_seconds=start + transcript["audio_seconds"])
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(".tmp")
    reporting.write_json(doc, tmp)
    tmp.replace(output)
    print(f"{output.name} {len(words)} words, {transcript['asr_seconds']:.1f} s", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    for entry in json.loads(args.manifest.read_text()):
        read_window(
            Path(entry["source"]), Path(entry["analysis"]), entry["start"], entry["duration"]
        )
