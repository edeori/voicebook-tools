"""Run full-source inference without consulting labels until scoring."""

import json
import sys
import time
from pathlib import Path

from session_pauses import save

from audiobook_editor.corpus_model import checks_for_review, sentence_audit
from audiobook_editor.manuscript import alignment, book_tokens
from audiobook_editor.training import intersections


def read(path):
    return json.loads(Path(path).read_text())


def evaluate(root, item, stage):
    source = Path(item["source"])
    dest = root / "vegso" / stage
    models = read(dest / "model.json")
    words, book = [], []
    if stage == "szoveg":
        words = read(root / "atirat" / (source.stem + ".json"))["words"]
        (pdf,) = [
            p for p in Path(item["song"]).parent.parent.glob("*.pdf") if not p.name.startswith(".")
        ]
        book = book_tokens(pdf)
    result = checks_for_review(source, words, book, models)
    spans = [(r["start"], r["end"]) for r in result["review"]]
    if words:
        result["sentences"] = sentence_audit(words, book, alignment(words, book), spans)
    ref = read(item["labels"])["checks"]

    def length(parts):
        return sum(y - x for x, y in parts)

    flagged = length(intersections(spans, ref["kept"]))
    removed = length(intersections(spans, ref["gaps"]))
    total = length(spans)
    stats = {
        "seconds": item["seconds"],
        "count": len(spans),
        "retained_seconds": round(flagged, 3),
        "removed_seconds": round(removed, 3),
        "unknown_seconds": round(total - removed - flagged, 3),
        "isolated": sum(r["kind"] == "isolated" for r in result["review"]),
    }
    if words:
        stats.update(
            affected_sentences=sum(bool(r["affected_words"]) for r in result["sentences"]),
            sentences=len(result["sentences"]),
            aligned=result["aligned"],
            words=len(words),
        )
    save(dest / (item["book"] + "-ellenorzes.json"), dict(summary=stats, **result))
    return stats


def report(root, stage):
    stats = {}
    for i in read(root / "manifest.json"):
        if i["split"] == "test":
            stats[i["book"]] = evaluate(root, i, stage)
    save(root / "vegso" / stage / "teljes-meres.json", stats)
    print(stage, stats, flush=True)
    lines = [
        "# Teljes fájlos mérés",
        "",
        "A jelöltek az eredeti hangban lévő, meghallgatandó szakaszok. Az időtartamok a kézi referenciával való egyezést mutatják. A bizonytalan címkéjű hang külön oszlopban szerepel.",
        "",
        "| Könyv | Jelzések | Ebből izolált hang | Kézzel kivágott idő (s) | Kézzel megtartott idő (s) | Ismeretlen (s) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for book, s in stats.items():
        lines.append(
            f"| {book} | {s['count']} | {s['isolated']} | {s['removed_seconds']} | {s['retained_seconds']} | {s['unknown_seconds']} |"
        )
    lines.extend(
        [
            "",
            "[Modell](model.json) · [Címkézett esetek](meres.json) · [Hideg Polgárháború](Hideg-ellenorzes.json) · [Légy az őrangyalom](Orangyal-ellenorzes.json)",
        ]
    )
    (root / "vegso" / stage / "RIPORT.md").write_text("\n".join(lines))


if __name__ == "__main__":
    root = Path(sys.argv[1])
    report(root, "akusztika")
    if "--watch" in sys.argv:
        while not (root / "vegso/szoveg/meres.json").exists():
            time.sleep(60)
        report(root, "szoveg")
