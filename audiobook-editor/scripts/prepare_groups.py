from pathlib import Path
import sys,json
import numpy as np
from audiobook_editor.benchmark import read,dataset
from audiobook_editor.take_groups import groups,sequence,windows
from audiobook_editor.take_pairs import label


def prepare(root,cache,out):
    out.mkdir(parents=True,exist_ok=False)
    items={Path(i["source"]).stem:i for i in read(root/"manifest.json")}
    for split,records in dataset(root,cache,out).items():
        rows=[]
        seq=[]
        edges=[]
        for name,x,_ in records:
            checks=read(Path(items[name]["labels"]))["checks"]
            words=read(root/"atirat"/(name+".json"))["words"]
            for g in groups(words):
                data=sequence(g,x)
                if data is None:
                    continue
                labels=[label(s,checks) for s in g["spans"]]
                refs=[]
                for (a,b),y in zip(g["spans"],labels):
                    gap=next(([l,r] for l,r in checks["gaps"] if min(r,b)-max(l,a)>=.95*(b-a)),None) if y==1 else None
                    refs.append(gap)
                rows.append(dict(source=name,book=items[name]["book"],labels=labels,refs=refs,**g))
                seq.extend(data)
                edges.extend(windows(s,x) for s in g["spans"])
        np.savez_compressed(out/(split+".npz"),seq=np.stack(seq),edges=np.stack(edges))
        (out/(split+".json")).write_text(json.dumps(rows,ensure_ascii=False,indent=2))
        good=[r for r in rows if None not in r["labels"]]
        print(split,len(rows),len(good),sum(len(r["labels"])>=3 for r in good),
              len({(r["source"],*s) for r in rows for s in r["refs"] if s}),flush=True)


if __name__=="__main__":
    prepare(*map(Path,sys.argv[1:]))
