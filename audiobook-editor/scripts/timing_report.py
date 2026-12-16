"""Measure actual timing in the exported projects after all speech vetoes."""
import sys,json
from pathlib import Path
import numpy as np
from audiobook_editor.benchmark import read,digest
from audiobook_editor.training import intersections
from pause_audit import shift
from timing_data import progress


def compare(rows):
    y,p=np.array(rows).T
    ref=(abs(y)>=.08)*np.sign(y)
    chosen=(abs(p)>=.07999)*np.sign(p)
    same=(ref==chosen)&(ref!=0)
    return dict(n=len(y),manual=int(sum(ref!=0)),actions=int(sum(chosen!=0)),
                correct=int(sum(same)),extra=int(sum((chosen!=0)&~same)),
                extended=int(sum(same&(ref>0))),long=int(sum(ref>0)),
                close=int(sum(same&(abs(y-p)<=.15))),error=round(float(abs(y-p).sum()),3))


def run(root):
    index=[r for r in read(root/"index.json") if r["split"]=="test"]
    blocks=read(root/"metrics.json")
    archive={}
    output={}
    for name in blocks:
        folder=root/"studio"/name
        archive[name]=dict(model=digest(root/name/"model.json"),projects={})
        for b in sorted({r["book"] for r in index}):
            log=read(folder/(b+".audit.json"))
            assert log["sha256"]==digest(folder/(b+".song"))
            assert log["edl"]==digest(folder/(b+".edl.json"))
            assert log["model"]==archive[name]["model"]
            archive[name]["projects"][b]=log
    (root/"versions.json").write_text(json.dumps(archive,indent=2,ensure_ascii=False))
    paired={k:[] for k in blocks}
    by_book={k:{} for k in blocks}
    for record in index:
        b=record["book"]
        src=Path(record["source"])
        events={}
        for name in blocks:
            doc=read(root/"studio"/name/(b+".edl.json"))
            track=next(t for t in doc["tracks"] if src.samefile(t["source_audio"]))
            rate=track["sample_rate"]
            events[name]=[(s["timeline_seconds"],s["start_sample"]/rate,s["end_sample"]/rate)
                          for s in track["keep_segments"]]
        for row in read(root/"files"/record["file"])["rows"]:
            changes={}
            for name,seq in events.items():
                a=shift(seq,row["start"]-.015)
                z=shift(seq,row["end"]+.015)
                if a is None or z is None:
                    break
                changes[name]=round(z-a,5)
            if len(changes)!=len(blocks):
                continue
            for name,d in changes.items():
                pair=(row["delta"],d)
                paired[name].append(pair)
                by_book[name].setdefault(b,[]).append(pair)
    for name,data in paired.items():
        logs=archive[name]["projects"]
        same=all(log["retakes"]==archive["Model-3"]["projects"][k]["retakes"] for k,log in logs.items())
        output[name]=dict(total=compare(data),books={b:compare(r) for b,r in by_book[name].items()},
            identical_retake_cuts=same,unmatched=sum(log["unmatched"] for log in logs.values()))
        print(name,output[name]["total"],output[name]["unmatched"])
    (root/"exports.json").write_text(json.dumps(output,indent=2))
    csv=["Modell;Könyv;Mérhető;Kézi;Automata;Találat;Többlet;Hosszabbítva;Kézi hosszabbítás;150 ms;Abszolút hiba (s)"]
    for name,r in output.items():
        for book,counts in dict(**r["books"],Összesen=r["total"]).items():
            csv.append(";".join([name,book,*map(str,counts.values())]))
    (root/"Visszameres.csv").write_text("\n".join(csv)+"\n",encoding="utf-8-sig")
    progress(root,98,"Összesítés · 28 projekt","Vágási pontok és modellverziók ellenőrzése")


if __name__=="__main__":
    run(Path(sys.argv[1]))
