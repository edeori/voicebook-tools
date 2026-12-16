"""Use the existing verified Studio One targets and a new 10 Hz CTC input branch."""
from pathlib import Path
import json,sys,shutil,time
import numpy as np
from audiobook_editor.benchmark import read,digest
from audiobook_editor.ctc_features import SCHEMA, NAMES,load_features
from audiobook_editor.take_groups import windows,decode,WIDTH


def wait_for(names,out):
    for name in names:
        while not (out/"features"/(name+".npz")).exists():
            time.sleep(15)


def dataset(root,groups,out,split):
    items={Path(x["source"]).stem:x for x in read(root/"manifest.json")}
    rows=read(groups/(split+".json"))
    seen={}
    data=[]
    for r in rows:
        name=r["source"]
        if name not in seen:
            item=items[name]
            if item["split"]!=split:
                raise ValueError(name)
            seen[name]={}
        for span,ref in zip(r["spans"],r["refs"]):
            if ref:
                key=tuple(ref)
                if key not in seen[name] or seen[name][key][0]<r["length"]:
                    seen[name][key]=(r["length"],span,r["book"])
    index={r["id"]:r for r in read(groups/"dataset.json")["recordings"]}
    for name,gaps in seen.items():
        if not gaps:
            continue
        row=index[name]
        item=items[name]
        src=Path(item["source"])
        pdf,=[p for p in src.parent.parent.glob("*.pdf") if not p.name.startswith(".")]
        cache=Path(row["cache"])
        if digest(cache)!=row["sha256"] or digest(Path(item["song"]))!=row["song_sha256"]:
            raise ValueError(f"Stale training source: {name}")
        with np.load(cache) as f:
            x=f["x"]
        y=load_features(out/"features"/(name+".npz"),src,root/"atirat"/(name+".json"),pdf,len(x))
        combined=np.concatenate([x,y],axis=1)
        for ref,(length,span,book) in gaps.items():
            data.append((length,span,list(ref),windows(span,combined),book,name))
    return data


def predict(model,gaps):
    inputs=np.concatenate([g[3] for g in gaps])
    pred=model(inputs,training=False).numpy().reshape(-1,2,WIDTH)
    return [dict(book=book,source=name,span=s,ref=r,pred=decode(s,p))
            for (_,s,r,_,book,name),p in zip(gaps,pred)]


def metrics(rows):
    errors=np.abs(np.array([r["pred"] for r in rows])-np.array([r["ref"] for r in rows]))
    return dict(count=len(rows),both=int((errors.max(1)<=.15).sum()),
                median=np.median(errors,axis=0).tolist(),within=(errors<=.15).sum(0).tolist(),
                over_one=int((errors.max(1)>1).sum()),invalid=sum(r["pred"][0]>=r["pred"][1] for r in rows))


def train(root,groups,out):
    records=read(groups/"dataset.json")["recordings"]
    wait_for([r["id"] for r in records if r["split"]!="test"],out)
    from tensorflow import keras
    from train_groups import edge_batch,fit
    folder=out/"model"
    folder.mkdir(exist_ok=True)
    if not (folder/"params.json").exists():
        tr_rows=dataset(root,groups,out,"train")
        dev_rows=dataset(root,groups,out,"dev")
        tr=edge_batch(tr_rows)
        val=edge_batch(dev_rows)
        params=read(groups/"model/params.json")
        if len(tr[0])!=params["train_edges"]:
            raise ValueError("Different training labels")
        print("train",tr[0].shape,"dev",val[0].shape,flush=True)
        results=[]
        for seed in [184,291,504]:
            path=out/str(seed)
            path.mkdir(exist_ok=True)
            keras.utils.set_random_seed(seed)
            norm=keras.layers.Normalization(axis=-1)
            norm.adapt(tr[0])
            edge=keras.Sequential([keras.Input(tr[0].shape[1:]),norm,
                keras.layers.Conv1D(24,5,padding="same",activation="relu"),
                keras.layers.Conv1D(16,5,padding="same",dilation_rate=3,activation="relu"),
                keras.layers.Conv1D(12,5,padding="same",dilation_rate=6,activation="relu"),
                keras.layers.Conv1D(1,1),keras.layers.Flatten(),keras.layers.Softmax()])
            fit(edge,tr,val,"sparse_categorical_crossentropy",path,"edges")
            stats=metrics(predict(edge,dev_rows))
            results.append(dict(seed=seed,**stats))
            print(seed,stats,flush=True)
        best=max(results,key=lambda s:(s["both"],-s["invalid"],-s["over_one"],-sum(s["median"])))
        shutil.copyfile(out/str(best["seed"])/"edges.keras",folder/"edges.keras")
        shutil.copyfile(groups/"model/selector.keras",folder/"selector.keras")
        params.update(ctc_schema=SCHEMA,ctc_names=NAMES,ctc_validation=results,selected=best["seed"])
        (folder/"params.json").write_text(json.dumps(params,indent=2))
    wait_for([r["id"] for r in records if r["split"]=="test"],out)
    model=keras.models.load_model(folder/"edges.keras",compile=False)
    test=dataset(root,groups,out,"test")
    rows=predict(model,test)
    old=read(groups/"boundaries.json")
    assert [(r["source"],r["span"],r["ref"]) for r in old]==[(r["source"],r["span"],r["ref"]) for r in rows]
    stats=dict(old=metrics(old),new=metrics(rows))
    print(stats,flush=True)
    (out/"scores.json").write_text(json.dumps(stats,indent=2))
    (out/"boundaries.json").write_text(json.dumps(rows,indent=2))


if __name__=="__main__":
    train(*map(Path,sys.argv[1:]))
