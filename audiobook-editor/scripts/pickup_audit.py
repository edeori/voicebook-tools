"""Explain existing pickup markers without changing the Studio One project."""
import csv,itertools,sys
from pathlib import Path
import numpy as np
from collections import Counter
from audiobook_editor.benchmark import read


def norm(text):
    return "".join(c for c in text.casefold() if c.isalpha())


def clock(sec):
    ms=round(sec*1000)
    return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02}.{ms%1000:03}"


def audit(root,model):
    vocab={v:k for k,v in read(model/"vocab.json").items()}
    output=[]
    counts=Counter()
    for source,part in itertools.groupby(read(root/"Hoseg.edl.json")["pickups"],key=lambda p:p["source"]):
        folder=root/"logits"/Path(source).stem
        letters=[]
        for path in sorted(folder.glob("[0-9]*.npy")):
            if not path.stem.isdigit():
                continue
            prev=None
            for i,k in enumerate(np.load(path).argmax(1)):
                if k!=prev and vocab[k].isalpha():
                    letters.append((int(path.stem)+i*.02,vocab[k].casefold()))
                prev=k
        for p in part:
            start,end=p["source_seconds"],p["end_seconds"]
            left,rest=p["context"].split("[")
            right=rest.split("]")[1]
            prefix,suffix=norm(left)[-4:],norm(right)[:4]
            segment="".join(c for t,c in letters if start-2<t<end+2)
            matches=[]
            for key,tag in [("expected","PDF"),("transcript","Whisper")]:
                target=prefix+norm(p[key])+suffix
                if len(prefix)==len(suffix)==4 and segment.count(target)==1:
                    matches.append(tag)
            verdict=matches[0] if len(matches)==1 else "bizonytalan"
            counts[verdict]+=1
            output.append([p["id"],clock(p["project_seconds"]),source,clock(start),p["page"],
                           p["expected"],p["transcript"],p["context"],verdict])
    with (root/"Marker-magyarazat.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.writer(stream,delimiter=";")
        writer.writerow(["Azonosító","Projektidő","Forrás","Forrásidő","Oldal","PDF","Whisper",
                         "Könyvbeli környezet","A második felismerő ezzel egyezik"])
        writer.writerows(output)
    print(counts,output[1],output[2])


if __name__=="__main__":
    audit(*map(Path,sys.argv[1:]))
