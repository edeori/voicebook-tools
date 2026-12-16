"""Fit and independently evaluate a pause model across complete Studio One recordings."""

import argparse
import json
from pathlib import Path

import soundfile as sf

from audiobook_editor.pause_training import (
    fit_pauses,
    label_pauses,
    pause_candidates,
    pause_metrics,
)
from audiobook_editor.training_labels import verified_edits


def save(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    temp.replace(path)


def load_file(item, out):
    p = Path(item["source"])
    dest = out / (p.stem + ".json")
    stamp = [p.stat().st_size, p.stat().st_mtime_ns, Path(item["song"]).stat().st_mtime_ns]
    if dest.exists():
        data = json.loads(dest.read_text())
        if data["stamp"] == stamp:
            return data
    info = sf.info(p)
    checks = verified_edits(item, {"source_audio": str(p), "duration_seconds": info.duration})
    rows = label_pauses(pause_candidates(p), checks, str(p))
    data = {
        "stamp": stamp,
        "source": str(p),
        "duration": info.duration,
        "checks": checks,
        "rows": rows,
    }
    save(dest, data)
    print(p.stem, len(rows), "labeled pauses", sum(r["label"] for r in rows), "cuts", flush=True)
    return data


def main(root):
    root = Path(root)
    out = root / "szunetek"
    out.mkdir(exist_ok=True)
    notion = root.parent
    files = []
    for pattern in ("H*", "L*"):
        (book,) = notion.glob(pattern)
        (song,) = book.glob("*/" + pattern + ".song")
        if pattern == "L*":
            paths = sorted(book.glob("RX/[0-9]*.wav"))
        else:
            paths = sorted(book.glob("RX/I_*.wav")) + sorted(book.glob("RX/II_*.wav"))
        for index in range(7):
            split = ["train", "train", "development", "development", "test", "train", "test"][index]
            files.append(
                {"source": str(paths[index]), "song": str(song), "book": pattern[0], "split": split}
            )
    save(out / "manifest.json", files)
    batches = {}
    for item in files:
        if item["split"] != "test":
            batches[item["source"]] = load_file(item, out)
    train = [r for f in files if f["split"] == "train" for r in batches[f["source"]]["rows"]]
    model = fit_pauses(train)

    def dev_metrics(model):
        return [
            pause_metrics(batches[f["source"]]["rows"], model)
            for f in files
            if f["split"] == "development"
        ]

    scores = []
    for cutoff in (0.5, 0.65, 0.8, 0.9, 0.95, 0.98):
        trial = dict(model, threshold=cutoff)
        stats = dev_metrics(trial)
        # Penalize unnecessary edits twice as heavily as missing a cut.
        utility = sum(s["tp"] - 2 * s["fp"] for s in stats)
        scores.append((utility, cutoff, stats))
    _, model["threshold"], _ = max(scores, key=lambda s: (s[0], s[1]))
    model["train_files"] = [f["source"] for f in files if f["split"] == "train"]
    save(out / "model.json", model)
    save(out / "kalibracio.json", scores)
    summary = []
    for f in files:
        data = batches.get(f["source"]) or load_file(f, out)
        stats = pause_metrics(data["rows"], model)
        summary.append(
            dict(
                **f,
                seconds=data["duration"],
                verified=data["checks"]["verified_events"],
                events=data["checks"]["events"],
                **stats,
            )
        )
        save(out / "meres.json", summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root")
    main(parser.parse_args().root)
