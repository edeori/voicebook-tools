"""Group repeated phrases and estimate source-time boundaries without edit labels."""
from collections import defaultdict
import numpy as np
from .take_pairs import inputs

RADIUS=180
WIDTH=2*RADIUS+1


def groups(words):
    text=[w["norm"] for w in words]
    occurrences=defaultdict(list)
    for i,key in enumerate(zip(text,text[1:])):
        if all(key):
            occurrences[key].append(i)
    for indices in occurrences.values():
        cluster=[]
        for i in indices:
            if cluster and (i-cluster[-1]>60 or words[i]["start"]-words[cluster[-1]]["start"]>45):
                if len(cluster)>1:
                    yield from extend(cluster,text,words)
                cluster=[]
            if not cluster or i>=cluster[-1]+2:
                cluster.append(i)
        if len(cluster)>1:
            yield from extend(cluster,text,words)


def extend(indices,text,words):
    if indices[0] and len({text[i-1] for i in indices})==1:
        return
    n=2
    limit=min(len(text)-indices[-1],min(b-a for a,b in zip(indices,indices[1:])))
    while n<limit and len({text[i+n] for i in indices})==1:
        n+=1
    spans=[[words[i]["start"],words[i+n-1]["end"]] for i in indices]
    if any(b-a<.25 for a,b in spans) or any(a[1]>b[0] for a,b in zip(spans,spans[1:])):
        return
    yield dict(phrase=" ".join(text[indices[0]:indices[0]+n]),length=n,spans=spans)


def sequence(group,x):
    spans=group["spans"]
    rows=[]
    for i,(a,b) in enumerate(spans):
        before=a-spans[i-1][1] if i else 0
        after=spans[i+1][0]-b if i+1<len(spans) else 0
        pair=dict(spans=[[a,b],[a,b]],length=group["length"])
        data=inputs(pair,x)
        if data is None:
            return None
        rows.append(np.r_[data[0,:-1],before,after,i==0,i==len(spans)-1,len(spans)])
    return np.asarray(rows,dtype="float32")


def windows(span,x):
    # Orient both sides so the deleted region lies towards the right.
    frames=[]
    delta=np.arange(-RADIUS,RADIUS+1)
    for side,t in enumerate(span):
        direction=1-2*side
        ix=round(t*10)+direction*delta
        frames.append(np.c_[x[np.clip(ix,0,len(x)-1)],delta/RADIUS,
                            np.full(WIDTH,direction),(ix>=0)&(ix<len(x))])
    return np.asarray(frames,dtype="float32")


def proposal(scores,threshold):
    kept=np.flatnonzero(np.asarray(scores)<=1-threshold)
    if len(kept)!=1 or any(v<threshold for i,v in enumerate(scores) if i!=kept[0]):
        return None
    return int(kept[0])


def prefer_last(scores,threshold):
    """Double final keep odds only on abstention with all earlier takes rejected."""
    pick=proposal(scores,threshold)
    if pick is not None or len(scores)<2 or min(scores[:-1])<threshold:
        return pick
    last=float(scores[-1])
    if last<.5 and last/(2-last)<=1-threshold:
        return len(scores)-1
    return None


def decode(span,probs):
    return [(round(t*10)+(1-2*k)*(int(np.argmax(probs[k]))-RADIUS))/10 for k,t in enumerate(span)]


def boundary_safe(span,cut,keep,duration):
    a,b=cut
    return (0<=a<b<=duration and a<=span[0]+.15 and b>=span[1]-.15
            and (b<=keep[0] or a>=keep[1]))


class GroupReviewer:
    def __init__(self,path):
        from tensorflow import keras
        from .benchmark import read
        self.params=read(path/"params.json")
        if self.params["radius"]!=RADIUS:
            raise ValueError("Incompatible boundary model")
        self.selector=keras.models.load_model(path/"selector.keras",compile=False)
        self.edges=keras.models.load_model(path/"edges.keras",compile=False)

    def review(self,words,x,*,joins=None,audio=None,ctc=None):
        p=self.params
        edge_x=x
        if p.get("ctc_schema"):
            from .ctc_features import SCHEMA,NAMES
            if (p["ctc_schema"]!=SCHEMA or ctc is None or ctc.shape!=(len(x),len(NAMES))
                or not np.isfinite(ctc).all()):
                raise ValueError("Aligned features required for the CTC boundary model")
            edge_x=np.concatenate([x,ctc],axis=1)
        rows=[]
        data=[]
        for group in groups(words):
            seq=sequence(group,x)
            if seq is None or len(seq)>p["max_takes"]:
                continue
            z=(seq-np.asarray(p["mean"],dtype="float32"))/np.asarray(p["std"],dtype="float32")
            data.append(np.pad(z,((0,p["max_takes"]-len(seq)),(0,0))))
            rows.append(group)
        if not rows:
            return []
        scores=self.selector(np.stack(data),training=False).numpy()[:,:,0]
        jobs=[]
        for g,s in zip(rows,scores):
            spans=g["spans"]
            vals=s[:len(spans)]
            pick=proposal(vals,p["threshold"])
            if joins is not None:
                g["original_pick"]=pick
                if g["length"]>=3:
                    pick=prefer_last(vals,p["threshold"])
            g.update(scores=vals.tolist(),keep_index=pick,boundaries=[])
            if pick is not None:
                jobs.extend((g,i) for i in range(len(spans)) if i!=pick)
        for start in range(0,len(jobs),64):
            batch=jobs[start:start+64]
            features=np.concatenate([windows(g["spans"][i],edge_x) for g,i in batch])
            predictions=self.edges(features,training=False).numpy().reshape(-1,2,WIDTH)
            for (g,i),probs in zip(batch,predictions):
                span=g["spans"][i]
                cut=decode(span,probs)
                ok=boundary_safe(span,cut,g["spans"][g["keep_index"]],len(x)/10)
                g["boundaries"].append(dict(index=i,seconds=cut,geometry_ok=ok))
        if joins is not None:
            for g in rows:
                for edge in g["boundaries"]:
                    edge["join"]=joins.refine(audio,edge["seconds"],g["spans"][edge["index"]],
                                              g["spans"][g["keep_index"]])
                g["sentence_verified"]=bool(g["boundaries"]) and all(
                    e["join"]["status"]=="sentence" for e in g["boundaries"])
        return rows
