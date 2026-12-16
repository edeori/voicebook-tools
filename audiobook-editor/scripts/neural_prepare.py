from pathlib import Path
import sys,json,hashlib
import numpy as np
from audiobook_editor.neural import features,targets
from audiobook_editor.manuscript import book_tokens


def prepare(d,out):
    items=json.loads((d/"manifest.json").read_text())
    folder=out/"data"
    folder.mkdir(exist_ok=True,parents=True)
    books={}
    for k,i in enumerate(items):
        source=Path(i["source"])
        dest=folder/(source.stem+".npz")
        if dest.exists():
            continue
        song=Path(i["song"])
        if i["book"] not in books:
            pdf,=[p for p in song.parent.parent.glob("*.pdf") if not p.name.startswith(".")]
            books[i["book"]]=book_tokens(pdf)
        labels=json.loads(Path(i["labels"]).read_text())
        checks=labels["checks"]
        assert hashlib.sha256(song.read_bytes()).hexdigest()==checks["song_sha256"]
        assert Path(checks["source"]).samefile(source)
        assert labels["stamp"][:2]==[source.stat().st_size,source.stat().st_mtime_ns]
        tr=json.loads((d/"atirat"/(source.stem+".json")).read_text())
        assert Path(tr["source"]).samefile(source) and abs(tr["duration"]-i["seconds"])<.01
        x=features(source,tr["words"],books[i["book"]])
        y=targets(len(x),checks)
        tmp=dest.with_suffix(".tmp.npz")
        np.savez_compressed(tmp,x=x,y=y)
        tmp.replace(dest)
        print(k+1,source.stem,len(x),round(float(y[:,3].mean()),3),flush=True)


if __name__=="__main__":
    prepare(*map(Path,sys.argv[1:3]))
