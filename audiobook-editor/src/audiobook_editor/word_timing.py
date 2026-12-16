"""Conservative acoustic trimming of silence included in Whisper word intervals."""
from collections import Counter
import numpy as np
from .join_review import JoinReview


def energy(audio):
    """10 ms RMS per loudest channel. Bound memory even for hours of narration."""
    hop=round(audio.samplerate/100)
    original=audio.tell()
    blocks=[]
    try:
        audio.seek(0)
        for block in audio.blocks(blocksize=hop*1000,always_2d=True,dtype="float32"):
            n=len(block)//hop
            if n:
                frames=block[:n*hop].reshape(n,hop,-1)
                blocks.append((frames**2).mean(axis=1).max(axis=1))
    finally:
        audio.seek(original)
    return (np.concatenate(blocks) if blocks else np.empty(0)),hop/audio.samplerate


def trim(words,power,step):
    adjusted=[]
    changes=[]
    for i,w in enumerate(words):
        a,b=w["start"],w["end"]
        adjusted.append(w)
        if b-a<.12 or b-a>2.5 or a<0 or b>len(power)*step:
            continue
        lo,hi=int(a/step),int(np.ceil(b/step))
        values=power[lo:hi]
        if not np.isfinite(values).all() or np.sum(values>=10**(-42/10))<2:
            continue
        # Preserve quiet consonants and both sides of any internal pause.
        active=np.flatnonzero(values>=10**(-54/10))
        start=max(a,(lo+active[0])*step-.035)
        end=min(b,(lo+active[-1]+1)*step+.035)
        start=float(start) if .045<=start-a<=.8 else a
        end=float(end) if .045<=b-end<=.8 else b
        if end-start>=.08 and (start,end)!=(a,b):
            adjusted[-1]=dict(w,start=start,end=end)
            changes.append(dict(index=i,word=w["text"],original=[a,b],adjusted=[start,end]))
    return adjusted,changes


def onsets(words,power,step):
    """Resolve a sentence restart whose Whisper interval contains a leading pause.

    Require an uppercase word, sustained silence and a voiced onset. When a
    preceding word trails into the interval, preserve its tail on the left.
    """
    base,_=trim(words,power,step)
    adjusted=list(base)
    for i,w in enumerate(words):
        a,b=w["start"],w["end"]
        if not (w["text"].strip()[:1].isupper() and .15<=b-a<=1.5 and a>=0):
            continue
        lo=int(np.ceil(a/step))
        hi=min(len(power),int((b+.09)/step))
        signal=power[lo:hi]
        if len(signal)<16 or not np.isfinite(signal).all():
            continue
        loud=signal>=10**(-42/10)
        bursts=np.flatnonzero(loud[:-1]&loud[1:])
        for k in bursts:
            onset=(lo+k)*step
            if not .14<=onset-a<=1. or onset>b+.045:
                continue
            # Find a continuous quiet run immediately before the onset.
            prior=np.flatnonzero(signal[:k]>10**(-48/10))
            start=prior[-1]+1 if len(prior) else 0
            if (k-start)*step<.14 or start*step>.25:
                continue
            right=min(onset-.055,b-.06)
            end=b
            if right-a<.06 or right<a+start*step+.04:
                continue
            if start:
                if not i or abs(words[i-1]["end"]-a)>.04 or words[i-1]["start"]>=a:
                    continue
                left=(lo+start)*step+.035
                adjusted[i-1]=dict(adjusted[i-1],end=left)
            adjusted[i]=dict(w,start=right,end=end)
            break
    changes=[dict(index=i,word=w["text"],original=[w["start"],w["end"]],
                  adjusted=[v["start"],v["end"]]) for i,(w,v) in enumerate(zip(words,adjusted))
             if w!=v]
    return adjusted,changes


class AcousticContext(JoinReview):
    def context(self,a,b):
        from bisect import bisect_left
        import re
        state=super().context(a,b)
        if state!="unknown":
            return state
        i,j=bisect_left(self.times,a),bisect_left(self.times,b)
        if i<3 or j+3>len(self.words):
            return state
        if not re.search(r'[.!?…][”»"’)]*$',self.words[i-1]["text"].strip()):
            return state
        key=tuple(w["norm"] for w in self.words[i-3:i]+self.words[j:j+3])
        return "sentence" if self.book.note_joins.get(key)==1 else state


class AcousticReview:
    """Keep the original group model's inputs and use updated times only for joins."""
    def __init__(self,words,book,audio):
        self.original=JoinReview(words,book)
        adjusted,self.changes=onsets(words,*energy(audio))
        self.updated=AcousticContext(adjusted,book)
        self.starts={}
        self.ends={}
        for field,index,lookup in [("start",0,self.starts),("end",1,self.ends)]:
            counts=Counter(w[field] for w in words)
            for c in self.changes:
                t=c["original"][index]
                if counts[t]==1:
                    lookup[t]=c["adjusted"][index]

    def span(self,span):
        a,b=span
        return [self.starts.get(a,a),self.ends.get(b,b)]

    def refine(self,audio,cut,span,keep=None):
        old=self.original.refine(audio,cut,span,keep)
        if old["status"]=="sentence":
            return dict(old,timing="original")
        new=self.updated.refine(audio,cut,self.span(span),self.span(keep) if keep else None)
        if new["status"]=="sentence" or (old["seconds"] is None and new["seconds"]):
            return dict(new,timing="acoustic")
        return dict(old,timing="original")
