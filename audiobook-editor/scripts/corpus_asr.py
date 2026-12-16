"""Resumable whole-file segmented ASR, reusing previous complete transcript caches."""

import json
import os
import sys
import time
import traceback
from pathlib import Path

from session_asr import read_window
from session_pauses import save


def collect(item, root, *, min_pause=.5):
    source = Path(item["source"])
    dest = root / "atirat" / (source.stem + ".json")
    if dest.exists():
        return
    old = root.parent / "teljes-ellenorzes" / item["book"]
    words = []
    if source.stem.startswith("09_legy"):
        folder = old / "raw"
        if Path(json.loads((folder / "source.json").read_text())["path"]) != source:
            raise ValueError("Transcript mismatch")
        for f in sorted(folder.glob("[0-9]*.json")):
            words.extend(json.loads(f.read_text()))
    elif source.stem == "II_03_az_antant":
        for f in sorted((old / "szegmentalt").glob("[0-9]*.json")):
            data = json.loads(f.read_text())
            if Path(data["source_audio"]) != source:
                raise ValueError("Transcript mismatch")
            words.extend(data["transcript_words"])
    else:
        for start in range(0, int(item["seconds"]) + 1, 300):
            duration = min(300, item["seconds"] - start)
            if duration < 0.01:
                continue
            chunk = root / ("blokkok" if min_pause==.5 else "hosszu") / source.stem / f"{start:05}.json"
            read_window(source, chunk, start, duration, min_pause=min_pause)
            words.extend(json.loads(chunk.read_text())["transcript_words"])
    if not words:
        raise ValueError("Empty transcript")
    save(dest, {"source": str(source), "duration": item["seconds"], "words": words})
    print("READY", source.stem, len(words), flush=True)


if __name__ == "__main__":
    os.environ["HF_HUB_OFFLINE"] = "1"
    root = Path(sys.argv[1])
    (root / "atirat").mkdir(exist_ok=True)
    items = json.loads((root / "manifest.json").read_text())

    def priority(item):
        stem = Path(item["source"]).stem
        return (
            not stem.startswith(("II_03_", "09_legy")),
            item["split"] == "test",
            item["split"] == "dev",
            item["seconds"],
        )

    for item in sorted(items, key=priority):
        for attempt in range(3):
            try:
                collect(item, root)
                break
            except Exception:
                traceback.print_exc()
                if attempt == 2:
                    raise
                time.sleep(20)
    save(root / "asr-ready.json", {"files": len(items)})
