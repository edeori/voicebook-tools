"""Build verified pause and repeated-take examples from every source in the three manifests."""
import json,sys
from pathlib import Path
import numpy as np
from audiobook_editor.benchmark import read,digest
from audiobook_editor.pause_adapt import candidates,label_pauses
from audiobook_editor.take_groups import groups,sequence
from audiobook_editor.take_pairs import label


def prepare(old,hoseg,cache,out):
    out.mkdir(exist_ok=True,parents=True)
    records={r['id']:r for r in read(cache/"dataset.json")["recordings"]}
    stats=[]
    for base,manifest in [(old,"manifest.json"),(hoseg,"Hoseg.manifest.json")]:
        for item in read(base/manifest):
            path=Path(item['source'])
            key=path.stem
            dest=out/(item["book"]+"-"+key+".json")
            if not dest.exists():
                tr=base/"atirat"/(key+".json")
                words=read(tr)["words"]
                checks=read(Path(item["labels"]))["checks"]
                assert Path(checks["source"]).samefile(path)
                if base==old:
                    record=records[key]
                    feature=Path(record["cache"])
                    assert digest(feature)==record["sha256"] and digest(tr)==record["transcript_sha256"]
                else:
                    feature=base/"features"/(key+".audio.npz")
                with np.load(feature) as data:
                    x=data["x"]
                assert abs(len(x)/10-item["seconds"])<1
                rows=label_pauses(candidates(path,words),checks,str(path))
                takes=examples(words,x,checks)
                dest.write_text(json.dumps(dict(pauses=rows,takes=takes)))
            data=read(dest)
            stats.append(dict(**item,file=str(dest),pauses=len(data["pauses"]),groups=len(data["takes"])))
            print(len(stats),key,len(data["pauses"]),len(data["takes"]),flush=True)
    assert len(stats)==56
    (out/"index.json").write_text(json.dumps(stats,indent=2,ensure_ascii=False))


def examples(words,x,checks):
    rows=[]
    for group in groups(words):
        if len(group['spans'])>10:
            continue
        labels=[label(s,checks) for s in group['spans']]
        data=sequence(group,x)
        if data is not None and None not in labels:
            rows.append(dict(labels=labels,x=data.tolist(),length=group['length']))
    return rows


if __name__=="__main__":
    prepare(*map(Path,sys.argv[1:]))
