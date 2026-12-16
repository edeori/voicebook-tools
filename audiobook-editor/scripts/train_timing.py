"""Fit signed pause and take networks without changing the shipped model."""
import json,sys,shutil
from pathlib import Path
import numpy as np
from tensorflow import keras
from audiobook_editor.benchmark import read
from audiobook_editor.pause_adapt import predict
from audiobook_editor.timing import forward,decide
from audiobook_editor.portable import scores
from audiobook_editor.take_groups import prefer_last
from timing_data import progress
from train_groups import batch


def metrics(y,p):
    target=np.sign(y)*(abs(y)>=.08)
    action=np.sign(p)*(abs(p)>=.07999)
    hit=(action==target)&(target!=0)
    error=abs(y-p)
    changed=target!=0
    return dict(n=len(y),manual=int(changed.sum()),actions=int((action!=0).sum()),
                hit=int(hit.sum()),extra=int(((action!=0)&~hit).sum()),
                short=int((target<0).sum()),long=int((target>0).sum()),
                shortened=int((hit&(target<0)).sum()),extended=int((hit&(target>0)).sum()),
                close=int((hit&(error<=.15)).sum()),error_s=round(float(error.sum()),3),
                changed_ms=round(float(1000*error[changed].mean()),2) if changed.any() else None)


def selection(takes,model):
    xx,yy,_=batch(takes,np.array(model["mean"]),np.array(model["std"]))
    sc=scores(xx,model["weights"])
    total=correct=unsafe=0
    for (r,_),s in zip(takes,sc):
        labels=r["labels"]
        eligible=labels.count(0)==1
        total+=int(eligible)
        if r["length"]<3:
            continue
        pick=prefer_last(s[:len(labels)],model["threshold"])
        if pick==len(labels)-1:
            if eligible and labels[pick]==0:
                correct+=1
            else:
                unsafe+=1
    return dict(n=len(takes),single=total,right=correct,unsafe=unsafe)


def train(root):
    progress(root,46,"Adatok felosztása","Tanítás, finomhangolás és kontroll")
    records=read(root/"index.json")
    data=[read(root/"files"/r["file"]) for r in records]
    rows=[row for d in data for row in d["rows"]]
    raw=np.concatenate([np.load(root/"context"/(r["file"]+".npy")) for r in records])
    delta=np.array([r["delta"] for r in rows])
    safe=np.array([r["safe"] for r in rows])
    lengths=np.array([r["end"]-r["start"] for r in rows])
    y=np.where(delta<=-.08,1,np.where(delta>=.08,2,0))
    targets=np.c_[np.clip(lengths+delta,.25,1.8),np.clip(delta,.08,.45)].astype("float32")
    def mask(key,value):
        return np.repeat([r[key]==value for r in records],[r["n"] for r in records])
    tr,dev,test=[mask("split",s) for s in ("train","dev","test")]
    assert (tr.astype(int)+dev+test==1).all()
    books=sorted({r["book"] for r in records})
    scopes={"all":np.ones(len(rows),bool),"dev":dev,"test":test}
    scopes.update({b:test&mask("book",b) for b in books})
    takes=[(t,np.asarray(t["x"],np.float32)) for d in data for t in d["takes"]]
    group_masks={key:np.repeat([key=="all" or r["split"]==key or
        (r["split"]=="test" and r["book"]==key) for r in records],[r["takes"] for r in records])
                 for key in [*scopes,"train"]}
    summary={}
    def report(name,model,actions):
        summary[name]={}
        for key,ix in scopes.items():
            subset=[t for t,ok in zip(takes,group_masks[key]) if ok]
            summary[name][key]=dict(timing=metrics(delta[ix],actions[ix]),takes=selection(subset,model["selector"]))
        print(name,summary[name]["test"],flush=True)
        (root/"metrics.json").write_text(json.dumps(summary,indent=2))
    for name in ("Model-3","Model-4"):
        progress(root,48 if name=="Model-3" else 51,"Kiinduló mérés",name+" · szünetek és ismétlések")
        model=read(root/name/"model.json")
        old=np.array([a-b-.005 if p>=model["threshold"] and b-a>=.08 else 0
                      for p,a,b in (predict(r,model) for r in rows)])
        report(name,model,old*safe)
    parent=root/"Model-3"
    trials=[("Model-5a",521,1.),("Model-5b",631,5.),("Model-5c",741,5.),("Model-5d",853,18.)]
    for j,(name,seed,weight) in enumerate(trials):
        context=j>=2
        x=(raw if context else raw[:,:14]).astype("float32")
        mean=x[tr].mean(0)
        scale=x[tr].std(0).clip(.001)
        z=(x-mean)/scale
        keras.utils.set_random_seed(seed)
        out=root/name
        if (out/"model.json").exists():
            stored=read(out/"model.json")
            params=stored["timing"]
            prob,amount=forward(x,params)
            report(name,stored,decide(lengths,prob,amount,params["short"],params["long"])*safe)
            continue
        out.mkdir(exist_ok=True)
        model=read(parent/"model.json")
        def update(epoch,logs):
            progress(root,52+j*8+epoch*.25,name+" · szünetek",f"Tanítás · {epoch+1}/28 kör",
                     f"Ellenőrzési veszteség · {logs['val_loss']:.4f}")
        inp=keras.Input((x.shape[1],))
        h=keras.layers.Dense(40,activation="relu")(inp)
        h=keras.layers.Dense(24,activation="relu")(h)
        net=keras.Model(inp,[keras.layers.Dense(3,activation="softmax")(h),keras.layers.Dense(2)(h)])
        net.compile(optimizer=keras.optimizers.Adam(.003),
                    loss=["sparse_categorical_crossentropy","mae"],loss_weights=[1.,2.])
        def sample(ix):
            return z[ix],[y[ix],targets[ix]],[np.where(y[ix]==2,weight,1.),(y[ix]!=0).astype(float)]
        args=sample(tr)
        net.fit(*args[:2],sample_weight=args[2],validation_data=sample(dev),epochs=28,batch_size=128,
                callbacks=[keras.callbacks.LambdaCallback(on_epoch_end=update),
                           keras.callbacks.EarlyStopping(patience=5,restore_best_weights=True)],verbose=0)
        net.save(out/"timing.keras")
        params=dict(context=context,weights=[v.tolist() for v in net.get_weights()],mean=mean.tolist(),scale=scale.tolist())
        prob,amount=forward(x,params)
        for a,b in zip(net(z,training=False),[prob,amount]):
            np.testing.assert_allclose(a.numpy(),b,atol=2e-5)
        def risk(short,long):
            pred=decide(lengths[dev],prob[dev],amount[dev],short,long)*safe[dev]
            error=abs(pred-delta[dev])
            false=(np.sign(pred)!=np.sign(delta[dev]))|(abs(delta[dev])<.08)
            return float(error.sum()+.35*abs(pred[false]).sum())
        trial=[(risk(a,b),a,b) for a in (.5,.6,.7,.8,.9,.95,.99) for b in (.5,.6,.75,.9,.99)]
        _,short,long=min(trial)
        if context:
            short=max(short,.94)
            if j==3:
                long=.65
        params.update(short=short,long=long)
        model.update(timing=params,version=name,sources=sum(r["split"]=="train" for r in records))
        progress(root,59+j*8,name+" · ismétlések","A megtartott felmondások ellenőrzése")
        if j==1:
            selector=keras.models.load_model(parent/"selector.keras",compile=False)
            selector.compile(optimizer=keras.optimizers.Adam(.00015),loss="binary_crossentropy")
            par=model["selector"]
            xg,yg,wg=batch([t for t,ok in zip(takes,group_masks["train"]) if ok],
                           np.array(par["mean"]),np.array(par["std"]))
            selector.fit(xg,yg,sample_weight=wg*np.where(yg[:,:,0]==0,1.8,1.),epochs=5,verbose=0)
            selector.save(out/"selector.keras")
            par["weights"]=[w.tolist() for w in selector.get_weights()]
        else:
            shutil.copyfile(parent/"selector.keras",out/"selector.keras")
        (out/"model.json").write_text(json.dumps(model,allow_nan=False))
        report(name,model,decide(lengths,prob,amount,short,long)*safe)
    # Select a cautious configuration using the development recordings only.
    options=[]
    for source in ("Model-5a","Model-5b","Model-5c"):
        par=read(root/source/"model.json")["timing"]
        prob,amount=forward(raw[:,:len(par["mean"])],par)
        for threshold in (.86,.88,.90,.92,.94,.96):
            actions=decide(lengths,prob,amount,threshold,.90)*safe
            result=metrics(delta[dev],actions[dev])
            if result["actions"] and result["extra"]<=.02*result["actions"]:
                options.append((result["error_s"],source,threshold,actions))
    if options:
        _,source,threshold,actions=min(options,key=lambda o:o[0])
        out=root/"Model-5e"
        out.mkdir(exist_ok=True)
        model=read(parent/"model.json")
        model.update(version=out.name,timing=read(root/source/"model.json")["timing"],
                     calibrated_from=source,sources=sum(r["split"]=="train" for r in records))
        model["timing"].update(short=threshold,long=.90)
        for src,filename in [(parent,"selector.keras"),(root/source,"timing.keras")]:
            shutil.copyfile(src/filename,out/filename)
        (out/"model.json").write_text(json.dumps(model,allow_nan=False))
        report(out.name,model,actions)
    progress(root,87,"Hálózatok elkészültek","Következik a Studio One visszamérés")


if __name__=="__main__":
    train(Path(sys.argv[1]))
