"""Transcribe the verified correction events together in chronological order."""
import sys,json
from pathlib import Path
import numpy as np
import soundfile as sf
import soxr
from audiobook_editor.benchmark import read
from audiobook_editor.asr import MODELS


def run(folder):
    import mlx_whisper
    for book,rows in read(folder/"replacements.json").items():
        for i,row in enumerate(rows):
            dest=folder/f"{book}-{i+1}.json"
            if dest.exists() or not all(c["verified"] for c in row["chunks"]):
                continue
            parts=[]
            for c in row["chunks"]:
                with sf.SoundFile(c["source"]) as f:
                    f.seek(round(c["offset"]*f.samplerate))
                    x=f.read(round((c["end"]-c["t"])*f.samplerate),always_2d=True,dtype="float32")
                    parts.append(soxr.resample(x.mean(1),f.samplerate,16000))
            audio=np.pad(np.concatenate(parts),(4000,4000))
            result=mlx_whisper.transcribe(audio,language="hu",condition_on_previous_text=False,
                                          path_or_hf_repo=MODELS["large-v3"],verbose=None)
            dest.write_text(json.dumps(dict(**row,corrected=result["text"]),ensure_ascii=False,indent=2))
            print(dest.name,flush=True)


if __name__=="__main__":
    run(Path(sys.argv[1]))
