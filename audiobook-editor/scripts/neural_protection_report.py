"""Audit protected exports against the preceding run and the verified reference."""
import csv,json,sys
from pathlib import Path
from neural_report import audit
from score_song import events,intersections,merge_intervals,length,excerpts
from trial_report import verify


def read(p):
    return json.loads(p.read_text())


def losses(item,project):
    source=Path(item["source"])
    edits=events(project,source,False)
    kept=merge_intervals((a,b) for _,a,b in edits)
    gaps=[(b,c) for (_,b),(c,_) in zip([(0,0)]+kept,kept+[(item["seconds"],item["seconds"])])]
    return intersections(gaps,read(Path(item["labels"]))["checks"]["kept"])


def report(d,out,old):
    items={Path(i["source"]).stem:i for i in read(d/"manifest.json")}
    lines=["# TensorFlow · A megtartandó hang védelme","",
           "A régi hálót 30 felvétellel továbbtanítottam. A három próbaanyagnál az előző projekt ténylegesen kivágott, kézzel megtartott részei kaptak többletsúlyt. A többi tanítófájlon a korábbi háló hibás előrejelzéseit használtam. A bizonytalan címkék nem számítottak. A modell kiválasztása két külön fejlesztési fájlon történt, két másik felvétel kontroll maradt.",
           "A két változat ugyanazt a hálót használja. A szigorú beállítás a PDF-hez illeszkedő szavak és az alacsony bizonyosságú hangok környezetében is elveti a vágást. A Kontextus változat rövid szóegyezést megenged, ha az ismétlésre erősebb jel utal.",
           "Az első három felvétel immár tanítóanyag. A kontrollok ugyanazon felolvasók más fájljai. A kontrolleredmények ismert mintákon végzett összehasonlítások, új felolvasóra nem adnak garanciát.",
           "A téves kivágás a kézzel megtartott, de automatikusan eltávolított ellenőrzött forrásidő. Az aktív rész a −45 dBFS RMS küszöböt elérő 10 ms-os ablakok ideje, nem beszédazonosítás. A bent maradt idő a kézzel kivágott, de géppel megtartott rész. A lefedettség azt mutatja, a kézi kivágás mekkora hányadát sikerült reprodukálni.","",
           "| Projekt | Változat | Téves kivágás s | Ebből aktív s | Bent maradt s | Lefedettség % | Korábbi téves vágásból visszaállt s | Új téves kivágás s |",
           "|---|---|---:|---:|---:|---:|---:|---:|"]
    for folder,label in [(old,"Korábbi"),(out,"Szigorú"),(out/"Kontextus","Kontextus")]:
        review=[]
        reasons=read(folder/"review.json") if folder!=old else {}
        for name,obj in read(folder/"metrics.json").items():
            project=folder/(name+".song")
            active=recovered=new=0
            for row in obj["rows"]:
                item=items[row["name"]]
                active+=sum(r[-1] for r in audit(item,project) if r[1]=="téves kivágás")
                if folder==old:
                    continue
                prev=losses(item,old/project.name)
                now=losses(item,project)
                common=length(intersections(prev,now))
                recovered+=length(prev)-common
                new+=length(now)-common
                seq=events(project,Path(item["source"]),False)
                for r in reasons[row["name"]]:
                    t,x,y=min(seq,key=lambda e:max(0,e[1]-r["start"],r["start"]-e[2]))
                    review.append([name,row["name"],round(t+max(0,min(r["start"],y)-x),3),r["start"],r["end"],r["reason"]])
            _,_,recall,lost,missed,_,_=obj["score"]
            lines.append(f"| {name} | {label} | {lost} | {active:.2f} | {missed} | {recall} | "+
                         ("– | – |" if folder==old else f"{recovered:.2f} | {new:.2f} |"))
        if folder!=old:
            verify(folder/"Hideg-1-3.song")
            with (folder/"Ellenorizendo.csv").open("w",encoding="utf-8-sig") as f:
                w=csv.writer(f,delimiter=";")
                w.writerow(["Projekt","Fájl","Projektidő s","Forrás kezdete s","Forrás vége s","Megtartás oka"])
                w.writerows(review)
    lines+=["","A két új háromsávos projektben a fejezetköz 4,5 + 0,5 s, a címek után 3 s csendet mértem. Az Őrangyal kontroll fájlja fejezet közben kezdődik, az első cím a 312. oldalon található.",
            "A Hibak-AB.song a korábbi téves kivágások körüli ablakokat tartalmazza. Páronként a kézi vágás és a szigorú változat követi egymást, eredeti effektlánc és hangerőgörbék nélkül. Az Ellenorizendo.csv a védelem miatt bent hagyott javaslatokhoz ad projektidőt. A teszt programozott, meghallgatás nélkül."]
    (out/"Riport.md").write_text("\n".join(lines)+"\n")
    pilot=[items[r["name"]] for r in read(old/"metrics.json")["Hideg-1-3"]["rows"]]
    windows=[]
    for i,item in enumerate(pilot):
        wrong=[r for r in audit(item,old/"Hideg-1-3.song") if r[1]=="téves kivágás"]
        for r in sorted(wrong,key=lambda r:r[-1],reverse=True)[:3]:
            if r[-1]>.1:
                windows.append((i,max(0,int(r[3])-10),min(int(item["seconds"]),int(r[4])+11)))
    dest=out/"Hibak-AB.song"
    if not dest.exists():
        excerpts(pilot,out/"Hideg-1-3.song",windows,dest)


if __name__=="__main__":
    report(*map(Path,sys.argv[1:]))
