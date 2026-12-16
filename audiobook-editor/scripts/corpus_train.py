"""Refresh a review-only model as source transcripts become available."""

import json
import sys
import time
from pathlib import Path

from session_pauses import save

from audiobook_editor.acoustic import FEATURES
from audiobook_editor.corpus_model import TEXT, predict, text_rows, train_model
from audiobook_editor.manuscript import alignment, book_tokens, discrepancies
from audiobook_editor.pause_training import fit_pauses, pause_metrics


def read(path):
    return Path(path).read_text()


def load(path):
    return json.loads(read(path))


def select(rows, kind, with_text):
    for row in rows:
        if kind == "isolated":
            if row["features"][0] > 2 or row["action"] == "retake":
                continue
            if with_text and not row["features"][len(FEATURES) + 4]:
                continue
            label = row["action"] == "isolated"
        else:
            if row["action"] == "isolated":
                continue
            label = row["action"] == "retake" and abs(row["target"][1]) <= 1
            if row["action"] == "retake" and not label:
                continue
        yield dict(**row, label=int(label))


def metrics(rows, m, threshold):
    # Multiple candidate restarts for the same source span count once.
    decisions = {}
    for r in rows:
        key = (r["source"], r["decision"])
        p = predict(m, r)
        if key not in decisions or p > decisions[key][0]:
            decisions[key] = (p, r["label"])
    tp = sum(y for p, y in decisions.values() if p >= threshold)
    fp = sum(1 - y for p, y in decisions.values() if p >= threshold)
    return {"tp": tp, "fp": fp, "fn": sum(y for p, y in decisions.values() if p < threshold)}


def estimate(root, items, with_text, final):
    folder = "szoveg" if with_text else "akusztika"
    target = root / ("vegso" if final else "reszeredmeny") / folder
    target.mkdir(parents=True, exist_ok=True)
    data = {s: [] for s in ["train", "dev", "test"]}
    for i in items:
        if not final and i["split"] == "test":
            continue
        data[i["split"]].extend(load(root / folder / (Path(i["source"]).stem + ".json")))
    bundle = {}
    measurements = {}
    for kind in ("repeat", "isolated"):
        train = list(select(data["train"], kind, with_text))
        if len({r["label"] for r in train}) < 2:
            continue
        model = train_model(train, FEATURES + TEXT if with_text else FEATURES)
        dev = list(select(data["dev"], kind, with_text))
        if dev:
            trials = []
            for cutoff in (0.2, 0.35, 0.5, 0.65, 0.8, 0.9, 0.95):
                score = metrics(dev, model, cutoff)
                trials.append((score["tp"] - 2 * score["fp"], cutoff, score))
            model["threshold"] = max(trials, key=lambda t: t[:2])[1]
        bundle[kind] = model
        measurements[kind] = {
            "dev": metrics(dev, model, model["threshold"]),
            "positive_decisions": len({(r["source"], r["decision"]) for r in train if r["label"]}),
        }
        if final:
            for book in ("Hideg", "Orangyal"):
                sources = {i["source"] for i in items if i["book"] == book and i["split"] == "test"}
                rows = [r for r in select(data["test"], kind, with_text) if r["source"] in sources]
                measurements[kind][book] = metrics(rows, model, model["threshold"])
    if not bundle:
        return
    stats = {
        "files": len(items),
        "train_hours": sum(i["seconds"] for i in items if i["split"] == "train") / 3600,
        "measurements": measurements,
        "final": final,
    }
    save(target / "model.json", bundle)
    save(target / "meres.json", stats)
    print(folder, stats, flush=True)


def pauses(root, items):
    for book in ("Hideg", "Orangyal"):
        subset = [i for i in items if i["book"] == book]

        def rows(split, subset=subset):
            return [r for f in subset if f["split"] == split for r in load(f["labels"])["rows"]]

        model = fit_pauses(rows("train"))
        dev = rows("dev")
        trials = []
        for t in (0.5, 0.65, 0.8, 0.9, 0.95, 0.98):
            score = pause_metrics(dev, dict(model, threshold=t))
            trials.append((score["tp"] - 2 * score["fp"], t))
        model["threshold"] = max(trials)[1]
        save(root / (book + "-szunet-model.json"), model)
        result = pause_metrics(rows("test"), model)
        save(root / (book + "-szunet-teszt.json"), result)
        print(book, result, flush=True)


def main(root):
    items = load(root / "manifest.json")
    pauses(root, items)
    estimate(root, items, False, True)
    texts = root / "szoveg"
    texts.mkdir(exist_ok=True)
    books = {}
    for i in items:
        if i["book"] not in books:
            (pdf,) = [
                f for f in Path(i["song"]).parent.parent.glob("*.pdf") if not f.name.startswith(".")
            ]
            books[i["book"]] = book_tokens(pdf)
    processed = 0
    while True:
        ready = []
        for i in items:
            stem = Path(i["source"]).stem
            src = root / "atirat" / (stem + ".json")
            if not src.exists():
                continue
            dest = texts / src.name
            if not dest.exists():
                words = load(src)["words"]
                book = books[i["book"]]
                mapping = alignment(words, book)
                rows = load(root / "akusztika" / src.name)
                save(
                    texts / (stem + "-pdf.json"),
                    {
                        "words": len(words),
                        "matched": len(mapping),
                        "checks": discrepancies(words, book, mapping),
                    },
                )
                save(dest, list(text_rows(rows, words, mapping, book)))
            ready.append(i)
        final = len(ready) == len(items)
        if len(ready) > processed:
            estimate(root, ready, True, final)
            processed = len(ready)
            save(
                root / "allapot.json", {"files": processed, "total": len(items), "complete": final}
            )
        if final:
            break
        time.sleep(45)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
