"""Inference for Keras reset-after BiGRU and the dense pause classifier."""
import numpy as np


def sigmoid(x):
    return 1/(1+np.exp(-np.clip(x,-40,40)))


def scores(x,weights):
    fw,fr,fb,bw,br,bb,out,bias=[np.asarray(w,dtype=np.float32) for w in weights]
    def gru(x,kernel,recurrent,b):
        state=np.zeros((len(x),recurrent.shape[0]),np.float32)
        seq=[]
        for step in (x@kernel+b[0]).transpose(1,0,2):
            z,r,h=np.split(step,3,axis=-1)
            u,v,w=np.split(state@recurrent+b[1],3,axis=-1)
            gate=sigmoid(z+u)
            state=gate*state+(1-gate)*np.tanh(h+sigmoid(r+v)*w)
            seq.append(state)
        return np.stack(seq,axis=1)
    both=np.concatenate([gru(x,fw,fr,fb),gru(x[:,::-1],bw,br,bb)[:,::-1]],axis=-1)
    return sigmoid(both@out+bias)[:,:,0]


def confirmed(path,words,book,choices,params):
    from .neural import features
    from .take_groups import groups,sequence,prefer_last
    if not choices:
        return []
    x=features(path,words,book)
    batch=[]
    candidates=[]
    for group in groups(words):
        seq=sequence(group,x)
        if seq is None or len(seq)>10 or group["length"]<3:
            continue
        z=(seq-np.asarray(params["mean"]))/np.asarray(params["std"])
        batch.append(np.pad(z,((0,10-len(z)),(0,0))))
        candidates.append(group)
    approved=set()
    if batch:
        for g,s in zip(candidates,scores(np.asarray(batch,np.float32),params["weights"])):
            spans=g["spans"]
            if prefer_last(s[:len(spans)],params["threshold"])==len(spans)-1:
                approved.update((a[0],spans[-1][0]) for a in spans[:-1])
    return [c for c in choices if (words[c["word_start"]]["start"],words[c["restart"]]["start"]) in approved]
