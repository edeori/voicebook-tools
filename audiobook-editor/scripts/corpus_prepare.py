"""Inventory and verify narration. Keep native WAVs on the source drive."""

import json
import sys
from pathlib import Path

import soundfile as sf
from session_pauses import load_file, save


def prepare(root):
    root.mkdir(exist_ok=True)
    (root / "labels").mkdir(exist_ok=True)
    inventory = json.loads((root.parent / "forrasjegyzek.json").read_text())
    rows = []
    for items in inventory.values():
        for i in items:
            p = Path(i["source"])
            if p.stem == "Hideg_polgarhaboru_jav":
                continue
            split = "train"
            if p.stem.startswith(("II_04_", "11_legy")):
                split = "dev"
            if p.stem.startswith(("II_06_", "12_legy")):
                split = "test"
            cached = root.parent / "szunetek" / (p.stem + ".json")
            if not cached.exists():
                cached = root / "labels" / cached.name
            rows.append(dict(**i, split=split, labels=str(cached), seconds=sf.info(p).duration))
    save(root / "manifest.json", rows)
    for item in rows:
        path = Path(item["labels"])
        if path.parent != root / "labels":
            old = json.loads(path.read_text())
            source = Path(item["source"])
            if old["stamp"] != [
                source.stat().st_size,
                source.stat().st_mtime_ns,
                Path(item["song"]).stat().st_mtime_ns,
            ]:
                raise ValueError(f"Stale cached reference {path}")
        else:
            load_file(item, path.parent)


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
