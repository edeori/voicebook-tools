"""Conservative second pass over vetoed TCN proposals, in original source time."""
from bisect import bisect_left, bisect_right
from collections import Counter
from rapidfuzz.distance import Levenshtein, LCSseq
from .manuscript import alignment


def choose(options):
    """Weighted interval scheduling. Reserve each replacement as well as the deleted take."""
    seq=sorted(options,key=lambda o:o["reserve_until"])
    ends=[o["reserve_until"] for o in seq]
    best=[0.]
    trace=[]
    for i,op in enumerate(seq):
        k=bisect_right(ends,op["start"],0,i)
        cost=best[k]+op["benefit"]
        trace.append(k if cost>best[-1] else None)
        best.append(max(cost,best[-1]))
    selected=[]
    i=len(seq)
    while i:
        k=trace[i-1]
        if k is None:
            i-=1
        else:
            selected.append(seq[i-1])
            i=k
    return selected[::-1]


def plan(words,book,approved,review):
    # Work on the text that survives the first pass. Do not select a replacement
    # already removed elsewhere, even if its centre falls outside the deletion.
    approved=sorted(approved)
    ends=[b for a,b in approved]
    def intact(w):
        j=bisect_right(ends,w["start"])
        return j==len(approved) or approved[j][0]>=w["end"]
    words=sorted((w for w in words if intact(w)),key=lambda w:w["start"]+w["end"])
    times=[(w["start"]+w["end"])/2 for w in words]
    text=[w["norm"] for w in words]
    mapping=alignment(words,book)
    occurrences=Counter(zip(book,book[1:],book[2:],book[3:]))
    options=[]
    for r in review:
        a,b=r["start"],r["end"]
        i,j=bisect_left(times,a),bisect_left(times,b)
        n=j-i
        if n<4 or n>40 or j+4>len(words) or words[j]["start"]<b-.25:
            continue
        if words[j]["start"]-b>2 or (i and words[i-1]["end"]>a+.1):
            continue
        left=text[i:j]
        # Require a unique common four-word anchor, and a continuing take on the right.
        if left[:4]!=text[j:j+4] or occurrences[tuple(left[:4])]!=1:
            continue
        anchors=[mapping[k]-(k-j) for k in range(j,min(len(words),j+min(n,8))) if k in mapping]
        if not anchors:
            continue
        pos,count=Counter(anchors).most_common(1)[0]
        if count<3 or pos<0 or book[pos:pos+4]!=left[:4]:
            continue
        # Reject local written repetitions, including inexact copies of the phrase.
        if any(book[k:k+3]==left[:3] for k in range(max(0,pos-2*n),pos+2*n+1) if k!=pos):
            continue
        right=text[j:j+n]
        expected=book[pos:pos+n]
        if len(right)!=n or len(expected)!=n:
            continue
        if Levenshtein.distance(right,expected)>n//5:
            continue
        if Levenshtein.distance(left,right)>max(1,n//4):
            continue
        if Levenshtein.distance(right,expected)>Levenshtein.distance(left,expected):
            continue
        # A local subsequence comparison guards text coverage independent of which
        # take the monotone anchor alignment happened to prefer.
        window=book[max(0,pos-8):pos+n+8]
        prior=text[max(0,i-8):i]
        tail=text[j:j+n+8]
        if LCSseq.similarity(prior+tail,window)<LCSseq.similarity(prior+left+tail,window):
            continue
        if any(k in mapping and not pos<=mapping[k]<pos+n for k in range(i,j)):
            continue
        options.append(dict(start=a,end=b,reserve_until=words[j+n-1]["end"],
                            reference=pos,words=n,benefit=n-1-Levenshtein.distance(right,expected),
                            reason="Egyedi könyvbeli szöveg, megmaradó ismételt felmondás"))
    selected=choose(options)
    keys={(r["start"],r["end"]) for r in selected}
    return selected,[r for r in review if (r["start"],r["end"]) not in keys]


def consensus(words,book,approved,review,probability,active,threshold):
    """Admit a vetoed interval only with model agreement and surviving book anchors."""
    import numpy as np
    from .neural import HZ
    seq=sorted(approved)
    ends=[b for a,b in seq]
    def intact(w):
        j=bisect_right(ends,w["start"])
        return j==len(seq) or seq[j][0]>=w["end"]
    words=sorted((w for w in words if intact(w)),key=lambda w:w["start"]+w["end"])
    text=[w["norm"] for w in words]
    times=[(w["start"]+w["end"])/2 for w in words]
    mapping=alignment(words,book)
    proposals=[]
    reasons={}
    for candidate in review:
        a,b=candidate["start"],candidate["end"]
        lo,hi=round(a*HZ),round(b*HZ)
        p=probability[lo:hi][active[lo:hi]]
        if not len(p) or p.mean()<threshold or p.min()<.60:
            reasons[a]="Bizonytalan második modell"
            continue
        i,j=bisect_left(times,a),bisect_left(times,b)
        prior=next((k for k in range(i-1,max(-1,i-7),-1) if k in mapping),None)
        following=next((k for k in range(j,min(len(words)-2,j+6))
                        if k in mapping and mapping.get(k+1)==mapping[k]+1
                        and mapping.get(k+2)==mapping[k]+2),None)
        if prior is None or following is None or j==i:
            reasons[a]="Hiányos szövegillesztés"
            continue
        # Do not rely on evidence stitched across a previous cut. Competing
        # readings separated by an edit can differ in delivery despite equal text.
        if (j-i < 2 or words[j]["start"]-b > 2
            or any(left < words[following+2]["end"] and right > words[prior]["start"]
                   for left,right in seq)):
            reasons[a]="Rövid vagy másik vágástól függő újramondás"
            continue
        start,stop=mapping[prior],mapping[following]+3
        if not 4<=stop-start<=60:
            reasons[a]="Bizonytalan könyvpozíció"
            continue
        expected=book[start:stop]
        before=text[prior:i]
        after=text[j:following+3]
        # All matched tokens between two anchors must survive the deletion.
        original=text[prior:following+3]
        if (LCSseq.similarity(before+after,expected)<LCSseq.similarity(original,expected)
            or Levenshtein.distance(before+after,expected)>max(1,len(expected)//6)):
            reasons[a]="Szövegvesztés veszélye"
            continue
        proposals.append(dict(start=a,end=b,reserve_until=words[following+2]["end"],
            benefit=float(p.mean())*len(p),reference=start,score=float(p.mean()),
            reason="Két modell egyezése és megmaradó könyvszöveg"))
    chosen=choose(proposals)
    used={r["start"] for r in chosen}
    return chosen,[dict(r,reason=reasons.get(r["start"],"Átfedő felmondás"))
                   for r in review if r["start"] not in used]
