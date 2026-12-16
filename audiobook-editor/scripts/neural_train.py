"""Fit a temporal convolutional network and choose thresholds on development files."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
import tensorflow as tf
from audiobook_editor.neural import keep_weights

tf.config.threading.set_intra_op_parallelism_threads(4)
tf.config.threading.set_inter_op_parallelism_threads(1)
tf.keras.utils.set_random_seed(145)
K=tf.keras


def split(items):
    return {Path(i["source"]).stem:
            ("pilot" if Path(i["source"]).stem in ("I_01_tortenet","I_02_eretnek","I_03_kiralydrama")
             else i["split"]) for i in items}


def network(x):
    inp=K.Input((None,x.shape[-1]))
    z=K.layers.Normalization(mean=x.mean(axis=(0,1)),variance=x.var(axis=(0,1))+.001)(inp)
    z=K.layers.Conv1D(24,1,activation="relu")(z)
    for dilation in [1,2,4,8,16,32]:
        h=K.layers.Conv1D(24,5,padding="same",activation="relu",dilation_rate=dilation)(z)
        h=K.layers.SpatialDropout1D(.12)(h)
        z=K.layers.Add()([z,h])
    logits=K.layers.Conv1D(3,1,bias_initializer=K.initializers.Constant([-2.,-3.,-3.]))(z)
    return K.Model(inp,logits)


def train(root,out,previous=None):
    splits=split(json.loads((root/"manifest.json").read_text()))
    data = (previous or out)/"data"
    hard_stats = {}
    if previous:
        out.mkdir(parents=True,exist_ok=False)
        old=json.loads((previous/"split.json").read_text())
        if old!=splits:
            raise ValueError("Training split changed")
        edl=json.loads((previous/"Hideg-1-3.edl.json").read_text())
        tracks={Path(t["source_audio"]).stem:t for t in edl["tracks"]}
        if set(tracks)!={k for k,v in splits.items() if v=="pilot"}:
            raise ValueError("Only pilot edits can be replayed")
        for item in json.loads((root/"manifest.json").read_text()):
            path=Path(item["source"])
            if splits[path.stem]=="test":
                continue
            labels=json.loads(Path(item["labels"]).read_text())
            if (labels["stamp"][:2]!=[path.stat().st_size,path.stat().st_mtime_ns] or
                labels["checks"]["song_sha256"]!=hashlib.sha256(Path(item["song"]).read_bytes()).hexdigest()):
                raise ValueError(f"Stale training labels: {path}")
            if path.stem in tracks and not path.samefile(tracks[path.stem]["source_audio"]):
                raise ValueError("Wrong pilot source")
        splits={k:("train" if v=="pilot" else v) for k,v in splits.items()}
        model=K.models.load_model(previous/"editor.keras",compile=False)
    (out/"split.json").write_text(json.dumps(splits,indent=2))
    dev=[]
    blocks=[]
    for stem,group in splits.items():
        if group not in ("train","dev"):
            continue
        with np.load(data/(stem+".npz")) as f:
            x,y=f["x"],f["y"]
        if group=="dev":
            dev.append((x,y))
        else:
            if previous:
                t=tracks.get(stem,{})
                pred=tf.sigmoid(model(x[None],training=False))[0,:,0].numpy()
                multiplier,hard=keep_weights(x,y,pred,t.get("keep_segments"),t.get("sample_rate"))
                hard_stats[stem]=dict(exported=bool(t),seconds=int(hard.sum())/10,
                                      active=int((hard & (x[:,7]>0)).sum())/10)
                y=np.column_stack([y,multiplier])
            blocks.append((x,y))
    if previous:
        (out/"replay.json").write_text(json.dumps(hard_stats,indent=2))
    def batch(arr):
        pad=(-len(arr))%512
        return np.pad(arr,((0,pad),(0,0))).reshape(-1,512,arr.shape[-1])
    x,y=[np.concatenate([batch(a) for a in group]) for group in zip(*blocks)]
    if not previous:
        model=network(x)
    optimizer=K.optimizers.Adam(.00025 if previous else .002,clipnorm=1.)
    @tf.function(input_signature=[tf.TensorSpec([None,512,30],tf.float32),
                                  tf.TensorSpec([None,512,5 if previous else 4],tf.float32)])
    def step(inp,truth):
        with tf.GradientTape() as tape:
            logits=model(inp,training=True)
            labels=truth[:,:,:3]
            weights=tf.constant([1.,.32,.32])*(1+labels*tf.constant([1.,17.,17.]))
            if previous:
                weights*=tf.stack([truth[:,:,4],tf.ones_like(labels[:,:,1]),tf.ones_like(labels[:,:,2])],axis=-1)
            terms=tf.nn.sigmoid_cross_entropy_with_logits(labels=labels,logits=logits)
            loss=tf.reduce_mean(tf.reduce_sum(weights*terms,axis=-1)*truth[:,:,3])
        optimizer.apply_gradients(zip(tape.gradient(loss,model.trainable_weights),model.trainable_weights))
        return loss
    best=float("inf")
    history=[]
    for epoch in range(1,13 if previous else 19):
        order=np.random.permutation(len(x))
        losses=[]
        for i in range(0,len(order),16):
            idx=order[i:i+16]
            losses.append(float(step(x[idx],y[idx])))
        validation=[(tf.sigmoid(model(a[None],training=False))[0].numpy(),b,a) for a,b in dev]
        trials=[]
        for threshold in (.4,.5,.6,.7,.8,.85,.9,.95):
            fp=fn=speech=0
            for pred,label,a in validation:
                valid=label[:,3]>0
                removed=pred[:,0]>=threshold
                wrong=removed & valid & (label[:,0]==0)
                fp+=int(wrong.sum())
                speech+=int((wrong & (a[:,7]>0)).sum())
                fn+=int((~removed & valid & (label[:,0]>0)).sum())
            trials.append((fn+(5 if previous else 2)*fp+(40 if previous else 4)*speech,threshold,fp,fn,speech))
        score,threshold,fp,fn,speech=min(trials)
        record=dict(epoch=epoch,loss=float(np.mean(losses)),dev_cost=score,threshold=threshold,
                    dev_false_seconds=fp/10,dev_missed_seconds=fn/10,dev_active_false_seconds=speech/10)
        print(record,flush=True)
        history.append(record)
        (out/"epochs.json").write_text(json.dumps(history,indent=2))
        if score<best:
            best=score
            best_epoch=epoch
            model.save(out/"editor.keras")
            (out/"settings.json").write_text(json.dumps(record,indent=2))
        elif epoch-best_epoch>=5:
            break
        if epoch==9:
            optimizer.learning_rate.assign(.00008 if previous else .0007)


if __name__=="__main__":
    train(*map(Path,sys.argv[1:]))
