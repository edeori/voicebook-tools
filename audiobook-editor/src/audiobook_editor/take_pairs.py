"""Find repeated speech independently of the human edit, in source seconds."""
from collections import defaultdict
import numpy as np


def pairs(words):
    text=[w["norm"] for w in words]
    seen=defaultdict(list)
    for j,key in enumerate(zip(text,text[1:])):
        for i in reversed(seen[key]):
            if j-i>60:
                break
            if j-i<2 or words[j]["start"]-words[i]["start"]>45:
                continue
            if i and text[i-1]==text[j-1]:
                continue
            n=2
            while i+n<j and j+n<len(text) and text[i+n]==text[j+n]:
                n+=1
            if not all(text[i:i+n]):
                continue
            spans=[[words[k]["start"],words[k+n-1]["end"]] for k in (i,j)]
            if spans[0][1]>spans[1][0] or any(b-a<.25 for a,b in spans):
                continue
            yield dict(spans=spans,phrase=" ".join(text[i:i+n]),length=n)
        seen[key].append(j)


def label(span,checks):
    """Require nearly the entire phrase to be verified in the same class."""
    a,b=span
    for value,key in enumerate(("kept","gaps")):
        overlap=sum(max(0,min(b,y)-max(a,x)) for x,y in checks[key])
        if overlap>=.95*(b-a):
            return value
    return None


def inputs(pair,x):
    rows=[]
    for a,b in pair["spans"]:
        i,j=round(a*10),round(b*10)
        if i<0 or j>len(x) or i>=j:
            return None
        def summary(chunk):
            return chunk[:,[0,2,7,11,12,13,16,17,18,24,25]].mean(0) if len(chunk) else np.zeros(11)
        rows.append(np.r_[summary(x[max(0,i-15):i]),summary(x[i:j]),summary(x[j:j+15]),
                          b-a,pair["length"],pair["spans"][1][0]-pair["spans"][0][1]])
    return np.array(rows,dtype="float32")


def decide(scores,threshold):
    a,b=scores
    if a>=threshold and b<=1-threshold:
        return 0
    if b>=threshold and a<=1-threshold:
        return 1
    return None


def review(words,x,model,threshold):
    candidates=[]
    data=[]
    for pair in pairs(words):
        features=inputs(pair,x)
        if features is not None:
            candidates.append(pair)
            data.append(features)
    if not candidates:
        return []
    scores=model(np.stack(data),training=False).numpy()
    return [dict(pair,scores=s.tolist(),suggested=decide(s,threshold))
            for pair,s in zip(candidates,scores)]
