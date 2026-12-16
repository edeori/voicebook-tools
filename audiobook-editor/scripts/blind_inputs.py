"""Prepare a new book without opening any manual edits or mixdowns."""
import sys,json,time
from pathlib import Path
import soundfile as sf
from audiobook_editor.benchmark import read


def inventory(folder,root):
    root.mkdir(exist_ok=True,parents=True)
    sources=sorted(folder.glob("[0-9]*.wav"),key=lambda p:int(p.stem.split("_")[0]))
    rows=[dict(source=str(p.resolve()),seconds=sf.info(p).duration,book=root.name,
               stamp=[p.stat().st_size,p.stat().st_mtime_ns]) for p in sources]
    dest=root/"manifest.json"
    if not rows or (dest.exists() and read(dest)!=rows):
        raise ValueError("Missing or changed input")
    dest.write_text(json.dumps(rows,ensure_ascii=False,indent=2))
    print(len(rows),sum(i["seconds"] for i in rows)/3600,flush=True)


def process(mode,root,model):
    if mode=="ctc":
        import ctc_stream
        ctc_stream.BEGIN=time.monotonic()
        network=ctc_stream.HungarianCTC(model)
    elif mode in ("asr","long"):
        from corpus_asr import collect
        (root/"atirat").mkdir(exist_ok=True)
    else:
        raise ValueError(mode)
    for row in read(root/"manifest.json"):
        src=Path(row["source"])
        if row["stamp"]!=[src.stat().st_size,src.stat().st_mtime_ns]:
            raise ValueError(src)
        if mode=="ctc":
            ctc_stream.stream(src,network,root/"logits"/src.stem)
        else:
            collect(row,root,min_pause=1.8 if mode=="long" else .5)


if __name__=="__main__":
    if sys.argv[1]=="init":
        inventory(*map(Path,sys.argv[2:]))
    else:
        process(sys.argv[1],*map(Path,sys.argv[2:]))
