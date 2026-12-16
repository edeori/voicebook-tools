"""Fit whether and how far to shorten *quiet* spans in a new book."""
from bisect import bisect_left
import numpy as np
from .pause_training import NAMES,label_pauses,pause_candidates
from .training import fit_arrays
from .word_timing import energy


def candidates(source,words):
    rows=pause_candidates(source)
    ends=[(w["start"]+w["end"])/2 for w in words]
    for r in rows:
        t=(r["start"]+r["end"])/2
        k=bisect_left(ends,t)
        token=words[k-1]["text"].strip().rstrip("”»’") if k else ""
        initial=words[k]["text"].strip()[:1] if k<len(words) else ""
        r["features"].extend([int(token.endswith((".","!","?","…"))),
                              int(token.endswith((",",":",";"))),int(initial.isupper())])
    return rows


def fit(rows):
    x=np.array([r["features"] for r in rows])
    y=np.array([r["label"] for r in rows])
    if set(y)!={0,1}:
        raise ValueError("Both retained and shortened pauses required")
    model=fit_arrays(x,y,np.ones(len(x)),NAMES+["sentence","clause","capital"])
    pos=[r for r in rows if r["label"]]
    z=(x[y==1]-model["mean"])/model["scale"]
    # Ridge regression with a separate intercept. Clip long outliers to
    # keep atypical chapter gaps from dominating ordinary breaths.
    a=np.column_stack([np.ones(len(z)),np.clip(z,-3,3)])
    targets=np.minimum(np.array([r["target"] for r in pos]),1.2)
    penalty=np.eye(a.shape[1])*30
    penalty[0,0]=0
    model["margins"]=np.linalg.solve(a.T@a+penalty,a.T@targets).tolist()
    model["positives"]=len(pos)
    model["examples"]=len(rows)
    return model


def predict(row,model):
    z=(np.array(row["features"])-model["mean"])/model["scale"]
    prob=1/(1+np.exp(-np.clip(z@model["coefficients"]+model["intercept"],-40,40)))
    if "dense" in model:
        from .portable import sigmoid
        a,b,c,d=model["dense"]
        prob=sigmoid(np.maximum(0,z@a+b)@c+d)[0]
    left,right=np.clip(np.r_[1,np.clip(z,-3,3)]@model["margins"],.12,1.1)
    return float(prob),float(row["start"]+left),float(row["end"]-right)


def calibrate(rows,model):
    scores=[]
    data=[(r,predict(r,model)) for r in rows]
    for threshold in (.4,.5,.6,.7,.8,.9,.95,.99):
        matched=wrong=0.
        for r,(p,a,b) in data:
            if p<threshold or b-a<.08:
                continue
            overlap=0.
            if r["label"]:
                x,y=r["target"]
                overlap=max(0,min(r["end"]-y,b)-max(r["start"]+x,a))
            matched+=overlap
            wrong+=b-a-overlap
        scores.append(dict(threshold=threshold,matched=matched,wrong=wrong))
    model["threshold"]=max(scores,key=lambda r:(r["matched"]-2*r["wrong"],r["threshold"]))["threshold"]
    model["validation"]=scores
    return model


def apply(analysis,rows,model,audio):
    power,step=energy(audio)
    if "timing" in model:
        from .timing import apply_timing
        return apply_timing(analysis,rows,model["timing"],power,step)
    def silent(a,b):
        values=power[max(0,int(a/step)-2):int(np.ceil(b/step))+2]
        return len(values)>0 and np.all(values<10**(-48/10))
    groups=[g for g in analysis["retake_groups"]
            if not all(silent(a,b) for a,b in g["suggested_cut"])]
    occupied=[pair for g in groups for pair in g["suggested_cut"]]
    for r in rows:
        p,a,b=predict(r,model)
        if p<model["threshold"] or b-a<.08 or not silent(a,b):
            continue
        if any(a<y+.06 and b>x-.06 for x,y in occupied):
            continue
        groups.append(dict(id=f"pause_{len(groups)}",suggested_cut=[[a,b]],score=p))
        occupied.append([a,b])
    return dict(analysis,retake_groups=groups)
