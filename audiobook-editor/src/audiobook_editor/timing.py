"""Portable, signed pause adjustments. Positive deltas insert timeline space."""
import numpy as np


def inputs(rows,context=False):
    x=np.array([r["features"] for r in rows],dtype=np.float32)
    median=np.median(x[:,0])
    q90=np.quantile(x[:,0],.90)
    base=np.column_stack((x, x[:,0]-median, x[:,0]-q90, np.full(len(x),median),
                            np.full(len(x),q90),np.full(len(x),np.median(x[:,1]))))


    if not context:
        return base
    starts=np.array([r["start"] for r in rows])
    ends=np.array([r["end"] for r in rows])
    surrounding=np.lib.stride_tricks.sliding_window_view(np.pad(x[:,0],6,mode="edge"),13)
    # File and neighbourhood statistics must be computed before reference filtering.
    return np.column_stack((base,np.clip(starts-np.r_[0,ends[:-1]],0,12),
        np.clip(np.r_[starts[1:],ends[-1]]-ends,0,12),
        x[:,0]-np.median(surrounding,axis=1),surrounding[:,5],surrounding[:,7],
        np.full(len(x),np.mean(x[:,6])),np.full(len(x),np.mean(x[:,3]))))


def forward(x,params):
    z=(x-params["mean"])/params["scale"]
    a,b,c,d,p,q,u,v=[np.asarray(w) for w in params["weights"]]
    h=np.maximum(0,np.maximum(0,z@a+b)@c+d)
    logits=h@p+q
    prob=np.exp(logits-logits.max(axis=1,keepdims=True))
    return prob/prob.sum(axis=1,keepdims=True), h@u+v


def decide(lengths,prob,amount,short,long):
    # First regression value is retained pause length. Second is inserted space.
    trim=np.maximum(0,lengths-np.clip(amount[:,0],.28,1.8))
    extend=np.clip(amount[:,1],.08,.45)
    return np.where((prob[:,1]>=short)&(trim>=.08),-trim,
                    np.where(prob[:,2]>=long,extend,0.))


def adjustments(rows,params):
    if not rows:
        return []
    p,a=forward(inputs(rows,params.get("context",False)),params)
    lengths=np.array([r["end"]-r["start"] for r in rows])
    return decide(lengths,p,a,params["short"],params["long"])


def apply_timing(analysis,rows,params,power,step):
    groups=list(analysis["retake_groups"])
    occupied=[pair for g in groups for pair in g["suggested_cut"]]
    spaces=[]
    for row,delta in zip(rows,adjustments(rows,params)):
        if not delta:
            continue
        a,b=row["start"],row["end"]
        if any(a<y+.06 and b>x-.06 for x,y in occupied):
            continue
        window=power[int(a/step):int(b/step)]
        if not len(window) or np.any(window>=10**(-48/10)):
            continue
        middle=(a+b)/2
        if delta>0:
            spaces.append(dict(at=middle,seconds=float(delta)))
        else:
            # The export overlaps the two clips by another 5 ms.
            radius=(-float(delta)-.005)/2
            groups.append(dict(id=f"pause_{len(groups)}",suggested_cut=[[middle-radius,middle+radius]]))
    return dict(analysis,retake_groups=groups,spaces=spaces)


def insert_spaces(segments,spaces,rate,cursor):
    """Split only inside retained source segments. Preserve samples and existing fades."""
    if not spaces:
        return segments,cursor
    result=[]
    delay=0.
    for original in segments:
        seg=original.copy()
        for space in spaces:
            frame=round(space["at"]*rate)
            if not seg["start_sample"]+.08*rate < frame < seg["end_sample"]-.08*rate:
                continue
            length=frame-seg["start_sample"]
            result.append(dict(seg,end_sample=frame,timeline_seconds=seg["timeline_seconds"]+delay))
            delay+=space["seconds"]
            seg=dict(seg,start_sample=frame,crossfade_samples=0,
                     timeline_seconds=seg["timeline_seconds"]+length/rate)
        result.append(dict(seg,timeline_seconds=seg["timeline_seconds"]+delay))
    return result,cursor+delay
