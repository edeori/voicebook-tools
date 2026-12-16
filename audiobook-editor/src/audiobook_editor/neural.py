"""100 ms features. Only targets() may consult human editing decisions."""
from pathlib import Path
import numpy as np
from rapidfuzz.fuzz import ratio
from .acoustic import frames
from .manuscript import alignment

HZ = 10

def runs(mask):
    return np.flatnonzero(np.diff(np.r_[False,mask,False])).reshape(-1,2)


def features(source,words,book):
    raw=frames(source)
    raw=raw[:len(raw)//5*5].reshape(-1,5,18)
    power=raw[:,:,0]
    db=power.max(axis=1)
    active=db>np.clip(np.percentile(db,85)-30,-62,-38)
    n=len(db)
    x=np.zeros((n,30),np.float32)
    x[:,0]=db
    x[:,1]=power.mean(axis=1)
    x[:,2]=raw[:,:,1].mean(axis=1)
    x[:,3:7]=raw[:,:,2:].reshape(n,5,4,4).mean(axis=(1,3))-x[:,1,None]
    x[:,7]=active
    for a,b in runs(~active):
        x[a:b,8]=np.arange(b-a)/HZ
        x[a:b,9]=np.arange(b-a)[::-1]/HZ
        x[a:b,10]=(b-a)/HZ
    mapping=alignment(words,book)
    text=[w["norm"] for w in words]
    previous=None
    for i,w in enumerate(words):
        a,b=round(w["start"]*HZ),round(w["end"]*HZ)
        a=max(0,a)
        b=min(n,max(a+1,b))
        if a>=b:
            continue
        def match(j):
            return ratio(text[i:i+5],text[j:j+5])/100
        nearby=[j for j in range(max(0,i-35),min(len(words),i+36)) if text[j]==text[i]]
        after=max([match(j) for j in nearby if j>i] or [0])
        before=max([match(j) for j in nearby if j<i] or [0])
        gap=w["start"]-words[i-1]["end"] if i else 0
        delta=mapping.get(i,0)-previous if previous is not None and i in mapping else 0
        x[a:b,11:23]=[1,i in mapping,w.get("probability") or 0,len(text[i]),b-a,
                      gap,after,before,delta,int(w["text"].endswith((".","?","!"))),
                      i+1 in mapping,i-1 in mapping]
        if i in mapping:
            previous=mapping[i]
    x[:,23]=len(mapping)/max(1,len(words))
    for k,size in enumerate((15,50,150)):
        kernel=np.ones(min(n,size))
        count=np.convolve(x[:,11],kernel,"same")
        x[:,24+k]=np.convolve(x[:,12],kernel,"same")/np.maximum(count,1)
        x[:,27+k]=np.convolve(x[:,16+1],kernel,"same")/np.maximum(count,1)
    return x


def targets(n,checks):
    # deletion mask, left edge, right edge, verified region
    y=np.zeros((n,4),np.float32)
    t=(np.arange(n)+.5)/HZ
    for kind in ("kept","gaps"):
        for a,b in checks[kind]:
            i,j=np.searchsorted(t,[a,b])
            y[i:j,3]=1
            if kind=="gaps":
                y[i:j,0]=1
                for c,p in ((1,i),(2,j)):
                    lo,hi=max(0,p-2),min(n,p+3)
                    y[lo:hi,c]=np.maximum(y[lo:hi,c],np.exp(-.5*((t[lo:hi]-(a if c==1 else b))/.10)**2))
    return y


def snap(audio, target, radius=.45):
    """Select a safe 10 ms quiet window, leaving at least 40 ms on each side."""
    rate=audio.samplerate
    hop=round(rate*.01)
    lo=max(0,round((target-radius)*rate))
    count=(min(len(audio),round((target+radius)*rate))-lo)//hop
    if count<9:
        return None
    audio.seek(lo)
    data=audio.read(count*hop,always_2d=True)
    power=np.max(data**2,axis=1).reshape(count,hop).mean(axis=1)
    choices=np.flatnonzero(np.convolve((power>=10**(-45/10)).astype(int),np.ones(9),"valid")==0)+4
    if not len(choices):
        return None
    times=(lo+(choices+.5)*hop)/rate
    return float(times[np.argmin(abs(times-target))])


def decode(audio,prob,threshold,floor=.5):
    from .training import merge_intervals
    p=prob[:,0]
    # Extend confident deletions to their predicted edges; never make a hard cut inside a word.
    cuts=[]
    for a,b in runs(p>=min(floor,threshold)):
        if b-a<2 or np.max(p[a:b])<threshold:
            continue
        def boundary(i,channel):
            candidates=np.arange(max(0,i-5),min(len(p),i+6))
            scores=prob[candidates,channel]-.06*abs(candidates-i)
            return snap(audio,(candidates[np.argmax(scores)]+.5)/HZ)
        left,right=boundary(a,1),boundary(b,2)
        if left is not None and right is not None and .09<right-left and left>.12 and right<len(audio)/audio.samplerate-.12:
            cuts.append((left,right))
    return merge_intervals(cuts)


def keep_weights(x, y, previous, segments=None, rate=None):
    """Extra loss on verified keeps. Use actual exported decisions when available."""
    keep = (y[:,3] > 0) & (y[:,0] == 0)
    active = x[:,7] > 0
    if segments is None:
        proposed = previous >= .65
    else:
        if not segments or not rate:
            raise ValueError("Missing previous edit data")
        center = (np.arange(len(x)) + .5) * rate / HZ
        proposed = np.ones(len(x), bool)
        for seg in segments:
            a,b = np.searchsorted(center, [seg["start_sample"],seg["end_sample"]])
            proposed[a:b] = False
    hard = keep & proposed
    weights = np.ones(len(x),np.float32)
    weights[keep] = 2
    weights[keep & active] = 4
    weights[hard] = 8
    weights[hard & active] = 24
    return weights, hard


def protected_cuts(cuts, x, prob, mode="strict"):
    """Veto an entire deletion rather than make a partial cut through an uncertain take."""
    approved, review = [], []
    for left,right in cuts:
        lo,hi = round(left*HZ),round(right*HZ)
        part = x[lo:hi]
        active = part[:,7] > 0
        confidence = prob[lo:hi,0][active]
        reason = None
        if len(confidence):
            # A matching word with no similar forward phrase may be the only correct take.
            unique = active & (part[:,12] > 0) & (part[:,17] < .6)
            if mode=="context":
                # Veto sustained unique matches and low-confidence stretches, allowing
                # isolated word alignments when an adjacent re-read is evident.
                if (unique.sum() >= 4 and unique.mean() > .2 and
                        not np.any(part[:,17] >= .8)):
                    reason = "Összefüggő PDF-egyezés"
                elif (np.mean(confidence)<.7 or
                      any(b-a>=2 for a,b in runs(active & (prob[lo:hi,0]<.45)))):
                    reason = "Bizonytalan hangszakasz"
            elif np.sum(unique) >= 2:
                reason = "PDF-egyezés, nincs biztos ismétlés"
            elif np.min(confidence) < .55 or np.mean(confidence) < .83:
                reason = "Bizonytalan hangszakasz"
        if reason:
            review.append(dict(start=left,end=right,reason=reason))
        else:
            approved.append((left,right))
    return approved,review
