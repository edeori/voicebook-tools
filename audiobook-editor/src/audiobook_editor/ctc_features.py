"""CTC features at 10 Hz. No cut labels are used here."""
from pathlib import Path
import numpy as np
from .forced_alignment import align
from .manuscript import alignment

SCHEMA="ctc-hu-v1"
NAMES=["letter","separator","peak","onset","offset","pdf_char","asr_char","agreement"]


def aligned_words(logits,words,book,vocab):
    mapping=alignment(words,book)
    # Constrain the path to short transcript phrases. Unmatched takes must
    # remain in the transcript even when the manuscript contains only one copy.
    targets=[book[mapping[i]] if i in mapping else w["norm"] for i,w in enumerate(words)]
    tokens=[[vocab.get(c) for c in t.upper()] for t in targets]
    i=0
    last=-1
    while i<len(words):
        if not tokens[i] or None in tokens[i] or words[i]["end"]<=words[i]["start"]:
            i+=1
            continue
        j=i+1
        while j<min(i+5,len(words)) and tokens[j] and None not in tokens[j]:
            if (words[j]["start"]-words[j-1]["end"]>.65 or
                    words[j]["end"]-words[i]["start"]>5 or
                    words[j]["end"]<=words[j]["start"]):
                break
            j+=1
        first=max(last+1,int((words[i]["start"]-.4)*50),0)
        stop=min(len(logits),int((words[j-1]["end"]+.4)*50))
        labels=[]
        slices=[]
        for k in range(i,j):
            if k!=i:
                labels.append(vocab["|"])
            slices.append((len(labels),len(labels)+len(tokens[k])))
            labels.extend(tokens[k])
        path=align(logits[first:stop],labels)
        if path:
            for k,(lo,hi) in enumerate(slices,i):
                peaks=[first+(a+b)//2 for a,b in path[lo:hi]]
                hit=(logits[peaks].argmax(1)==tokens[k])
                if (hit.mean()<.75 or not hit[0] or not hit[-1]
                    or abs(peaks[0]/50-words[k]["start"])>.85
                    or abs(peaks[-1]/50-words[k]["end"])>.85):
                    continue
                last=peaks[-1]
                yield k,peaks,float(hit.mean()),k in mapping
        i=j


def make_features(logits,words,book,vocab,n):
    if not 0<=len(logits)-5*n<=6 or logits.shape[1]!=len(vocab) or not np.isfinite(logits).all():
        raise ValueError("Invalid CTC grid")
    x=np.zeros((n,len(NAMES)),dtype=np.float32)
    raw=logits[:n*5].astype("float32")
    ids=raw.argmax(1).reshape(n,5)
    x[:,0]=(ids>=5).mean(1)
    x[:,1]=(ids==vocab["|"]).mean(1)
    x[:,2]=(1/np.exp(raw-raw.max(1,keepdims=True)).sum(1)).reshape(n,5).mean(1)
    times=[]
    for i,peaks,confidence,pdf in aligned_words(logits,words,book,vocab):
        bins=np.minimum(np.array(peaks)//5,n-1)
        x[bins[0],3]=1
        x[bins[-1],4]=1
        x[bins,5 if pdf else 6]=1
        x[bins,7]=confidence
        times.append((i,peaks[0],peaks[-1],confidence,int(pdf)))
    return x,np.array(times,dtype="float64").reshape(-1,5)


def load_logits(folder):
    if not (folder/"done").exists():
        raise ValueError("Incomplete recording")
    paths=sorted(folder.glob("[0-9]*.npy"))
    if not paths or any(p.name!=f"{i*14:06}.npy" for i,p in enumerate(paths)):
        raise ValueError("Non-contiguous CTC files")
    return np.concatenate([np.load(p) for p in paths])


def load_features(path,source,tr,pdf,n):
    from .benchmark import digest
    with np.load(path) as a:
        x=a["x"]
        if (str(a["schema"])!=SCHEMA or str(a["tr"])!=digest(tr) or str(a["pdf"])!=digest(pdf)
            or not Path(str(a["source"])).samefile(source)
            or tuple(a["stamp"])!=(source.stat().st_size,source.stat().st_mtime_ns)
            or x.shape!=(n,len(NAMES)) or not np.isfinite(x).all()):
            raise ValueError(f"Stale alignment features for {source}")
        return x
