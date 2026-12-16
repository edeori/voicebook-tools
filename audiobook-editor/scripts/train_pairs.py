"""Fit four take outcomes. Select all settings before loading test examples."""
import sys,json
from pathlib import Path
import numpy as np
from tensorflow import keras
from audiobook_editor.benchmark import read
from audiobook_editor.take_pairs import decide


def load(folder,split):
    rows=read(folder/(split+".json"))
    mask=[i for i,r in enumerate(rows) if None not in r["labels"]]
    return (np.load(folder/(split+".npy"))[mask],
            np.array([rows[i]["labels"] for i in mask]),[rows[i] for i in mask])


def measure(y,p,t):
    choices=[decide(s,t) for s in p]
    right=sum(int(k is not None and r[k]==1 and r[1-k]==0) for r,k in zip(y,choices))
    wrong=sum(int(k is not None and r[k]==0) for r,k in zip(y,choices))
    double=sum(int(k is not None and r.sum()==2) for r,k in zip(y,choices))
    return dict(pairs=len(y),single=int((y.sum(1)==1).sum()),correct=right,unsafe=wrong,both_deleted=double)


def train(folder):
    x,y,_=load(folder,"train")
    dx,dy,_=load(folder,"dev")
    keras.utils.set_random_seed(291)
    norm=keras.layers.Normalization(axis=-1)
    norm.adapt(x)
    model=keras.Sequential([keras.Input(shape=x.shape[1:]),norm,keras.layers.Dense(24,activation="relu"),
        keras.layers.Flatten(),keras.layers.Dropout(.2),keras.layers.Dense(24,activation="relu"),
        keras.layers.Dense(2,activation="sigmoid")])
    model.compile(optimizer=keras.optimizers.Adam(.003),loss="binary_crossentropy")
    history=model.fit(x,y.astype("float32"),batch_size=64,epochs=60,verbose=0,
        validation_data=(dx,dy.astype("float32")),callbacks=[
        keras.callbacks.EarlyStopping(patience=7,restore_best_weights=True)])
    dp=model(dx,training=False).numpy()
    threshold=next((k/100 for k in range(80,100)
                    if measure(dy,dp,k/100)["unsafe"]==measure(dy,dp,k/100)["both_deleted"]==0),1.)
    dest=folder/"model"
    dest.mkdir()
    model.save(dest/"pairs.keras")
    params=dict(threshold=threshold,epochs=history.history,train_count=len(y),dev=measure(dy,dp,threshold))
    (dest/"params.json").write_text(json.dumps(params,indent=2))
    print(threshold,len(history.epoch),params["dev"])
    test,labels,rows=load(folder,"test")
    pred=keras.models.load_model(dest/"pairs.keras",compile=False)(test,training=False).numpy()
    result={}
    for book in sorted({r["book"] for r in rows}):
        idx=[i for i,r in enumerate(rows) if r["book"]==book]
        result[book]=measure(labels[idx],pred[idx],threshold)
        print(book,result[book])
    (folder/"scores.json").write_text(json.dumps(result,indent=2))
    for row,s in zip(rows,pred):
        row.update(scores=s.tolist(),suggested=decide(s,threshold))
    (folder/"review.json").write_text(json.dumps(rows,indent=2,ensure_ascii=False))


if __name__=="__main__":
    train(Path(sys.argv[1]))
