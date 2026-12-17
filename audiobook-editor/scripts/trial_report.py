"""Write a Hungarian benchmark report and A/B listening project for the three recordings."""
from audiobook_editor.studio_one import review_in_seconds
from score_song import compare,score,events,excerpts,xml,intersections,merge_intervals
import sys,json
from pathlib import Path
from zipfile import ZipFile
from audiobook_editor.arrangement import _active_edge
import soundfile as sf


def verify(p):
    with ZipFile(p) as z:
        assert z.testzip() is None
        doc=xml(z,"Song/song.xml")
        review_in_seconds(doc)
        tracks=list(doc.iter("MediaTrack"))
        assert len(tracks)==3
        clips={c.get("mediaID"):Path(c.find("Url").get("url")[7:])
               for c in xml(z,"Song/mediapool.xml").iter("AudioClip")}
        assert len(clips)==len(list(xml(z,"Devices/audiomixer.xml").iter("AudioTrackChannel")))==3
        ordered=[]
        for t in tracks:
            seq=list(t.iter("AudioEvent"))
            assert len({e.get("clipID") for e in seq})==1
            if ordered:
                assert float(seq[0].get("start"))>=sum(float(ordered[-1].get(k)) for k in ("start","length"))
            ordered.extend(seq)
        edl = json.loads(p.with_suffix(".edl.json").read_text())
        pickups = {round(r["project_seconds"], 6) for r in edl.get("pickups", [])}
        marks=[(float(m.get("start")),m.get("name")) for m in doc.iter("MarkerEvent") if m.get("markerType")=="0" and round(float(m.get("start")),6) not in pickups]
        assert len(marks)==5 and any(n=="50. oldal" for t,n in marks)
        def edge(e,reverse):
            with sf.SoundFile(clips[e.get("clipID")]) as a:
                rate=a.samplerate
                start=round(float(e.get("offset"))*rate)
                end=start+round(float(e.get("length"))*rate)
                return float(e.get("start"))+(_active_edge(a,start,end,reverse)-start)/rate
        rows=[]
        for t,n in marks:
            if "·" not in n:
                rows.append(f"- {t:.3f} s – {n}")
                continue
            j=next(j for j,e in enumerate(ordered) if float(e.get("start"))>=t)
            lead=edge(ordered[j],False)-t
            pause=edge(ordered[j+1],False)-edge(ordered[j],True)
            tail=t-edge(ordered[j-1],True) if j else 0
            assert abs(lead-.5)<.011 and abs(pause-3)<.011 and (not j or abs(tail-4.5)<.011)
            rows.append(f"- {t:.3f} s – {n}. Cím előtt {lead:.3f} s, utána {pause:.3f} s.")
        end=next(float(m.get("start")) for m in doc.iter("MarkerEvent") if m.get("markerType")=="3")
        assert abs(end-edge(ordered[-1],True)-4.5)<.011
        return rows+[f"- Vége {end:.3f} s. A fejezetek között 4,5 + 0,5 másodperc."]


def main(d,out):
    items=json.loads((d/"manifest.json").read_text())
    project=out/"StudioOne/Vedett.song"
    marks=verify(project)
    print(marks)
    header=["| Változat | Időegyezés % | Kivágott idő pontossága % | Kézi kivágásból megtalált % | Tévesen kivett s | Bent maradt s | Egyező vágások ±150 ms |",
            "|---|---:|---:|---:|---:|---:|---:|"]
    def line(name,rows):
        v=score(rows)
        return "| "+name+" | "+" | ".join(map(str,v[:5]))+f" | {v[5]}/{v[6]} |"
    rows=[compare(i,project) for i in items[:3]]
    report=["# Hideg polgárháború – az első három RX-felvétel", "",
        "A StudioOne/Vedett.song ellenőrzésre szánt kísérleti vágat. Az AutoCut.song az alkalmazás eredeti eredménye. A kísérleti osztályozó a szomszédos hangrészeket is vizsgálja. A védett változat a PDF-fel egyező szöveg egy részét is védi.",
        f"A három nyers felvétel {sum(i['seconds'] for i in items[:3]):.1f} másodpercéből {sum(r['checked'] for r in rows):.1f} másodpercet ellenőriztem. Az első három fájlt az alapmodell már látta. A külön illesztett kiegészítő modell ezeket kihagyta. A kontroll a tanításból kihagyott II_06_udvozlet, amelyet korábban is használtunk értékelésre.",
        "A kézi .song forráseltolásaiból számoltam, a projekten belüli kezdőidők eltérésével. Csak a korábban a fejezeti hangexporttal ellenőrzött megtartott részek és hézagok számítanak. A referencia projekt hashét újra ellenőriztem. A bizonytalan részek kimaradtak.",
        "Az időegyezés a közösen megtartott és közösen kivágott idő aránya az ellenőrzött időn belül. A pontosság azt mutatja, az automata által kivágott időből mennyit vágott ki a kézi változat is. A tévesen kivett időbe csend és beszéd is tartozhat. A vágásegyezés mindkét határra külön legfeljebb 150 ms eltérést enged. A mutatók a forrásidőt mérik, a hozzáadott csendet külön vizsgáltam.",
        "", "## Három teljes fájl","",*header]
    for f in ["AutoCut","Proba1/Ovatos","Proba1/Modell","Proba2/Sorozat-85","Proba2/Sorozat-97","StudioOne/Teljes","StudioOne/Vedett"]:
        report.append(line(f,[compare(i,out/(f+".song")) for i in items[:3]]))
    report+=["","## Védett változat fájlonként","",*header]+[line(r["name"],[r]) for r in rows]
    report+=["","## Kontroll","",*header]
    for f in ["Proba1/Kontroll/Modell","StudioOne/Kontroll/Teljes","StudioOne/Kontroll/Vedett"]:
        report.append(line(f,[compare(items[11],out/(f+".song"))]))
    report+=["","## A projektből visszamért időzítés","",*marks,"","## Rövid A/B összehasonlítás","",
             "A StudioOne/AB-reszletek.song fájlban páronként először a kézi, majd az automata események szólnak. A forrásból ugyanazt az időablakot vettem. Az első kliptől indulnak, az eredeti effektlánc és hangerőgörbék nélkül. Az utolsó két ablak a leghosszabb téves kivágás környéke. A pontszámok a teljes projekten belüli szeletekre vonatkoznak.","",*header]
    windows=[(0,75,120),(1,0,65),(2,0,45),(1,3000,3060),(2,3900,3960)]
    for idx in [1,2]:
        item=items[idx]
        keep=json.loads(Path(item["labels"]).read_text())["checks"]["kept"]
        auto=merge_intervals((a,b) for _,a,b in events(project,Path(item["source"]),False))
        x,y=max(intersections([(b,c) for (_,b),(c,_) in zip(auto,auto[1:])],keep),key=lambda p:p[1]-p[0])
        windows.append((idx,max(0,int(x)-12),min(int(item["seconds"]),int(y)+13)))
    for idx,a,b in windows:
        report.append(line(f"{idx+1}. fájl {a}–{b} s",[compare(items[idx],project,a,b)]))
    report+=["","A próba szerkezeti és hullámforma-ellenőrzés volt, meghallgatás nélkül. A PDF-egyezés nem garantálja a mondatok épségét."]
    (out/"Riport.md").write_text("\n".join(report))
    excerpts(items,project,windows,project.parent/"AB-reszletek.song")


if __name__=="__main__":
    main(*map(Path,sys.argv[1:3]))
