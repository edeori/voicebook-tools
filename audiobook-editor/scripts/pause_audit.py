"""Measure changes in the interval between identical audio anchors across edits."""
from collections import Counter
import csv
import json
from pathlib import Path
import sys

import numpy as np
import soundfile as sf

from audiobook_editor.book_layout import decision_file
from audiobook_editor.benchmark import read, digest
from audiobook_editor.take_groups import groups
from audiobook_editor.take_pairs import label
from audiobook_editor.word_timing import energy
from desktop_audit import reference, active
from desktop_feedback import transcripts


def shift(events, point):
    offsets = [start - a for start, a, b in events if a <= point < b]
    return offsets[0] if len(offsets) == 1 else None


def direction(value):
    return int(value >= .08) - int(value <= -.08)


def anchors(power, step):
    loud = np.flatnonzero(power >= 10 ** (-45 / 10))
    for k in np.flatnonzero(np.diff(loud) >= 13):
        yield (loud[k] + .5) * step, (loud[k+1] + .5) * step


def summarize(rows, column):
    ref = np.array([r["manual"] for r in rows])
    pred = np.array([r[column] for r in rows])
    same = np.abs(pred-ref) <= .15
    shorter = ref <= -.08
    longer = ref >= .08
    cuts = pred <= -.08
    changed = shorter | longer
    return dict(n=len(ref), shortened=int(shorter.sum()), lengthened=int(longer.sum()),
                proposed=int(cuts.sum()), correct=int((shorter & cuts).sum()),
                opposite=int((longer & cuts).sum()), extensions=int((pred>=.08).sum()),
                close=int((shorter & cuts & same).sum()),
                close_changed=int((changed & same).sum()),
                mean_absolute_error_ms=round(float(np.abs(pred-ref)[changed].mean())*1000,1))


def run(root, manual):
    names=["Onharckep","Onharckep-visszatanitva"]
    projects=[]
    for name in names:
        song=root/(name+".song")
        freeze=read(song.with_suffix(".freeze.json"))
        edl=decision_file(song)
        assert digest(song)==freeze["sha256"] and digest(edl)==freeze["edl"]
        assert digest(manual)==read(song.with_suffix(".score.json"))["manual_sha256"]
        projects.append(read(edl)["tracks"])
    files=[Path(i["source"]) for i in read(root/"manifest.json")]
    cache=transcripts(root)
    hand=reference(manual,files)
    refs=read(root/"references.json")
    rows=[]
    repeats=[]
    stats=[]
    for number,(src,first,second) in enumerate(zip(files,*projects,strict=True),1):
        ref=refs[src.name]
        assert [list(x) for x in sorted(hand[src.name])]==ref["events"]
        words=read(cache[src.resolve()])["words"]
        counts=Counter()
        retained=[]
        for g in groups(words):
            labels=[label(s,ref) for s in g["spans"]]
            if all(y==0 for y in labels):
                retained.append(g)
            counts["unclear" if None in labels else "deleted" if any(labels) else "kept"]+=1
        counts.update(active_seconds=round(active(src,ref["gaps"]),3),file_number=number)
        cuts=[]
        sequences=[hand[src.name]]
        for track in (first,second):
            assert src.samefile(track["source_audio"])
            rate=track["sample_rate"]
            sequences.append([(s["timeline_seconds"],s["start_sample"]/rate,s["end_sample"]/rate)
                              for s in track["keep_segments"]])
            cuts.append([(c["start_sample"]/rate,c["end_sample"]/rate) for c in track["cuts"]])
        for name,events in zip(("before","after"),sequences[1:]):
            auto=dict(kept=[(a,b) for _,a,b in events],gaps=[])
            counts[name+"_kept95"]=sum(all(label(s,auto)==0 for s in g["spans"]) for g in retained)
        counts.update(before_retake_cuts=sum(not c["group_id"].startswith("pause") for c in first["cuts"]),
                      after_retake_cuts=sum(not c["group_id"].startswith("pause") for c in second["cuts"]))
        repeats.append(dict(counts))
        with sf.SoundFile(src) as f:
            power,step=energy(f)
        excluded=0
        for a,b in anchors(power,step):
            changes=[]
            for events in sequences:
                left,right=shift(events,a),shift(events,b)
                if left is None or right is None:
                    break
                changes.append(round(right-left,6))
            if len(changes)!=3:
                excluded+=1
                continue
            # A new section can introduce mandatory leading or trailing padding.
            # Exclude it from both systems using the same paired sample.
            if any(abs(change)>.001 and not any(a<=x and y<=b for x,y in proposal)
                   for change,proposal in zip(changes[1:],cuts)):
                excluded+=1
                continue
            rows.append(dict(file_number=number,start=round(a,4),end=round(b,4),
                             manual=changes[0],before=changes[1],after=changes[2]))
        stats.append(excluded)
    result=dict(files=repeats,excluded=stats)
    for name,start in [("all",1),("control",10)]:
        subset=[r for r in rows if r["file_number"]>=start]
        result[name]={k:summarize(subset,k) for k in ("before","after")}
    with (root/"Szunetvaltozasok.csv").open("w",encoding="utf-8-sig",newline="") as out:
        writer=csv.writer(out,delimiter=";")
        writer.writerow(["Fájl sorszáma","Kezdő támpont (s)","Záró támpont (s)","Kézi változás (s)",
                         "Vakteszt (s)","Visszatanítás után (s)"])
        writer.writerows(r.values() for r in rows if any(direction(r[k]) for k in ("manual","before","after")))
    (root/"Idozites.json").write_text(json.dumps(result,indent=2))
    print(result["all"],result["control"],sum(stats))
    print(sum((Counter(r) for r in repeats),Counter()))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
