"""Train a sequence selector and a separate local cut boundary network."""
import sys,json
from pathlib import Path
import numpy as np
from tensorflow import keras
from audiobook_editor.benchmark import read
from audiobook_editor.take_groups import WIDTH,RADIUS,proposal,decode


def load(root,split):
    rows=read(root/(split+".json"))
    with np.load(root/(split+".npz")) as f:
        x,e=f["seq"],f["edges"]
    n=0
    examples=[]
    gaps={}
    for r in rows:
        k=len(r["labels"])
        if None not in r["labels"]:
            examples.append((r,x[n:n+k]))
        for i,(span,ref) in enumerate(zip(r["spans"],r["refs"])):
            if ref:
                key=(r["source"],*ref)
                if key not in gaps or r["length"]>gaps[key][0]:
                    gaps[key]=(r["length"],span,ref,e[n+i],r["book"],r["source"])
        n+=k
    assert n==len(x)==len(e)
    return examples,list(gaps.values())


def batch(rows,mean,std):
    xx=np.zeros((len(rows),10,len(mean)),dtype="float32")
    yy=np.zeros((*xx.shape[:2],1),dtype="float32")
    for i,(r,x) in enumerate(rows):
        xx[i,:len(x)]=(x-mean)/std
        yy[i,:len(x),0]=r["labels"]
    return xx,yy,np.array([[float(j<len(x)) for j in range(10)] for _,x in rows],dtype="float32")


def edge_batch(gaps):
    xx=[]
    yy=[]
    for _,span,ref,features,*_ in gaps:
        for i,(s,t) in enumerate(zip(span,ref)):
            pos=RADIUS+(1-2*i)*(round(t*10)-round(s*10))
            if 0<=pos<WIDTH:
                xx.append(features[i])
                yy.append(pos)
    return np.stack(xx),np.array(yy)


def fit(model,train,dev,loss,folder,name):
    model.compile(optimizer=keras.optimizers.Adam(.003),loss=loss)
    h=model.fit(*train[:2],sample_weight=train[2] if len(train)==3 else None,validation_data=dev,batch_size=64,epochs=40,verbose=0,
        callbacks=[keras.callbacks.EarlyStopping(patience=6,restore_best_weights=True)])
    model.save(folder/(name+".keras"))
    (folder/(name+".json")).write_text(json.dumps(h.history))
    print(name,len(h.epoch),min(h.history["val_loss"]),flush=True)


def evaluate(rows,scores,t):
    counts=dict(total=0,single=0,correct=0,unsafe=0,other=0,abstain=0)
    for (r,_),s in zip(rows,scores):
        labels=r["labels"]
        counts["total"]+=1
        counts["single"]+=labels.count(0)==1
        pick=proposal(s[:len(labels)],t)
        if pick is None:
            counts["abstain"]+=1
        elif any(v==0 and i!=pick for i,v in enumerate(labels)):
            counts["unsafe"]+=1
        elif labels[pick]==0:
            counts["correct"]+=1
        else:
            counts["other"]+=1
    return counts


def train(root):
    folder=root/"model"
    folder.mkdir()
    keras.utils.set_random_seed(184)
    rows,gaps=load(root,"train")
    dev,dg=load(root,"dev")
    values=np.concatenate([x for r,x in rows])
    mean=values.mean(0)
    std=values.std(0).clip(.001)
    tr=batch(rows,mean,std)
    val=batch(dev,mean,std)
    selector=keras.Sequential([keras.Input((10,len(mean))),
        keras.layers.Bidirectional(keras.layers.GRU(16,return_sequences=True)),
        keras.layers.Dense(1,activation="sigmoid")])
    fit(selector,tr,val,"binary_crossentropy",folder,"selector")
    scores=selector(val[0],training=False).numpy()[:,:,0]
    t=1.
    for i in range(80,100):
        m=evaluate(dev,scores,i/100)
        if not m["unsafe"] and not m["other"]:
            t=i/100
            break
    params=dict(radius=RADIUS,max_takes=10,mean=mean.tolist(),std=std.tolist(),threshold=t,dev=evaluate(dev,scores,t))
    print(t,params["dev"],flush=True)
    tr=edge_batch(gaps)
    val=edge_batch(dg)
    norm=keras.layers.Normalization(axis=-1)
    norm.adapt(tr[0])
    edge=keras.Sequential([keras.Input(tr[0].shape[1:]),norm,
        keras.layers.Conv1D(24,5,padding="same",activation="relu"),
        keras.layers.Conv1D(16,5,padding="same",dilation_rate=3,activation="relu"),
        keras.layers.Conv1D(12,5,padding="same",dilation_rate=6,activation="relu"),
        keras.layers.Conv1D(1,1),keras.layers.Flatten(),keras.layers.Softmax()])
    fit(edge,tr,val,"sparse_categorical_crossentropy",folder,"edges")
    params.update(train_edges=len(tr[0]),total_edges=2*len(gaps))
    (folder/"params.json").write_text(json.dumps(params,indent=2))
    test,tg=load(root,"test")
    selector=keras.models.load_model(folder/"selector.keras",compile=False)
    edge=keras.models.load_model(folder/"edges.keras",compile=False)
    ss=selector(batch(test,mean,std)[0],training=False).numpy()[:,:,0]
    result={}
    for book in sorted({r["book"] for r,_ in test}):
        for size in (2,3):
            idx=[i for i,(r,_) in enumerate(test) if r["book"]==book and min(3,len(r["labels"]))==size]
            result[book+str(size)]=evaluate([test[i] for i in idx],ss[idx],t)
    pred=edge(np.concatenate([g[3] for g in tg]),training=False).numpy().reshape(-1,2,WIDTH)
    details=[dict(book=book,source=source,span=s,ref=r,pred=decode(s,p))
             for (_,s,r,_,book,source),p in zip(tg,pred)]
    for key in ("span","pred"):
        errors=np.abs(np.array([r[key] for r in details])-np.array([r["ref"] for r in details]))
        result[key]=dict(count=len(errors),both=int((errors.max(1)<=.15).sum()),
            median=np.median(errors,axis=0).tolist(),within=(errors<=.15).sum(0).tolist())
    print(result)
    (root/"scores.json").write_text(json.dumps(result,indent=2))
    (root/"boundaries.json").write_text(json.dumps(details,indent=2))


if __name__=="__main__":
    train(Path(sys.argv[1]))
