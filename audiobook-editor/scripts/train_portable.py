"""Train production weights on all verified examples after threshold calibration."""
import json,sys
from pathlib import Path
import numpy as np
from tensorflow import keras
from audiobook_editor.benchmark import read
from audiobook_editor.pause_adapt import fit,calibrate
from audiobook_editor.portable import scores,sigmoid
from train_groups import batch


def train(index,out,base):
    out.mkdir(exist_ok=True,parents=True)
    records=read(index)
    data=[(r,read(Path(r["file"]))) for r in records]
    pauses=[p for r,d in data for p in d["pauses"]]
    takes=[(g,np.array(g["x"],np.float32)) for r,d in data for g in d["takes"]]
    print(len(records),len(pauses),len(takes),flush=True)
    keras.utils.set_random_seed(291)
    model=fit(pauses)
    x=np.asarray([(np.array(p["features"])-model["mean"])/model["scale"] for p in pauses],np.float32)
    y=np.array([p["label"] for p in pauses],np.float32)
    neural=keras.Sequential([keras.Input((x.shape[1],)),keras.layers.Dense(24,activation="relu"),
                              keras.layers.Dense(1,activation="sigmoid")])
    neural.compile(optimizer=keras.optimizers.Adam(.003),loss="binary_crossentropy")
    neural.fit(x,y,batch_size=128,epochs=15,verbose=0)
    neural.save(out/"pause.keras")
    a,b,c,d=neural.get_weights()
    np.testing.assert_allclose(sigmoid(np.maximum(0,x@a+b)@c+d),neural(x).numpy(),atol=2e-6)
    model["dense"]=[v.tolist() for v in neural.get_weights()]
    calibrate(pauses,model)
    print("pause",model["threshold"],flush=True)
    params=read(base/"params.json")
    selector=keras.models.load_model(base/"selector.keras",compile=False)
    selector.compile(optimizer=keras.optimizers.Adam(.00035),loss="binary_crossentropy")
    xx,yy,weight=batch(takes,np.array(params["mean"]),np.array(params["std"]))
    selector.fit(xx,yy,sample_weight=weight,epochs=10,batch_size=64,verbose=0)
    selector.save(out/"selector.keras")
    weights=selector.get_weights()
    np.testing.assert_allclose(scores(xx,weights),selector(xx).numpy()[:,:,0],atol=1e-5)
    params={k:params[k] for k in ("mean","std","threshold")}
    params.update(weights=[v.tolist() for v in weights],threshold=max(.90,params["threshold"]))
    model.update(format="voicebook-1",selector=params,sources=len(records),groups=len(takes))
    (out/"params.json").write_text(json.dumps({k:v for k,v in params.items() if k!="weights"}))
    (out/"model.json").write_text(json.dumps(model,allow_nan=False))
    print("exported",out,flush=True)


if __name__=="__main__":
    train(*map(Path,sys.argv[1:]))
