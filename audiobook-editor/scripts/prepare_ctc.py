from pathlib import Path
import sys,time
import numpy as np
from audiobook_editor.benchmark import read,digest
from audiobook_editor.manuscript import book_tokens
from audiobook_editor.ctc_features import SCHEMA,load_logits,make_features,load_features


def prepare(root,groups,model,out):
    vocab=read(model/"vocab.json")
    dest=out/"features"
    dest.mkdir(exist_ok=True)
    items={Path(x["source"]).stem:x for x in read(root/"manifest.json")}
    books={}
    records=read(groups/"dataset.json")["recordings"]
    for row in sorted(records,key=lambda r:("dev","train","test").index(r["split"])):
        name=row["id"]
        folder=out/"logits"/name
        while not (folder/"done").exists():
            time.sleep(10)
        source=Path(items[name]["source"])
        pdf,=[p for p in source.parent.parent.glob("*.pdf") if not p.name.startswith(".")]
        tr=root/"atirat"/(name+".json")
        stamp=[source.stat().st_size,source.stat().st_mtime_ns]
        if read(folder/"source.json")[:3]!=[str(source.resolve()),*stamp] or digest(tr)!=row["transcript_sha256"]:
            raise ValueError(name)
        path=dest/(name+".npz")
        cache=Path(row["cache"])
        if digest(cache)!=row["sha256"]:
            raise ValueError(cache)
        with np.load(cache) as data:
            n=len(data["x"])
        if not path.exists():
            if pdf not in books:
                books[pdf]=book_tokens(pdf)
            words=read(tr)["words"]
            x,times=make_features(load_logits(folder),words,books[pdf],vocab,n)
            tmp=path.with_suffix(".tmp.npz")
            np.savez_compressed(tmp,x=x,times=times,total=len(words),schema=SCHEMA,stamp=stamp,
                                source=str(source),pdf=digest(pdf),tr=digest(tr))
            tmp.replace(path)
            print(name,len(times),len(words),flush=True)
        load_features(path,source,tr,pdf,n)


if __name__=="__main__":
    prepare(*map(Path,sys.argv[1:]))
