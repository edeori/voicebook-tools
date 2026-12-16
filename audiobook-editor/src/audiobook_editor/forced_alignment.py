"""Local Hungarian character CTC alignment for reviewing proposed joins."""
import hashlib
import json
from bisect import bisect_left
import numpy as np
import soxr

SHA256="29d4a22930ff64e70c6414c403962213caad7055ee9a8397214426861b1f5dc1"


def align(logits,labels,blank=0):
    """Semi-global CTC Viterbi. Free prefix/suffix, repeated labels require blank."""
    if not labels or len(logits)<len(labels) or blank in labels:
        return None
    symbols=np.full(2*len(labels)+1,blank,dtype=int)
    symbols[1::2]=labels
    n=len(symbols)
    skip=np.zeros(n,dtype=bool)
    skip[2:]=(symbols[2:]!=blank)&(symbols[2:]!=symbols[:-2])
    costs=logits[:,symbols]-logits.max(axis=1,keepdims=True)
    scores=np.full(n,-np.inf)
    scores[0]=0
    trace=np.empty(costs.shape,dtype=np.int8)
    best=-np.inf
    end=None
    for t,frame in enumerate(costs):
        moves=np.stack((scores,np.roll(scores,1),np.where(skip,np.roll(scores,2),-np.inf)))
        trace[t]=moves.argmax(0)
        scores=moves.max(0)+frame
        scores[0]=0
        if scores[-2]>best:
            best=scores[-2]
            end=t
    if end is None:
        return None
    state=n-2
    frames=[[] for _ in labels]
    for t in range(end,-1,-1):
        if state==0:
            break
        if state%2:
            frames[state//2].append(t)
        state-=int(trace[t,state])
    return [(v[-1],v[0]) for v in frames]


class HungarianCTC:
    def __init__(self,folder):
        import onnxruntime as ort
        model=folder/"model_int8.onnx"
        with model.open("rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest()!=SHA256:
                raise ValueError("Unexpected Hungarian CTC checkpoint")
        self.vocab=json.loads((folder/"vocab.json").read_text())
        options=ort.SessionOptions()
        options.intra_op_num_threads=4
        self.session=ort.InferenceSession(str(model),options,providers=["CPUExecutionProvider"])
        self.cache={}

    def segment(self,audio,t,left):
        key=(audio.name,t,left)
        if key in self.cache:
            return self.cache[key]
        rate=audio.samplerate
        start=max(0,round((t-(4 if left else 1.25))*rate))
        if start>=len(audio):
            return None
        audio.seek(start)
        x=audio.read(round(5.25*rate),always_2d=True,dtype="float32").mean(1)
        if len(x)<rate*.25 or not np.isfinite(x).all() or x.std()<1e-6:
            return None
        x=soxr.resample(x,rate,16000)
        values=((x-x.mean())/np.sqrt(x.var()+1e-7))[None].astype("float32")
        data={"input_values":values,"attention_mask":np.ones_like(values,dtype="int64")}
        logits=self.session.run(None,{i.name:data[i.name] for i in self.session.get_inputs()})[0][0]
        if len(self.cache)>=256:
            self.cache.pop(next(iter(self.cache)))
        self.cache[key]=(logits,start/rate)
        return self.cache[key]

    def match(self,audio,t,left,words):
        phrase="|".join(words).upper()
        if not phrase or any(c not in self.vocab for c in phrase):
            return None
        segment=self.segment(audio,t,left)
        if segment is None:
            return None
        logits,offset=segment
        labels=[self.vocab[c] for c in phrase]
        path=align(logits,labels)
        if path is None:
            return None
        winners=logits.argmax(1)
        hits=[bool(np.any(winners[a:b+1]==k)) for (a,b),k in zip(path,labels)]
        letters=[h for h,c in zip(hits,phrase) if c!="|"]
        edge=-1 if left else 0
        if not hits[edge] or sum(letters)<.75*len(letters):
            return None
        points=[offset+.0125+(a+b)*.01 for a,b in path]
        if abs(points[edge]-t)>1.15:
            return None
        return dict(text=" ".join(words),first=points[0],last=points[-1],
                    agreement=sum(letters)/len(letters),characters=points)


def quiet_points(audio,t):
    """Return only centres with 60 ms of low energy on every channel."""
    rate=audio.samplerate
    a=max(0,round((t-.4)*rate))
    if a>=len(audio):
        return []
    audio.seek(a)
    signal=audio.read(round(.8*rate),always_2d=True)
    margin=round(.03*rate)
    pts=[]
    for i in range(-35,36):
        s=round((t+.01*i)*rate)
        k=s-a
        if margin<=k<=len(signal)-margin:
            chunk=signal[k-margin:k+margin]
            if np.max((chunk**2).mean(axis=0))<=10**(-48/10):
                pts.append(s/rate)
    return pts


def anchors(context,cut):
    """A unique PDF join across the two surviving sides, allowing ASR timing drift."""
    times=context.times
    words=context.words
    a,b=cut
    for i in range(max(2,bisect_left(times,a-1)),min(len(words),bisect_left(times,a+1)+1)):
        if abs(words[i-1]["end"]-a)>1.3:
            continue
        for j in range(max(i+1,bisect_left(times,b-1)),min(len(words)-1,bisect_left(times,b+1)+1)):
            if abs(words[j]["start"]-b)>1.3:
                continue
            left=(times[i-1]+times[i])/2
            right=(times[j-1]+times[j])/2
            if context.context(left,right)!="sentence":
                continue
            key=tuple(w["norm"] for w in words[i-2:i]+words[j:j+2])
            positions=context.book.index.get(key,[])
            if len(positions)==1:
                pos=positions[0]
                yield tuple(context.book.words[pos-2:pos]),tuple(context.book.words[pos:pos+2])
            elif i>=3 and j+3<=len(words):
                yield tuple(w["norm"] for w in words[i-3:i]),tuple(w["norm"] for w in words[j:j+3])


class ForcedReview:
    def __init__(self,base,model):
        self.base=base
        self.model=model
        self.changes=base.changes

    def refine(self,audio,cut,span,keep=None):
        from .take_groups import boundary_safe
        base=self.base
        prior=base.refine(audio,cut,span,keep)
        result=dict(prior,ctc_status="no_anchor")
        if cut[0]>=cut[1]:
            return dict(prior,ctc_status="invalid_order")
        candidates=set(anchors(base.updated,cut))
        if not candidates:
            return result
        if len(candidates)>1:
            return dict(prior,ctc_status="ambiguous")
        left,right=candidates.pop()
        l=self.model.match(audio,cut[0],True,left)
        r=self.model.match(audio,cut[1],False,right)
        result.update(ctc_left=l,ctc_right=r,ctc_status="weak_alignment")
        if l is None or r is None:
            return result
        result["ctc_status"]="no_quiet_join"
        start,end=base.span(span)
        aa=[a for a in quiet_points(audio,cut[0]) if l["last"]+.06<=a<=start]
        bb=[b for b in quiet_points(audio,cut[1]) if end<=b<=r["first"]-.06]
        if not aa or not bb:
            return result
        a=min(aa,key=lambda t:abs(t-cut[0]))
        b=min(bb,key=lambda t:abs(t-cut[1]))
        if keep and not boundary_safe([start,end],[a,b],base.span(keep),len(audio)/audio.samplerate):
            return dict(result,ctc_status="protected_take")
        result.update(ctc_status="aligned",ctc_seconds=[a,b])
        if prior["status"]!="sentence":
            result.update(status="sentence",timing="ctc",seconds=[a,b])
        return result
