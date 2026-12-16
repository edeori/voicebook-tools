"""Resumable, offline two-book training experiment. Outputs live only below run_dir."""

import argparse
import hashlib
import json
import os
import subprocess
import time
import traceback
from datetime import datetime
from pathlib import Path

import numpy as np
import soundfile as sf
from session_asr import read_window
from session_pauses import load_file, save

from audiobook_editor.export import export
from audiobook_editor.pause_training import add_pauses, fit_pauses, pause_metrics
from audiobook_editor.training import (
    event_metrics,
    fit,
    predictions,
    review,
)
from audiobook_editor.training_labels import examples

HERE = Path(__file__).resolve().parents[1]
PILOT = HERE / "out/training-pilot"


def read(path):
    return json.loads(Path(path).read_text())


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def log(root, text):
    with (root / "folyamat.log").open("a") as out:
        print(datetime.now().isoformat(timespec="seconds"), text, file=out, flush=True)
    print(text, flush=True)


def inventory(root):
    files = {}
    for book, pattern in (("Hideg", "H*"), ("Orangyal", "L*")):
        (folder,) = root.parent.glob(pattern)
        (song,) = folder.glob("*/" + pattern + ".song")
        if book == "Hideg":
            paths = [
                p
                for prefix in ("I_", "II_", "III_")
                for p in sorted(folder.glob("RX/" + prefix + "*.wav"))
            ]
            used = set(paths)
            paths += sorted(
                p for p in folder.glob("RX/*.wav") if not p.name.startswith(".") and p not in used
            )
        else:
            paths = sorted(folder.glob("RX/[0-9]*.wav"))
        files[book] = [{"source": str(f), "song": str(song), "book": book} for f in paths]
    return files


def cached(root, item):
    # Reuse label data only for the same source, analysis and project revision.
    p = Path(item["source"])
    dest = root / "meresek" / (Path(item["analysis"]).stem + "-labels.json")
    key = [str(p), p.stat().st_size, p.stat().st_mtime_ns, sha(item["analysis"]), sha(item["song"])]
    key.append(item.get("extended", False))
    if dest.exists():
        doc = read(dest)
        if doc["key"] == key:
            return doc["rows"], doc["checks"]
    rows, checks = examples({**item, "split": item.get("split", "unassigned")})
    save(dest, {"key": key, "rows": rows, "checks": checks})
    return rows, checks


def evaluated(analysis, checks, cuts):
    metrics = event_metrics(analysis, checks, cuts)
    errors = []
    for a, b in cuts:
        gaps = checks["gaps"]
        if not gaps:
            continue

        def iou(interval, a=a, b=b):
            x, y = interval
            return max(0, min(b, y) - max(a, x)) / max(b - a, y - x, 1e-9)

        best = max(gaps, key=iou)
        if iou(best) >= 0.5:
            errors.extend([abs(best[0] - a), abs(best[1] - b)])
    metrics["boundary_median_ms"] = round(np.median(errors) * 1000, 1) if errors else None
    return metrics


def stats(item, checks, model):
    a = read(item["analysis"])
    cuts = [(r["start"], r["end"]) for r in predictions(a, model)]
    rules = [
        c for g in a["retake_groups"] if g["status"] == "SUGGESTED" for c in g["suggested_cut"]
    ]
    return {
        "book": item["book"],
        "source": item["source"],
        "model": evaluated(a, checks, cuts),
        "rules": evaluated(a, checks, rules),
        "events": checks["events"],
        "verified": checks["verified_events"],
    }


def repeat_fit(root, dest, train, cal):
    dataset = []
    for item in train:
        rows, _ = cached(root, item)
        dataset.extend(rows)
    base = fit(dataset)
    base["extended"] = any(i.get("extended") for i in train)
    if not base["converged"]:
        raise RuntimeError("Repeat fit did not converge")
    # Estimate boundary shifts per physical edit rather than per transcript alternative.
    offsets = []
    for item in train:
        _, c = cached(root, item)
        a = read(item["analysis"])
        matches = {}
        for r in predictions(a, base):
            for x, y in c["gaps"]:
                overlap = max(0, min(y, r["end"]) - max(x, r["start"]))
                quality = overlap / max(y - x, r["end"] - r["start"], 1e-9)
                if quality > 0.7 and quality > matches.get((x, y), (0,))[0]:
                    matches[x, y] = (quality, x - r["start"], y - r["end"])
        offsets.extend([v[1:] for v in matches.values()])
    shift = np.median(offsets, axis=0) if offsets else [0, 0]
    # Conservative inward shifts capped at 200 ms; calibration also tries unchanged boundaries.
    shift = [
        round(float(np.clip(shift[0], 0, 0.2)), 4),
        round(float(np.clip(shift[1], -0.2, 0)), 4),
    ]
    options = []
    for threshold, sim, pause, min_words in [
        (0.5, 0, -1, 1),
        (0.8, 0.72, 0.2, 1),
        (0.8, 0.72, 0.2, 2),
        (0.8, 0.82, -0.02, 3),
        (0.92, 0.78, 0.2, 2),
        (0.98, 0.82, 0.25, 2),
    ]:
        for adjustment in ([0, 0], shift):
            m = dict(
                base,
                threshold=threshold,
                repeat_evidence={"similarity": sim, "pause": pause, "min_words": min_words},
                boundary_adjustment=adjustment,
            )
            results = [stats(i, cached(root, i)[1], m) for i in cal]
            excess = sum(
                max(
                    0,
                    r["model"]["kept_word_seconds_at_risk"]
                    - r["rules"]["kept_word_seconds_at_risk"],
                )
                for r in results
            )
            found = sum(r["model"]["gaps_at_least_half_covered"] for r in results)
            risk = sum(r["model"]["kept_word_seconds_at_risk"] for r in results)
            options.append((found - 2 * excess - 0.1 * risk, m, results))
    best = max(options, key=lambda o: o[0])
    model = best[1]
    model.update(
        version=2,
        train_sources=[i["source"] for i in train],
        rows=len(dataset),
        distinct_positive_edits=len({(r["source"], r["decision"]) for r in dataset if r["label"]}),
        boundary_examples=len(offsets),
    )
    save(dest / "ismetles-model.json", model)
    save(
        dest / "ismetles-kalibracio.json",
        [
            {
                "utility": v,
                "threshold": m["threshold"],
                "guard": m["repeat_evidence"],
                "adjustment": m["boundary_adjustment"],
                "files": r,
            }
            for v, m, r in options
        ],
    )
    return model


def pause_fit(root, dest, train, cal):
    out = root / "szunetek"
    model_by_book = {}
    for book in ("Hideg", "Orangyal"):
        rows = [r for i in train if i["book"] == book for r in load_file(i, out)["rows"]]
        model = fit_pauses(rows)
        if not model["converged"]:
            raise RuntimeError(f"Pause fit did not converge: {book}")
        dev = [load_file(i, out)["rows"] for i in cal if i["book"] == book]
        trials = []
        for t in (0.5, 0.65, 0.8, 0.9, 0.95, 0.98):
            temp = dict(model, threshold=t)
            result = [pause_metrics(batch, temp) for batch in dev]
            utility = sum(r["tp"] - 2 * r["fp"] for r in result)
            trials.append((utility, t, result))
        _, model["threshold"], _ = max(trials, key=lambda v: (v[0], v[1]))
        model.update(
            book=book,
            training_examples=len(rows),
            train_sources=[i["source"] for i in train if i["book"] == book],
        )
        model_by_book[book] = model
        save(dest / (book + "-szunet-model.json"), model)
        save(dest / (book + "-szunet-kalibracio.json"), trials)
    return model_by_book


def check_gate(results):
    model = [r["model"] for r in results]
    rules = [r["rules"] for r in results]
    found = sum(m["gaps_at_least_half_covered"] for m in model)
    total = sum(m["verified_gaps_with_words"] for m in model)
    reasons = []
    if (
        total < 5
        or found < 0.75 * total
        or found < sum(m["gaps_at_least_half_covered"] for m in rules)
    ):
        reasons.append("Az újramondásjelöltek lefedése vagy a mérhető példaszám alacsony.")
    for r in results:
        if r["model"]["kept_word_seconds_at_risk"] > r["rules"]["kept_word_seconds_at_risk"] + 0.05:
            reasons.append(
                f"{Path(r['source']).stem}: a javasolt vágások több megtartott beszédet érintenek."
            )
        p = r["pause"]
        if (
            p["tp"] < 5
            or p["tp"] < 0.85 * (p["tp"] + p["fp"])
            or p["tp"] < 0.5 * (p["tp"] + p["fn"])
            or (p["boundary_median_ms"] or 0) > 200
        ):
            reasons.append(
                f"{Path(r['source']).stem}: a szünetek pontossága, lefedése vagy határhibája nem elég jó."
            )
    return reasons


def write_report(root, stage, results, reasons, status):
    lines = [
        "# Helyi hangoskönyvvágó – tanítási eredmények",
        "",
        f"Állapot: {status}",
        f"Modellkönyvtár: `{stage}`",
        "",
        "A jelöltek Studio One-eseményekből és a kész mixen ellenőrzött hangrészletekből származnak. A beszédveszteség a megtartott ASR-szóidők metszete. A mérés a hitelesített tartományokra vonatkozik.",
        "",
        "| Felvétel | Modell találat / mérhető rés | Szabály találat | Megtartott szóidő érintve: modell / szabály (s) | Szünet TP / FP / FN | Határhiba medián (ms), szünet |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        m = r["model"]
        b = r["rules"]
        p = r.get("pause", {})
        lines.append(
            f"| {Path(r['source']).stem} | {m['gaps_at_least_half_covered']} / {m['verified_gaps_with_words']} | {b['gaps_at_least_half_covered']} | {m['kept_word_seconds_at_risk']} / {b['kept_word_seconds_at_risk']} | {p.get('tp', '–')} / {p.get('fp', '–')} / {p.get('fn', '–')} | {p.get('boundary_median_ms', '–')} |"
        )
    lines += [
        "",
        "A szünetpontok teljes fájlokon, az ismétlések az adott átirat lefedettségében szerepelnek. Egy találat legalább félig lefedi a kézi vágási rést.",
        "",
        *["- " + r for r in reasons],
        "",
        "A sorozatok könyvtáraiban található a fájlfelosztás, a küszöbök visszamérése, a mintaszám és a két modell. A .song próbák a meghajtón lévő RX-felvételeket használják.",
    ]
    for path in (stage / "RIPORT.md", root / "EREDMENY.md"):
        temp = path.with_suffix(".tmp")
        temp.write_text("\n".join(lines) + "\n")
        temp.replace(path)


def iteration(root, name, train, cal, test, ac_train, ac_cal):
    dest = root / name
    dest.mkdir(exist_ok=True)
    source_sets = [{i["source"] for i in items} for items in (train, cal, test)]
    if any(source_sets[i] & source_sets[j] for i, j in [(0, 1), (0, 2), (1, 2)]):
        raise ValueError("Recording split overlaps")
    save(
        dest / "felosztas.json",
        {"train": train, "cal": cal, "test": test, "pause_train": ac_train, "pause_cal": ac_cal},
    )
    m = repeat_fit(root, dest, train, cal)
    pm = pause_fit(root, dest, ac_train, ac_cal)
    results = []
    for i in test:
        a = read(i["analysis"])
        s = stats(i, cached(root, i)[1], m)
        book = i["book"]
        s["pause"] = pause_metrics(load_file(i, root / "szunetek")["rows"], pm[book])
        results.append(s)
        new = add_pauses(review(a, m), pm[book])
        analysis = dest / (Path(i["source"]).stem + "-javaslat.json")
        save(analysis, new)
        song = analysis.with_suffix(".song")
        if not song.exists():
            export(analysis, [], song, draft=True)
    reasons = check_gate(results)
    save(dest / "meres.json", {"files": results, "gate_reasons": reasons})
    write_report(root, dest, results, reasons, "Lezárt mérési kör")
    return reasons


def windows(root, files, indices, seconds, tag):
    rows = []
    for n in indices:
        for book in files:
            f = files[book][n - 1]
            duration = sf.info(f["source"]).duration
            start = round(max(0, min(400, duration - seconds - 1)))
            dest = root / "atirat" / (Path(f["source"]).stem + "-" + tag + ".json")
            length = min(seconds, max(1, int(duration - start)))
            read_window(Path(f["source"]), dest, start, length)
            rows.append(dict(**f, analysis=str(dest), start=start, duration=length))
    return rows


def execute(root):
    os.environ["HF_HUB_OFFLINE"] = "1"
    files = inventory(root)
    save(root / "forrasjegyzek.json", files)
    old = read(PILOT / "manifest.json")
    for item in old:
        item["analysis"] = str((HERE / item["analysis"]).resolve())
        item["book"] = "Hideg" if Path(item["source"]).name.startswith("I_") else "Orangyal"
    fresh = read(root / "asr-manifest.json")
    for i in fresh:
        read_window(Path(i["source"]), Path(i["analysis"]), i["start"], i["duration"])
    initial_test = fresh[2:]
    train = old[:4]
    cal = old[4:] + fresh[:2]
    ac_train = [files[b][n - 1] for b in files for n in (1, 2, 6)]
    ac_cal = [files[b][n - 1] for b in files for n in (3, 4)]
    first_result = root / "kor-1" / "meres.json"
    if first_result.exists():
        reasons = read(first_result)["gate_reasons"]
    else:
        reasons = iteration(root, "kor-1", train, cal, initial_test, ac_train, ac_cal)
    # Round 2 uses new independent recordings and more verified examples; round 1's
    # development/test material becomes development data, explicitly recorded as such.
    if reasons:
        log(root, "Első vakmérés lezárva. Bővített finomítás indul új felvételekkel.")
        new_train = windows(root, files, (6, 7), 960, "16perc")
        new_cal = windows(root, files, (8,), 960, "16perc")
        new_test = windows(root, files, (9,), 960, "16perc")
        train = train + cal + initial_test + new_train
        cal = new_cal
        ac_train = [files[b][n - 1] for b in files for n in range(1, 8)]
        ac_cal = new_cal
        for i in train + cal + new_test:
            i["extended"] = True
        reasons = iteration(root, "kor-2", train, cal, new_test, ac_train, ac_cal)
        stage = root / "kor-2"
    else:
        stage = root / "kor-1"
    if not reasons:
        log(root, "A vakmérés elérte a kiterjesztési küszöböt. Teljes korpusz feldolgozása.")
        # Source-level partition: reserve the last two long, previously unused original recordings per book.
        train_all = []
        cal_all = []
        test_all = []
        for entries in files.values():
            long = [i for i in entries[9:] if sf.info(i["source"]).duration >= 1200]
            if len(long) < 3:
                raise ValueError("Insufficient independent recordings for corpus test")
            valid = long[-3]["source"]
            hold = {i["source"] for i in long[-2:]}
            for i in entries:
                p = Path(i["source"])
                info = sf.info(p)
                dest = root / "atirat" / (p.stem + "-teljes.json")
                if not dest.exists():
                    words = []
                    for start in range(0, int(np.ceil(info.duration)), 300):
                        part = dest.parent / (p.stem + f"-{start:06}.json")
                        read_window(p, part, start, min(300, info.duration - start))
                        doc = read(part)
                        words += doc["transcript_words"]
                    from audiobook_editor.models import Word
                    from audiobook_editor.retake_detection import detect_retakes

                    groups = detect_retakes([Word.from_dict(w) for w in words])
                    doc.update(
                        transcript_words=words,
                        retake_groups=[g.to_dict() for g in groups],
                        analyzed_seconds=info.duration,
                    )
                    doc.pop("window", None)
                    save(dest, doc)
                row = dict(**i, analysis=str(dest), extended=True)
                (
                    test_all
                    if i["source"] in hold
                    else cal_all
                    if i["source"] == valid
                    else train_all
                ).append(row)
                log(root, f"Teljes átirat készen: {p.name}")
        reasons = iteration(
            root, "teljes-korpusz", train_all, cal_all, test_all, train_all, cal_all
        )
        stage = root / "teljes-korpusz"
    results = read(stage / "meres.json")["files"]
    write_report(
        root,
        stage,
        results,
        reasons,
        "Befejezve – szerkesztői ellenőrzés szükséges"
        if reasons
        else "Befejezve – a mért küszöbök teljesültek",
    )
    save(
        root / "KESZ.json",
        {
            "model": str(stage / "ismetles-model.json"),
            "pause_models": [str(stage / (b + "-szunet-model.json")) for b in files],
            "report": str(root / "EREDMENY.md"),
            "gate_reasons": reasons,
        },
    )
    log(root, "Befejezve.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    root = parser.parse_args().run_dir.resolve(strict=True)
    # Adopt work produced by the already running first-pass ASR process.
    if pid := os.environ.get("AUDIOBOOK_FIRST_ASR_PID"):
        while True:
            result = subprocess.run(
                ["ps", "-p", pid, "-o", "command="], capture_output=True, text=True, check=False
            )
            if result.returncode or "session_asr.py" not in result.stdout:
                break
            time.sleep(20)
    for attempt in range(3):
        try:
            execute(root)
            break
        except Exception:
            log(root, traceback.format_exc())
            if attempt == 2:
                (root / "HIBA.txt").write_text(traceback.format_exc())
                raise
            time.sleep(20)
