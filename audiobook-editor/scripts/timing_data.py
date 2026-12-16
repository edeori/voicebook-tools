"""Generate signed labels with timestamps on both sides of each acoustic pause."""
import sys,json,shutil
from pathlib import Path
import numpy as np
import soundfile as sf
from audiobook_editor.benchmark import read,digest
from audiobook_editor.pause_adapt import candidates
from audiobook_editor.word_timing import energy
from desktop_audit import reference
from desktop_feedback import transcripts
from pause_audit import shift
from all_books import examples
from audiobook_editor.neural import features
from audiobook_editor.navigation import pdf_index


def progress(root,percent,phase,detail,result="Aktív modell · Model-3"):
    dest=root/"progress.json"
    temp=dest.with_suffix(".tmp")
    temp.write_text(json.dumps(dict(percent=percent,phase=phase,detail=detail,result=result)))
    temp.replace(dest)


def prepare(root,old,hoseg):
    w=root.parent
    q=w/"Onharckep"
    local=Path(__file__).resolve().parents[2]/"models"
    for name in ("Model-3","Model-4"):
        if not (root/name).exists():
            shutil.copytree(local/name,root/name)
        for file in (local/name).iterdir():
            assert digest(file)==digest(root/name/file.name)
    base=read(w/"data/index.json")
    cache=transcripts(q)
    new=read(q/"manifest.json")
    for i,r in enumerate(new):
        src=Path(r["source"])
        r.update(song=str(next(src.parent.parent.glob("*.song"))),split="test" if i>=9 else "dev" if i>=7 else "train")
    items=base+new
    ref={}
    for title in sorted(set(r['book'] for r in items)):
        entries=[r for r in items if r['book']==title]
        src=[Path(r['source']) for r in entries]
        song=Path(entries[0]["song"])
        ref[title]=reference(song,src,within_song=True)
        for r in entries:
            if "labels" in r:
                assert read(Path(r["labels"]))["checks"]["song_sha256"]==digest(song)
        print(title,len(src),flush=True)
    (root/"files").mkdir(exist_ok=True)
    index=[]
    for i,item in enumerate(items):
        src=Path(item['source'])
        title=item['book']
        dest=root/"files"/(title+"-"+src.stem+".json")
        progress(root,4+26*i/len(items),"Kézi idővonalak · "+str(i+1)+"/68",src.name)
        if not dest.exists():
            if title=="Onharckep":
                tr=cache[src.resolve()]
                checks=read(q/"references.json")[src.name]
            else:
                tr=(hoseg if title=="Hoseg" else old)/"atirat"/(src.stem+".json")
                checks=read(Path(item["labels"]))["checks"]
            words=read(tr)["words"]
            options=candidates(src,words)
            with sf.SoundFile(src) as f:
                power,step=energy(f)
            events=ref[title][src.name]
            assert events
            kept=checks["kept"]
            rows=[]
            for row in options:
                a,b=row["start"],row["end"]
                left,right=a-.015,b+.015
                if not all(any(x<=point<y for x,y in kept) for point in (left,right)):
                    continue
                x,y=shift(events,left),shift(events,right)
                if x is None or y is None or not -.001< b-a+y-x < 8:
                    continue
                delta=round(y-x,5)
                if delta<-(b-a)+.04 or delta>1.5:
                    continue
                safe=power[int(a/step):int(b/step)]<10**(-48/10)
                row.update(delta=delta,safe=bool(len(safe) and safe.all()))
                rows.append(row)
            if "file" in item:
                takes=read(Path(item["file"]))["takes"]
            else:
                book=pdf_index(next(src.parent.parent.parent.glob("*.pdf")))[0]
                takes=examples(words,features(src,words,book),checks)
            temp=dest.with_suffix(".tmp")
            temp.write_text(json.dumps(dict(rows=rows,takes=takes,tr=str(tr)),allow_nan=False))
            temp.replace(dest)
        data=read(dest)
        index.append(dict(book=title,source=str(src),file=dest.name,split=item["split"],
                          n=len(data["rows"]),takes=len(data["takes"])))
        print(i+1,src.name,len(data["rows"]),len(data["takes"]),flush=True)
    (root/"index.json").write_text(json.dumps(index,indent=2))
    progress(root,30,"Címkék elkészültek","68 fájl · tanítókészlet ellenőrzése")


if __name__=="__main__":
    prepare(*map(Path,sys.argv[1:]))
