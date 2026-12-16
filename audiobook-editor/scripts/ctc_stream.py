"""Resumable local logits for full recordings. No human edit data."""
from pathlib import Path
import sys,time,json
import numpy as np
import soundfile as sf
import soxr
from audiobook_editor.forced_alignment import HungarianCTC,SHA256
from audiobook_editor.benchmark import read,digest


def stream(source,model,dest):
    dest.mkdir(parents=True,exist_ok=True)
    tag=dest/"source.json"
    stamp=[str(source.resolve()),source.stat().st_size,source.stat().st_mtime_ns,SHA256,14]
    if tag.exists() and read(tag)!=stamp:
        raise ValueError(f"Stale cache: {source}")
    tag.write_text(json.dumps(stamp))
    with sf.SoundFile(source) as audio:
        rate=audio.samplerate
        n=len(audio)
        for t in range(0,(n+rate-1)//rate,14):
            path=dest/f"{t:06}.npy"
            if path.exists():
                continue
            start=max(0,t-1)
            audio.seek(start*rate)
            x=audio.read((t+15-start)*rate,always_2d=True,dtype="float32").mean(1)
            x=soxr.resample(x,rate,16000)
            x=np.pad(x,(0,400))
            y=((x-x.mean())/np.sqrt(x.var()+1e-7))[None].astype("float32")
            logits=model.session.run(None,{"input_values":y})[0][0]
            offset=(t-start)*50
            chunk=logits[offset:offset+min(700,int(np.ceil((n/rate-t)*50)))]
            if not np.isfinite(chunk).all() or len(chunk)==0:
                raise ValueError(path)
            tmp=path.with_suffix(".tmp.npy")
            np.save(tmp,chunk.astype("float16"))
            tmp.replace(path)
            if t%280==0:
                print(source.stem,t,round(time.monotonic()-BEGIN,1),flush=True)
    (dest/"done").touch()


def run(root,groups,model_dir,out):
    model=HungarianCTC(model_dir)
    items={Path(i["source"]).stem:i for i in read(root/"manifest.json")}
    records=read(groups/"dataset.json")["recordings"]
    for row in sorted(records,key=lambda r:("dev","train","test").index(r["split"])):
        name=row["id"]
        item=items[name]
        if row["split"]!=item["split"] or row["transcript_sha256"]!=digest(root/"atirat"/(name+".json")):
            raise ValueError(name)
        stream(Path(item["source"]),model,out/"logits"/name)


if __name__=="__main__":
    BEGIN=time.monotonic()
    run(*map(Path,sys.argv[1:]))
