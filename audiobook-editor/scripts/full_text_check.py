"""Transcribe full narration and matching mixes in resumable blocks."""

import json
import os
from pathlib import Path

import soundfile as sf
import soxr
from session_pauses import save

from audiobook_editor.asr import MODELS, _words_from_result


def transcribe(path, folder):
    import mlx_whisper

    with sf.SoundFile(path) as f:
        for index in range(0, len(f), 300 * f.samplerate):
            dest = folder / f"{index // f.samplerate:05}.json"
            if dest.exists():
                continue
            f.seek(index)
            samples = f.read(300 * f.samplerate, always_2d=True, dtype="float32").mean(axis=1)
            audio = soxr.resample(samples, f.samplerate, 16000)
            result = mlx_whisper.transcribe(
                audio,
                language="hu",
                word_timestamps=True,
                condition_on_previous_text=False,
                verbose=None,
                path_or_hf_repo=MODELS["large-v3"],
            )
            words = []
            _words_from_result(result, index / f.samplerate, words, drop_unlikely=True)
            save(dest, [w.to_dict() for w in words])
            print(folder.name, dest.name, len(words), flush=True)


if __name__ == "__main__":
    import sys

    os.environ["HF_HUB_OFFLINE"] = "1"
    root = Path(sys.argv[1])
    items = json.loads((root / "kor-2/felosztas.json").read_text())["test"]
    for key in ("mix", "raw"):
        for i in items:
            nums = [10] if i["book"] == "Hideg" else [12, 13, 14]
            paths = (
                [
                    next(Path(i["song"]).parent.glob(f"Mixdown/Mixdown/Mixdown - {n:02} *.wav"))
                    for n in nums
                ]
                if key == "mix"
                else [Path(i["source"])]
            )
            for path in paths:
                folder = (
                    root
                    / "teljes-ellenorzes"
                    / i["book"]
                    / (key + path.stem[10:12] if key == "mix" else key)
                )
                folder.mkdir(parents=True, exist_ok=True)
                save(
                    folder / "source.json", {"path": str(path), "duration": sf.info(path).duration}
                )
                transcribe(path, folder)
