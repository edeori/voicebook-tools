"""Re-align the surviving transcript after the edit plan, before any audio export."""
from bisect import bisect_right
from itertools import pairwise
from .manuscript import alignment


def guard(words,book,numbers,cuts,rate):
    """Roll back whole decisions when a previously anchored word disappears.

    The word centre is used because Whisper word boundaries often include silence.
    A cut is never inserted by this pass. Only verified losses attributable to
    deletions can veto a decision; ambiguous transcript holes are reported.
    """
    if not words or not book:
        raise ValueError("Transcript and manuscript required for coverage guard")
    source=alignment(words,book)
    if len(source)<max(3,len(words)*.45):
        raise ValueError("Insufficient alignment for coverage guard")
    centres=[(w["start"]+w["end"])*.5*rate for w in words]
    current=sorted(cuts,key=lambda c:c["start_sample"])
    veto=[]
    # Two individually plausible deletions can leave just the middle of a word.
    # Roll back both sides before checking manuscript coverage again.
    fragments={}
    for k,(left,right) in enumerate(pairwise(current)):
        a,b=left["end_sample"]/rate,right["start_sample"]/rate
        if b<a:
            raise ValueError("Overlapping cuts in coverage guard")
        if b-a>.35:
            continue
        for word in words:
            if word["start"]+.04<=a and b+.04<=word["end"]:
                fragments[k]=fragments[k+1]=word["norm"]
                break
    for k,token in fragments.items():
        veto.append(dict(cut=current[k],positions=[],text=token,
                         reason="A két vágás között csak szótöredék maradna"))
    current=[c for k,c in enumerate(current) if k not in fragments]
    while True:
        starts=[c["start_sample"] for c in current]
        removed={}
        survivors=[]
        for i,t in enumerate(centres):
            k=bisect_right(starts,t)-1
            if k>=0 and t<current[k]["end_sample"]:
                removed[i]=k
            else:
                survivors.append(words[i])
        final=alignment(survivors,book) if removed else source
        covered=set(final.values())
        lost={}
        for i,k in removed.items():
            pos=source.get(i)
            if pos is not None and pos not in covered:
                lost.setdefault(k,[]).append(pos)
        if not lost:
            break
        for k,positions in lost.items():
            veto.append(dict(cut=current[k],positions=positions,
                             text=" ".join(book[j] for j in positions),
                             reason="A vágás után eltűnne a könyvhöz illesztett szöveg"))
        current=[c for k,c in enumerate(current) if k not in lost]
    # Internal gaps only. Printed headers and ASR errors can cause false warnings.
    holes=[]
    for (i,p),(j,q) in pairwise(final.items()):
        if (q-p>=6 and j==i+1 and final.get(i-1)==p-1 and final.get(j+1)==q+1
                and p>0 and q+1<len(book)):
            holes.append(dict(source_seconds=survivors[j]["start"],reference=p+1,
                              page=numbers[p+1] if numbers else None,count=q-p-1,
                              excerpt=" ".join(book[p+1:min(q,p+13)])))
    return current,dict(matched_before=len(set(source.values())),matched_after=len(covered),
                        unmatched_after=len(set(source.values())-covered),veto=veto,possible_gaps=holes)
