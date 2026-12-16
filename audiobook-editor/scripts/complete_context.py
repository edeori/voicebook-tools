from pathlib import Path
import sys
import numpy as np
from timing_data import progress,read,candidates
from audiobook_editor.timing import inputs


def collect(root):
    folder=root/"context"
    folder.mkdir(exist_ok=True)
    records=read(root/"index.json")
    for i,r in enumerate(records):
        dest=folder/(r["file"]+".npy")
        if dest.exists():
            continue
        progress(root,30+15*i/len(records),"Második kör · hangkörnyezet",f"{i+1}/68 · "+Path(r["source"]).name)
        data=read(root/"files"/r["file"])
        raw=candidates(Path(r["source"]),read(Path(data["tr"]))["words"])
        features=inputs(raw,True)
        indices={(p["start"],p["end"]):j for j,p in enumerate(raw)}
        subset=[indices[p["start"],p["end"]] for p in data["rows"]]
        np.save(dest,features[subset])
        print(i+1,flush=True)
    progress(root,45,"Hangkörnyezet feldolgozva","Jöhet a második tanítási kör")


if __name__=="__main__":
    collect(Path(sys.argv[1]))
