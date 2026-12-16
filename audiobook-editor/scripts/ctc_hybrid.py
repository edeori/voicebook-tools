"""Exploratory comparison on previously seen controls, not a held-out estimate."""
from pathlib import Path
import numpy as np
import sys,shutil,json
from audiobook_editor.benchmark import read


def build(root,groups,out):
    from tensorflow import keras
    from train_ctc_edges import dataset,metrics,predict
    dest=out/"hybrid"
    model=dest/"model"
    model.mkdir(parents=True,exist_ok=True)
    old=keras.models.load_model(groups/"model/edges.keras",compile=False)
    new=keras.models.load_model(out/"model/edges.keras",compile=False)
    old.name="start_network"
    new.name="end_network"
    x=keras.Input(new.input_shape[1:])
    legacy=keras.ops.concatenate([x[:,:,:30],x[:,:,38:]],axis=-1)
    probs=keras.ops.where(x[:,0,39:40]>0,old(legacy),new(x))
    keras.Model(x,probs).save(model/"edges.keras")
    params=read(out/"model/params.json")
    params["hybrid"]="previous start / CTC end, exploratory"
    (model/"params.json").write_text(json.dumps(params,indent=2))
    shutil.copyfile(out/"model/selector.keras",model/"selector.keras")
    loaded=keras.models.load_model(model/"edges.keras",compile=False)
    stats={}
    for split in ("dev","test"):
        data=dataset(root,groups,out,split)
        rows=predict(loaded,data)
        previous=predict(old,[(n,s,r,np.concatenate([f[:,:,:30],f[:,:,38:]],axis=-1),b,k)
                              for n,s,r,f,b,k in data])
        fresh=predict(new,data)
        assert all(m["pred"]==[a["pred"][0],b["pred"][1]] for m,a,b in zip(rows,previous,fresh))
        stats[split]=dict(old=metrics(previous),new=metrics(fresh),hybrid=metrics(rows))
        print(split,stats[split],flush=True)
    (dest/"boundaries.json").write_text(json.dumps(rows,indent=2))
    (dest/"comparison.json").write_text(json.dumps(stats,indent=2))


if __name__=="__main__":
    build(*map(Path,sys.argv[1:]))
