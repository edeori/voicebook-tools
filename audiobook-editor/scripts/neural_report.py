"""Audit audio lost to false cuts, independently of training features."""
import csv,json,sys
from pathlib import Path
from zipfile import ZipFile
import numpy as np
import soundfile as sf
from score_song import events,intersections,merge_intervals,score,compare,excerpts,xml
from trial_report import verify


def audit(item,project):
    source=Path(item["source"])
    checks=json.loads(Path(item["labels"]).read_text())["checks"]
    seq=events(project,source,False)
    kept=merge_intervals((a,b) for _,a,b in seq)
    cuts=[(b,c) for (_,b),(c,_) in zip([(0,0)]+kept,kept+[(item["seconds"],item["seconds"])])]
    with sf.SoundFile(source) as audio:
        rate=audio.samplerate
        hop=round(rate*.01)
        for label,regions in [("téves kivágás",intersections(cuts,checks["kept"])),
                              ("bent maradt",intersections(kept,checks["gaps"]))]:
            for a,b in regions:
                count=(round(b*rate)-round(a*rate))//hop
                if count<1:
                    continue
                audio.seek(round(a*rate))
                signal=audio.read(count*hop,always_2d=True)
                rms2=(signal.reshape(count,-1)**2).mean(axis=1)
                active=float(np.sum(rms2>=10**(-45/10))*.01)
                t,x,y=min(seq,key=lambda e:max(0,e[1]-a,a-e[2]))
                yield [source.stem,label,round(t+max(0,min(a,y)-x),3),round(a,3),round(b,3),round(b-a,3),round(active,3)]


def report(d,out):
    metrics=json.loads((out/"metrics.json").read_text())
    items={Path(i["source"]).stem:i for i in json.loads((d/"manifest.json").read_text())}
    main=out/"Hideg-1-3.song"
    marks=verify(main)
    lines=["# TensorFlow-vágó · 2026. december 14.",
           "A háló 27 fájlon tanult, két további fájlon választottam ki a modellt és a küszöböket. A három próba- és két kontrollfelvétel nem szerepelt ezekben a lépésekben. A két felolvasó más felvételeit látta a háló. Az eredmény új hangra még nem igazolt.",
           "A 100 ms-os bemenet 30 jellemzője a hangból, a Whisper időbélyeges szavaiból és a PDF szövegéhez való illeszkedésből készül. A hat konvolúciós réteg az előző és következő hangrészeket is figyelembe veszi. Három kimenet jelzi a törlendő szakaszt és a két határt. A vágást a közelben talált halk pontokhoz igazítjuk.",
           "A Studio One-projektek szerkeszthető eseményeit forrásidőben vetettem össze a kézi .song és a hozzá tartozó hangexport egyező szakaszaival. A bizonytalan címkék kimaradtak. Az időegyezés a közösen megtartott és közösen kivágott idő együttes aránya. A pontosság azt mutatja, az automata által kivágott időből mennyit vágott ki a kézi változat is. A lefedettség azt mutatja, a kézzel kivágott időből mennyit vett ki a modell. A vágásegyezés mindkét határra külön legfeljebb 150 ms eltérést enged.",
           "Az aktív veszteség a tévesen kivágott idő −45 dBFS RMS feletti része 10 ms-os ablakokban. Ez kockázati jelzés, beszédet és zajt is tartalmazhat. A mérés nem helyettesíti a meghallgatást.", "",
           "| Felvétel | Időegyezés % | Pontosság % | Lefedettség % | Téves kivágás s | Ebből aktív s | Bent maradt s | Egyező vágások |",
           "|---|---:|---:|---:|---:|---:|---:|---:|"]
    def line(name,rows,active):
        a,b,c,l,m,n,k=score(rows)
        return f"| {name} | {a} | {b} | {c} | {l} | {active:.2f} | {m} | {n}/{k} |"
    all_diffs=[]
    windows=[]
    pilot=[items[r["name"]] for r in metrics["Hideg-1-3"]["rows"]]
    old=out.parent/"Teszt-2026-12-14/StudioOne/Teljes.song"
    if old.exists():
        active=sum(r[-1] for i in pilot for r in audit(i,old) if r[1]=="téves kivágás")
        lines.append(line("Korábbi Teljes, három fájl",[compare(i,old) for i in pilot],active))
    for name,obj in metrics.items():
        total=0
        for idx,r in enumerate(obj["rows"]):
            diffs=list(audit(items[r["name"]],out/(name+".song")))
            all_diffs.extend([[name,*row] for row in diffs])
            active=sum(row[-1] for row in diffs if row[1]=="téves kivágás")
            total+=active
            lines.append(line(r["name"],[r],active))
            if name=="Hideg-1-3":
                for kind in ("téves kivágás","bent maradt"):
                    row=max((u for u in diffs if u[1]==kind),key=lambda u:(u[-1],u[-2]),default=None)
                    if row and row[-1]>.1:
                        windows.append((idx,max(0,int(row[3])-12),min(int(row[4])+13,int(pilot[idx]["seconds"]))))
        if len(obj["rows"])>1:
            lines.append(line("TensorFlow, három fájl",obj["rows"],total))
    lines+=["","A régi modell az első három fájlt az alaptanítás során már látta. Az új modell ezeket teljesen kihagyta. A kontrollok ugyanazon könyvek más fejezetei.",
            "A Légy az Őrangyalom kontrollja fejezet közben kezdődik, ezért a fájl elején nincs igazolt fejezetcím. A 18. fejezetet a 312. oldalon felismerte a program.",
            "","## Hideg polgárháború – időzítés a kész .song fájlban","",*marks,"",
            "Az AB-reszletek.song a korábbi hét összehasonlítási ablakot tartalmazza. Az AB-kockazat.song a legnagyobb aktív eltéréseket mutatja az alábbi forrásidőkben. Mindkét fájlban először a kézi, majd a gépi események szólnak azonos forrásablakból, az eredeti effektlánc és hangerőgörbék nélkül.",""]
    lines.extend(f"- {pilot[i]['source'].split('/')[-1]} · {a}–{b} s" for i,a,b in windows)
    risk=out/"AB-kockazat.song"
    if not risk.exists():
        excerpts(pilot,main,windows,risk)
    for project in [risk,out/"AB-reszletek.song"]:
        with ZipFile(project) as z:
            assert z.testzip() is None
            doc=xml(z,"Song/song.xml")
            assert all(list(t.iter("AudioEvent")) for t in doc.iter("MediaTrack"))
    with (out/"Elteresek.csv").open("w",encoding="utf-8-sig") as f:
        writer=csv.writer(f,delimiter=";")
        writer.writerow(["Projekt","Fájl","Típus","Projektidő s","Forrástól s","Forrásig s","Hossz s","Aktív s"])
        writer.writerows(sorted(all_diffs,key=lambda r:-r[-1]))
    (out/"Riport.md").write_text("\n\n".join(lines[:4])+"\n"+"\n".join(lines[4:])+"\n")


if __name__=="__main__":
    report(*map(Path,sys.argv[1:3]))
