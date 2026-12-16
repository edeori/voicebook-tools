"""Local 16 kHz log-mel features, aligned with the existing 100 ms grid."""
from pathlib import Path
import numpy as np
import soundfile as sf
import soxr

SCHEMA="logmel16k-32x5-v1"
BANDS=32
HOPS=5


def filters():
    points=700*np.expm1(np.linspace(np.log1p(50/700),np.log1p(7800/700),BANDS+2))
    freq=np.fft.rfftfreq(512,1/16000)[:,None]
    left=(freq-points[:-2])/(points[1:-1]-points[:-2])
    right=(points[2:]-freq)/(points[2:]-points[1:-1])
    weights=np.maximum(0,np.minimum(left,right))
    return (weights/weights.sum(axis=0)).astype("float32")


def extract(source,n):
    bank=filters()
    taper=np.hanning(400).astype("float32")
    data=[]
    with sf.SoundFile(source) as audio:
        for chunk in audio.blocks(blocksize=30*audio.samplerate,dtype="float32",always_2d=True):
            raw=soxr.resample(chunk.mean(axis=1),audio.samplerate,16000)
            count=len(raw)//1600
            if count==0:
                continue
            padded=np.pad(raw[:count*1600],(40,40))
            frames=np.lib.stride_tricks.sliding_window_view(padded,400)[::320]
            spec=np.abs(np.fft.rfft(frames*taper,n=512,axis=1))**2
            db=10*np.log10(1e-10+(spec.astype("float32")@bank))
            data.append(db.reshape(count,HOPS,BANDS))
    if not data:
        raise ValueError(f"No usable frames in {source}")
    mel=np.concatenate(data)
    if abs(len(mel)-n)>1 or not np.isfinite(mel).all():
        raise ValueError(f"Misaligned log-mel cache for {source}")
    if len(mel)<n:
        mel=np.concatenate([mel,mel[-1:]])
    return mel[:n].astype("float16")


def cached(source,n,folder):
    source=Path(source)
    stat=source.stat()
    key=f"{SCHEMA}:{source.resolve()}:{stat.st_size}:{stat.st_mtime_ns}:{n}"
    path=folder/(source.stem+".npz")
    if path.exists():
        with np.load(path) as f:
            if str(f["key"])!=key:
                raise ValueError(f"Stale log-mel cache: {path}")
            return f["mel"]
    mel=extract(source,n)
    folder.mkdir(exist_ok=True,parents=True)
    with path.open("xb") as f:
        np.savez(f,key=key,mel=mel)
    return mel


def combine(x,mel):
    if mel.shape != (len(x),HOPS,BANDS) or not np.isfinite(mel).all():
        raise ValueError("Invalid log-mel shape or values")
    return np.concatenate([x,mel.reshape(len(x),HOPS*BANDS)],axis=1)
