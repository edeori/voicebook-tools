"""Versioned adapter for the existing 10 Hz cache and file-level experiments."""
from pathlib import Path
import hashlib
import json
import numpy as np
from .neural import targets, HZ

SCHEMA = "voicebook.frames.v1"
NAMES = ("peak_frame_db mean_frame_db flatness band1 band2 band3 band4 active "
         "quiet_elapsed quiet_remaining quiet_length word aligned confidence letters "
         "duration_bins prior_gap forward_repeat backward_repeat reference_step sentence_end "
         "next_match previous_match file_coverage coverage15 coverage50 coverage150 "
         "repeat15 repeat50 repeat150").split()


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dataset(root, cache, out):
    items = read(root/"manifest.json")
    records, groups, sources = [], {}, set()
    for item in items:
        source = Path(item["source"])
        stat = source.stat()
        key = (stat.st_dev, stat.st_ino)
        if key in sources or any(r["id"] == source.stem for r in records):
            raise ValueError(f"Duplicate recording: {source}")
        sources.add(key)
        group = item["split"]
        if group not in ("train", "dev", "test"):
            raise ValueError(group)
        path = cache/(source.stem+".npz")
        labels = read(Path(item["labels"]))
        checks = labels["checks"]
        tr = root/"atirat"/(source.stem+".json")
        if (not Path(checks["source"]).samefile(source)
            or not Path(read(tr)["source"]).samefile(source)
            or labels["stamp"][:2] != [stat.st_size, stat.st_mtime_ns]
            or checks["song_sha256"] != digest(Path(item["song"]))):
            raise ValueError(f"Stale reference: {source}")
        with np.load(path) as arrays:
            x,y = arrays["x"],arrays["y"]
        if (x.shape != (len(y),len(NAMES)) or abs(len(y)/HZ-item["seconds"])>.15
            or not np.isfinite(x).all() or not np.array_equal(y,targets(len(x),checks))):
            raise ValueError(f"Invalid frame cache: {path}")
        groups.setdefault(group,[]).append((source.stem,x,y))
        records.append(dict(id=source.stem,book=item["book"],split=group,seconds=item["seconds"],
                            cache=str(path),sha256=digest(path),transcript_sha256=digest(tr),
                            song_sha256=checks["song_sha256"],verified=int(y[:,3].sum())))
    if set(groups)!={"train","dev","test"}:
        raise ValueError("Missing partition")
    (out/"dataset.json").write_text(json.dumps(dict(schema=SCHEMA,hz=HZ,features=NAMES,
            labels=["delete","start","end","verified"],recordings=records),indent=2,ensure_ascii=False))
    return groups


def windows(x, size=256, margin=32):
    """Centre-only predictions with real context at internal seams."""
    pad=(-len(x))%size
    a=np.pad(x,((margin,pad+margin),(0,0)))
    return np.stack([a[i:i+size+2*margin] for i in range(0,len(x),size)])


def metrics(y,p,active,threshold):
    cut=p>=threshold
    tp=int((cut & y).sum())
    fp=int((cut & ~y).sum())
    fn=int((~cut & y).sum())
    order=np.argsort(-p,kind="stable")
    ends=np.r_[np.flatnonzero(np.diff(p[order])),len(p)-1]
    cumulative=np.cumsum(y[order])[ends]
    ap=np.sum(np.diff(np.r_[0,cumulative])*cumulative/(ends+1))/max(1,y.sum())
    return dict(precision=tp/max(1,tp+fp), recall=tp/max(1,tp+fn),
                f1=2*tp/max(1,2*tp+fp+fn),average_precision=float(ap),
                false_positive_rate=fp/max(1,int((~y).sum())),lost_s=fp/HZ,
                active_lost_s=int((cut & ~y & active).sum())/HZ,missed_s=fn/HZ,
                brier=float(np.mean((p-y.astype(float))**2)))


def select_threshold(y,p,active):
    def cost(t):
        wrong=(p>=t)&~y
        return int(((p<t)&y).sum()+5*wrong.sum()+45*(wrong&active).sum())
    return min(np.arange(.1,1,.005),key=cost)


class EditingModel:
    """Load one calibrated, frame-level challenger by its artifact directory."""
    def __init__(self, directory):
        self.params=read(directory/"calibration.json")
        self.threshold=self.params["threshold"]
        if (directory/"model.json").exists():
            self.linear=read(directory/"model.json")
            if self.linear["features"] != NAMES:
                raise ValueError("Incompatible feature names")
        else:
            import tensorflow as tf
            self.linear=None
            self.network=tf.keras.models.load_model(directory/"model.keras",compile=False)

    def predict(self,x,source=None,mel_cache=None):
        acoustic = self.params.get("acoustic_schema")
        if acoustic:
            from .mel import SCHEMA,combine,cached,extract,HOPS,BANDS
            if acoustic!=SCHEMA or source is None:
                raise ValueError("A compatible raw audio source is required")
            mel=cached(source,len(x),mel_cache) if mel_cache else extract(source,len(x))
            x=combine(x,mel)
        def feed(a):
            if acoustic:
                return [a[:,:,:len(NAMES)],a[:,:,len(NAMES):].reshape(len(a),320*HOPS,BANDS)]
            return a
        def linear(model,a):
            return ((a-model["mean"])/model["scale"]) @ model["coefficients"] + model["intercept"]
        if self.linear:
            z=linear(self.linear,x)
        else:
            batch=windows(x)
            z=np.concatenate([self.network(feed(batch[i:i+48]),training=False).numpy().ravel()
                              for i in range(0,len(batch),48)])[:len(x)]
        return 1/(1+np.exp(-np.clip(linear(self.params,z[:,None]),-40,40)))
