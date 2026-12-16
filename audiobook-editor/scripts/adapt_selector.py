"""Rehearse known repeats alongside verified retained repetitions from the new book."""
from pathlib import Path
import numpy as np
from tensorflow import keras
import sys,json
from audiobook_editor.benchmark import read,digest
from audiobook_editor.take_groups import sequence,prefer_last
from audiobook_editor.take_pairs import label
from train_groups import load,batch


def new_rows(root,split):
    result=[]
    for item in read(root/"Hoseg-proba.manifest.json"):
        if item["split"]!=split:
            continue
        name=Path(item["source"]).stem
        checks=read(Path(item["labels"]))["checks"]
        assert checks["song_sha256"]==digest(Path(item["song"]))
        with np.load(root/"features"/(name+".audio.npz")) as data:
            x=data["x"]
        for g in read(root/"analysis"/(name+".json"))["decision_log"]["group_review"]["groups"]:
            labels=[label(s,checks) for s in g["spans"]]
            # Do not use any suspected cut or rerecorded replacement as a deletion target.
            if all(y==0 for y in labels):
                result.append((dict(g,labels=labels),sequence(g,x)))
    return result


def measure(model,rows,params):
    data=batch(rows,np.array(params["mean"]),np.array(params["std"]))
    scores=model(data[0],training=False).numpy()[:,:,0]
    stats=dict(groups=len(rows),right=0,unsafe=0,other=0)
    for (r,_),s in zip(rows,scores):
        y=r["labels"]
        from audiobook_editor.take_groups import proposal
        pick=(prefer_last if r["length"]>=3 else proposal)(s[:len(y)],params["threshold"])
        if pick is None:
            continue
        if any(k!=pick and v==0 for k,v in enumerate(y)):
            stats["unsafe"]+=1
        elif y[pick]==0:
            stats["right"]+=1
        else:
            stats["other"]+=1
    return stats


def adapt(root,groups,hybrid):
    keras.utils.set_random_seed(291)
    dest=root/"selector"
    dest.mkdir(exist_ok=True)
    params=read(hybrid/"params.json")
    original=keras.models.load_model(hybrid/"selector.keras",compile=False)
    model=keras.models.load_model(hybrid/"selector.keras",compile=False)
    model.compile(optimizer=keras.optimizers.Adam(.0004),loss="binary_crossentropy")
    added=new_rows(root,"train")
    train=load(groups,"train")[0]+added
    dev=load(groups,"dev")[0]+new_rows(root,"dev")
    def samples(rows):
        return batch(rows,np.array(params["mean"]),np.array(params["std"]))
    x,y,weight=samples(train)
    history=model.fit(x,y,sample_weight=weight,validation_data=samples(dev),
        epochs=15,batch_size=64,verbose=0,callbacks=[keras.callbacks.EarlyStopping(patience=4,restore_best_weights=True)])
    model.save(dest/"selector.keras")
    params.update(added_negatives=len(added),epochs=history.history)
    (dest/"params.json").write_text(json.dumps(params,indent=2))
    stats={}
    for name,rows in [("dev",dev),("previous",load(groups,"test")[0]),("new",new_rows(root,"test"))]:
        stats[name]=[measure(m,rows,params) for m in (original,model)]
    print(stats)
    (dest/"scores.json").write_text(json.dumps(stats,indent=2))


if __name__=="__main__":
    adapt(*map(Path,sys.argv[1:]))
