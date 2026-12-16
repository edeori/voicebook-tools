"""Measure reference joins separately from predictions on known repeat gaps."""
from pathlib import Path
from collections import Counter
import sys,json
import soundfile as sf
from audiobook_editor.benchmark import read
from audiobook_editor.join_review import Manuscript,JoinReview


def measure(root,groups,out):
    out.mkdir(exist_ok=True,parents=True)
    items={Path(x["source"]).stem:x for x in read(root/"manifest.json")}
    books={}
    audit=[]
    summary={}
    for split in ("train","dev","test"):
        rows=read(groups/(split+".json"))
        verified=[r for r in rows if None not in r["labels"] and r["labels"].count(0)==1]
        gaps={(r["source"],*s) for r in rows for s in r["refs"] if s}
        states=Counter()
        for name in sorted({s for s,a,b in gaps}):
            source=Path(items[name]["source"])
            pdf,=[f for f in source.parent.parent.glob("*.pdf") if not f.name.startswith(".")]
            if pdf not in books:
                books[pdf]=Manuscript(pdf)
            joins=JoinReview(read(root/"atirat"/(name+".json"))["words"],books[pdf])
            for s,a,b in sorted(gaps):
                if s==name:
                    states[joins.context(a,b)]+=1
            if split=="test":
                with sf.SoundFile(source) as audio:
                    for r in read(groups/"boundaries.json"):
                        if r["source"]!=name:
                            continue
                        value=joins.refine(audio,r["pred"],r["span"])
                        audit.append(dict(**r,manual=joins.context(*r["ref"]),join=value,
                                          inside=any(joins.inside(t) for t in r["pred"])))
        summary[split]=dict(last=sum(r["labels"][-1]==0 for r in verified),single=len(verified),
                            manual=states)
        print(split,summary[split],flush=True)
    (out/"joins.json").write_text(json.dumps(audit,indent=2))
    (out/"summary.json").write_text(json.dumps(summary,indent=2))
    print(Counter(r["join"]["status"] for r in audit),sum(r["inside"] for r in audit))


if __name__=="__main__":
    measure(*map(Path,sys.argv[1:]))
