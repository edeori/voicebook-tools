import json,sys
from pathlib import Path
from collections import Counter
import numpy as np
from audiobook_editor.benchmark import dataset,read
from audiobook_editor.take_pairs import pairs,inputs,label


def prepare(root,cache,out):
    out.mkdir(parents=True,exist_ok=False)
    items={Path(i["source"]).stem:i for i in read(root/"manifest.json")}
    groups=dataset(root,cache,out)
    for split,records in groups.items():
        rows=[]
        data=[]
        for name,x,_ in records:
            checks=read(Path(items[name]["labels"]))["checks"]
            words=read(root/"atirat"/(name+".json"))["words"]
            for pair in pairs(words):
                features=inputs(pair,x)
                if features is None:
                    continue
                labels=[label(s,checks) for s in pair["spans"]]
                rows.append(dict(source=name,book=items[name]["book"],labels=labels,**pair))
                data.append(features)
        print(split,len(rows),Counter(tuple(r["labels"]) for r in rows),flush=True)
        (out/(split+".json")).write_text(json.dumps(rows,ensure_ascii=False,indent=2))
        np.save(out/(split+".npy"),np.stack(data))


if __name__=="__main__":
    prepare(*map(Path,sys.argv[1:]))
