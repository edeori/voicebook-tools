"""Create model predictions once per recording, before reading any edited session."""
from pathlib import Path
import time,sys,subprocess
import numpy as np
from audiobook_editor.benchmark import read,digest
from audiobook_editor.ctc_features import SCHEMA,make_features,load_logits
from audiobook_editor.manuscript import book_tokens
from audiobook_editor.neural import features
from audiobook_editor.arrangement import auto_cut


def run(root,pdf,strict,fusion,groups,forced):
    records=read(root/"manifest.json")
    book=book_tokens(pdf)
    vocab=read(forced/"vocab.json")
    cache=root/"features"
    cache.mkdir(exist_ok=True)
    paths=[]
    for k,item in enumerate(records,1):
        src=Path(item["source"])
        tr=root/"atirat"/(src.stem+".json")
        folder=root/"logits"/src.stem
        analysis=root/"analysis"/(src.stem+".json")
        paths.append(analysis)
        while not (tr.exists() and (folder/"done").exists()):
            time.sleep(10)
        if item["stamp"]!=[src.stat().st_size,src.stat().st_mtime_ns]:
            raise ValueError(f"Changed audio {src}")
        if not analysis.exists():
            words=read(tr)["words"]
            x=features(src,words,book)
            ctc,times=make_features(load_logits(folder),words,book,vocab,len(x))
            np.savez_compressed(cache/(src.stem+".npz"),x=ctc,times=times,total=len(words),
                schema=SCHEMA,stamp=item["stamp"],source=str(src),tr=digest(tr),pdf=digest(pdf))
            np.savez_compressed(cache/(src.stem+".audio.npz"),x=x)
            print(k,len(words),len(times),x[0,23],flush=True)
            dest=root/"egyenkent"/(src.stem+".song")
            subprocess.run([sys.executable,Path(__file__).with_name("neural_cut.py"),src,
                "--model-dir",strict,"--v2-model",fusion,"--group-model",groups,
                "--coverage-guard","--forced-model",forced,"--ctc-cache",cache,
                "--transcript-dir",root/"atirat","--book",pdf,"--trial-analysis",root/"analysis",
                "--out",dest],check=True)
        if k in (3,len(records)):
            target=root/("Hoseg-pilot.song" if k==3 else "Hoseg-proba.song")
            if not target.exists():
                edl=auto_cut(paths,target,manuscript=pdf)
                print(target,edl["warnings"],flush=True)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
