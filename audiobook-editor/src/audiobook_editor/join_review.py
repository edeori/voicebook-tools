"""Conservative source-time join proposals. Never modify Studio One events."""
import re
import unicodedata
from bisect import bisect_left,bisect_right
from collections import defaultdict
import numpy as np
from .normalization import normalize_token
from .reference import extract_text


class Manuscript:
    def __init__(self,path):
        text=unicodedata.normalize("NFKC",extract_text(path))
        tokens=list(re.finditer(r"[^\W_]+",text))
        self.index=defaultdict(list)
        self.ends=set()
        self.note_joins=defaultdict(int)
        self.words=[normalize_token(t.group()) for t in tokens]
        for j in range(1,len(tokens)):
            gap=text[tokens[j-1].end():tokens[j].start()]
            # A bare exclamation mark also represents a space in one print PDF.
            if re.search(r"[.?…]|!\s",gap) and tokens[j].group()[0].isupper():
                self.ends.add(j)
            # Printed note number glued to punctuation, e.g. "szó.221 A".
            # Only the optional acoustic reviewer uses this six-word anchor.
            if (j>=3 and j+3<len(tokens) and re.fullmatch(r'[”»"]?[.!?]',gap)
                and re.fullmatch(r'[0-9]{1,3}',tokens[j].group())
                and tokens[j+1].group()[0].isupper()
                and text[tokens[j].end():tokens[j+1].start()].isspace()):
                key=tuple(self.words[j-3:j]+self.words[j+1:j+4])
                self.note_joins[key]+=1
            if j>=2 and j+1<len(tokens):
                self.index[tuple(self.words[j-2:j+2])].append(j)


class JoinReview:
    def __init__(self,words,book):
        self.words=sorted([w for w in words if w["end"]>w["start"]],key=lambda w:w["start"]+w["end"])
        self.times=[(w["start"]+w["end"])/2 for w in self.words]
        intervals=sorted((w["start"],w["end"]) for w in self.words)
        self.starts=[s for s,e in intervals]
        self.ends=np.maximum.accumulate([e for s,e in intervals])
        self.book=book

    def inside(self,t):
        i=bisect_left(self.starts,t)-1
        return i>=0 and self.ends[i]>t

    def context(self,a,b):
        i=bisect_left(self.times,a)
        j=bisect_left(self.times,b)
        if i<2 or j+2>len(self.words):
            return "unknown"
        left=self.words[i-2:i]
        right=self.words[j:j+2]
        positions=self.book.index.get(tuple(w["norm"] for w in left+right),[])
        if len(positions)!=1:
            return "unknown"
        pdf=positions[0] in self.book.ends
        asr=bool(re.search(r'[.!?…][”»"’)]*$',left[-1]["text"].strip()))
        if pdf!=asr:
            return "disagree"
        return "sentence" if pdf else "internal"

    def quiet(self,audio,t):
        rate=audio.samplerate
        start=max(0,round((t-.40)*rate))
        audio.seek(min(start,len(audio)))
        signal=audio.read(round(.80*rate),always_2d=True)
        half=round(.03*rate)
        power=np.r_[0,np.cumsum((signal**2).mean(axis=1))]
        choices=[]
        for k in range(-35,36):
            s=round((t+k*.01)*rate)
            u=s-start
            if u<half or u+half>len(signal) or self.inside(s/rate):
                continue
            if (power[u+half]-power[u-half])/(2*half)<=10**(-48/10):
                choices.append(s/rate)
        return choices

    def refine(self,audio,cut,span,keep=None):
        from .take_groups import boundary_safe
        choices=[]
        for t in cut:
            best={}
            for s in sorted(self.quiet(audio,t),key=lambda v:abs(t-v)):
                best.setdefault(bisect_left(self.times,s),s)
            choices.append(best.values())
        candidates=[]
        for a in choices[0]:
            for b in choices[1]:
                if not (a<=span[0] and b>=span[1]):
                    continue
                if keep is not None and not boundary_safe(span,[a,b],keep,len(audio)/audio.samplerate):
                    continue
                state=self.context(a,b)
                if state in ("sentence","internal"):
                    candidates.append((state!="sentence",abs(a-cut[0])+abs(b-cut[1]),a,b,state))
        if not candidates:
            return dict(status="unverified",seconds=None)
        _,_,a,b,state=min(candidates)
        return dict(status=state,seconds=[a,b])
