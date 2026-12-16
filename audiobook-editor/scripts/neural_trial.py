"""Tune decoding only on dev, then export unseen files without reading test labels."""
import json,sys
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np
import soundfile as sf
import tensorflow as tf
from audiobook_editor.arrangement import auto_cut
from audiobook_editor.neural import decode, HZ, protected_cuts
from audiobook_editor.audio_io import probe
from audiobook_editor.reporting import build_analysis
from score_song import compare,score,excerpts
from trial_report import verify


def read(path):
    return json.loads(path.read_text())


def trial(d,out,previous=None,mode="strict"):
    data_dir=(previous or out)/'data'
    review={}
    splits=read(out/"split.json")
    items={Path(i["source"]).stem:i for i in read(d/"manifest.json")}
    network=tf.keras.models.load_model(out/"editor.keras",compile=False)
    def predict(stem):
        with np.load(data_dir/(stem+".npz")) as f:
            x=f["x"]
        return tf.sigmoid(network(x[None],training=False))[0].numpy(),x
    def settings():
        grid=[(t,floor) for t in (.65,.75,.85,.9,.95,.98,.995) for floor in (.45,.65,.8) if t>=floor]
        costs={k:np.zeros(3) for k in grid}
        for stem,group in splits.items():
            if group!="dev":
                continue
            p,x=predict(stem)
            with np.load(data_dir/(stem+".npz")) as data:
                y=data["y"]
            with sf.SoundFile(items[stem]["source"]) as audio:
                for t,floor in grid:
                    spans=decode(audio,p,t,floor)
                    if previous:
                        spans,_=protected_cuts(spans,x,p,mode)
                    mask=np.zeros(len(y),bool)
                    for a,b in spans:
                        mask[round(a*HZ):round(b*HZ)]=True
                    bad=mask & (y[:,3]>0) & (y[:,0]==0)
                    costs[t,floor]+=np.array([np.sum(~mask & (y[:,0]>0)),bad.sum(),np.sum(bad & (x[:,7]>0))])/HZ
        best=min(grid,key=lambda k:costs[k]@([1,5,50] if previous else [1,2,6]))
        print("dev",best,costs[best],flush=True)
        (out/"decode.json").write_text(json.dumps(dict(mode=mode,protect=bool(previous),threshold=best[0],floor=best[1],
            dev_trials=[[*k,*v] for k,v in costs.items()]),indent=2))
        return best
    params=settings()
    original=read(previous/"split.json") if previous else splits
    groups={"Hideg-1-3":[s for s,g in original.items() if g=="pilot"]}
    for s,g in splits.items():
        if g=="test":
            groups[items[s]["book"]+"-kontroll"]=[s]
    results={}
    for name,stems in groups.items():
        with TemporaryDirectory() as tmp:
            files=[]
            for stem in stems:
                path=Path(items[stem]["source"])
                prob,x=predict(stem)
                with sf.SoundFile(path) as audio:
                    cuts=decode(audio,prob,*params)
                if previous:
                    cuts,review[stem]=protected_cuts(cuts,x,prob,mode)
                doc=build_analysis(path,probe(path),read(d/"atirat"/(stem+".json")),[])
                doc["retake_groups"]=[dict(id=f"tf{i}",suggested_cut=[[a,b]]) for i,(a,b) in enumerate(cuts)]
                file=Path(tmp)/(stem+".json")
                file.write_text(json.dumps(doc))
                files.append(file)
            pdf,=[p for p in path.parent.parent.glob("*.pdf") if not p.name.startswith(".")]
            song=out/(name+".song")
            doc=auto_cut(files,song,manuscript=pdf)
            rows=[compare(items[s],song) for s in stems]
            print(name,score(rows),doc["warnings"],doc["markers"],flush=True)
            results[name]=dict(rows=rows,score=score(rows),warnings=doc["warnings"])
            (out/"metrics.json").write_text(json.dumps(results,indent=2))
    if previous:
        (out/"review.json").write_text(json.dumps(review,indent=2,ensure_ascii=False))
    print(verify(out/"Hideg-1-3.song"))
    excerpts([items[s] for s in groups["Hideg-1-3"]],out/"Hideg-1-3.song",
             [(0,75,120),(1,0,65),(2,0,45),(1,3000,3060),(2,3900,3960),(1,2473,2503),(2,2742,2771)],
             out/"AB-reszletek.song")


if __name__=="__main__":
    trial(*map(Path,sys.argv[1:4]),mode=sys.argv[4] if len(sys.argv)>4 else "strict")
