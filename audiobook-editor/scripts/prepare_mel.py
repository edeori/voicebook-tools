import sys
from pathlib import Path
import numpy as np
from audiobook_editor.mel import cached
from audiobook_editor.benchmark import read

def prepare(root,cache,folder):
    for i,item in enumerate(read(root/"manifest.json"),1):
        p=Path(item["source"])
        with np.load(cache/(p.stem+".npz")) as f:
            mel=cached(p,len(f["x"]),folder)
        print(i,p.stem,mel.shape,flush=True)

if __name__=="__main__":
    prepare(*map(Path,sys.argv[1:]))
