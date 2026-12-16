"""Reproducible frame benchmark. No changes to the active editor."""
import sys,json,time,resource
from pathlib import Path
import numpy as np
from audiobook_editor.mel import cached,combine,BANDS,HOPS,SCHEMA
from audiobook_editor.benchmark import read,digest
import tensorflow as tf
from audiobook_editor.benchmark import dataset,windows,metrics,select_threshold,NAMES
from audiobook_editor.training import fit_arrays

tf.config.threading.set_intra_op_parallelism_threads(4)
tf.config.threading.set_inter_op_parallelism_threads(1)
K=tf.keras


def lr_logits(model,x):
    return ((x-model["mean"])/model["scale"]) @ model["coefficients"] + model["intercept"]


def verified(records,logits):
    truth=np.concatenate([y for _,x,y in records])
    mask=truth[:,3]>0
    return (truth[mask,0]>0,np.concatenate(logits)[mask],
            np.concatenate([x[:,7] for _,x,y in records])[mask]>0)


def train_nn(kind,train,dev,folder):
    K.utils.set_random_seed(145)
    data=np.concatenate([x[y[:,3]>0,:len(NAMES)] for _,x,y in train])
    inp=K.Input((320,len(NAMES)))
    z=K.layers.Normalization(mean=data.mean(0),variance=data.var(0)+.001)(inp)
    z=K.layers.Dense(32,activation="relu",kernel_regularizer=K.regularizers.l2(.0001))(z)
    z=K.layers.Dropout(.15)(z)
    inputs=inp
    if kind=="fusion":
        mel=K.Input((320*HOPS,BANDS),name="mel")
        # dB floors and peaks are fixed for the FFT in mel.extract.
        h=K.layers.Rescaling(1/35,offset=1)(mel)
        h=K.layers.Conv1D(16,5,padding="same",activation="relu")(h)
        h=K.layers.Conv1D(12,5,strides=HOPS,activation="relu")(h)
        h=K.layers.LayerNormalization()(h)
        h=K.layers.SpatialDropout1D(.12)(h)
        z=K.layers.Concatenate()([z,h])
        inputs=[inp,mel]
    if kind in ("bigru","fusion"):
        z=K.layers.Bidirectional(K.layers.GRU(12,return_sequences=True))(z)
    else:
        z=K.layers.Dense(24,activation="relu")(z)
    z=K.layers.Cropping1D(32)(z)
    model=K.Model(inputs,K.layers.Dense(1)(z))
    model.compile(optimizer=K.optimizers.Adam(.003,clipnorm=1),
                  loss=K.losses.BinaryCrossentropy(from_logits=True))
    def batches(idx):
        return np.concatenate([windows(r[idx]) for r in train])
    x=batches(1)
    y=batches(2)[:,32:-32]
    weights=y[:,:,3]*np.where(y[:,:,0]>.5,1.,2.+2*x[:,32:-32,7])
    def feed(a):
        if kind=="fusion":
            return [a[:,:,:len(NAMES)],a[:,:,len(NAMES):].reshape(len(a),320*HOPS,BANDS)]
        return a
    def predict(a):
        batch=windows(a)
        return np.concatenate([model(feed(batch[i:i+48]),training=False).numpy().ravel()
                               for i in range(0,len(batch),48)])[:len(a)]
    best=np.inf
    history=[]
    for epoch in range(1,11):
        model.reset_metrics()
        order=np.random.permutation(len(x))
        for i in range(0,len(x),64):
            idx=order[i:i+64]
            loss=float(model.train_on_batch(feed(x[idx]),y[idx,:,:1],sample_weight=weights[idx]))
        truth,logits,active=verified(dev,[predict(a) for _,a,_ in dev])
        dev_loss=float(np.mean((np.logaddexp(0,logits)-truth*logits)*np.where(truth,1,2+2*active)))
        history.append(dict(epoch=epoch,loss=loss,dev_loss=dev_loss))
        print(kind,history[-1],flush=True)
        (folder/"epochs.json").write_text(json.dumps(history,indent=2))
        if dev_loss<best:
            best=dev_loss
            best_epoch=epoch
            model.save(folder/"model.keras")
        elif epoch-best_epoch>=3:
            break
    model=K.models.load_model(folder/"model.keras",compile=False)
    return predict


def run(root,cache,out,mel_cache=None):
    out.mkdir(parents=True,exist_ok=False)
    groups=dataset(root,cache,out)
    if mel_cache:
        paths={Path(i["source"]).stem:Path(i["source"]) for i in read(root/"manifest.json")}
        manifest=read(out/"dataset.json")
        manifest["acoustic_schema"]=SCHEMA
        for records in groups.values():
            for i,(stem,x,y) in enumerate(records):
                mel=cached(paths[stem],len(x),mel_cache)
                records[i]=(stem,combine(x,mel),y)
        for item in manifest["recordings"]:
            item["mel_sha256"]=digest(mel_cache/(item["id"]+".npz"))
        (out/"dataset.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False))
    train,dev,test=[groups[g] for g in ("train","dev","test")]
    scores={}
    for kind in (("fusion",) if mel_cache else ("logistic","mlp","bigru")):
        start=time.monotonic()
        folder=out/kind
        folder.mkdir()
        if kind=="logistic":
            x=np.concatenate([a[y[:,3]>0] for _,a,y in train]).astype(float)
            y=np.concatenate([y[y[:,3]>0,0] for _,a,y in train])
            model=fit_arrays(x,y,np.where(y>.5,1.,2.+2*x[:,7]),NAMES)
            (folder/"model.json").write_text(json.dumps(model,indent=2))
            predict=lambda a:lr_logits(model,a)
            del x,y
        else:
            predict=train_nn(kind,train,dev,folder)
        elapsed=time.monotonic()-start
        truth,logits,active=verified(dev,[predict(a) for _,a,_ in dev])
        calibration=fit_arrays(logits[:,None].astype(float),truth.astype(float),np.ones(len(truth)),["logit"])
        def calibrate(z):
            return 1/(1+np.exp(-np.clip(lr_logits(calibration,z[:,None]),-40,40)))
        threshold=select_threshold(truth,calibrate(logits),active)
        if mel_cache:
            calibration["acoustic_schema"]=SCHEMA
        calibration["threshold"]=float(threshold)
        (folder/"calibration.json").write_text(json.dumps(calibration,indent=2))
        start=time.monotonic()
        predictions=[calibrate(predict(a)) for _,a,_ in test]
        duration=time.monotonic()-start
        result=dict(training_s=elapsed,inference_s=duration,threshold=threshold,
                    process_peak_mb=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024**2)
        for record,p in zip(test,predictions):
            result[record[0]]=metrics(*verified([record],[p]),threshold)
        result["both"]=metrics(*verified(test,predictions),threshold)
        scores[kind]=result
        print(kind,result,flush=True)
        (out/"scores.json").write_text(json.dumps(scores,indent=2))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
