"""Write the held-out comparison only after reading back the Studio One archives."""
from pathlib import Path
import sys,csv
from blind_score import check,score,read,ZipFile,xml,sf,_active_edge
from score_song import excerpts
from audiobook_editor.book_layout import decision_file
from audiobook_editor.training_labels import marker_scale


def verify_timing(path):
    report=check(path)
    edl=read(decision_file(path))
    assert not report["warnings"] and report["tracks"]==22
    pickups={round(p["project_seconds"],5) for p in edl["pickups"]}
    marks=[(t,n) for t,n in report["markers"] if round(t,5) not in pickups]
    assert all(any(n==f"{p}. oldal" for t,n in marks) for p in range(50,301,50))
    events=[]
    for track in edl["tracks"]:
        for s in track["keep_segments"]:
            events.append((s["timeline_seconds"],track["source_audio"],s))
    def edge(i,reverse):
        t,path,s=events[i]
        with sf.SoundFile(path) as a:
            start=s["start_sample"]
            return t+(_active_edge(a,start,s["end_sample"],reverse)-start)/a.samplerate
    rows=[]
    for t,name in marks:
        if " · " not in name:
            continue
        i=next(i for i,e in enumerate(events) if e[0]>=t)
        lead=edge(i,False)-t
        pause=edge(i+1,False)-edge(i,True)
        tail=t-edge(i-1,True) if i else None
        assert abs(lead-.5)<.011 and abs(pause-3)<.011 and (tail is None or abs(tail-4.5)<.011),(name,lead,pause,tail)
        rows.append([name,round(t,3),round(lead,3),round(pause,3)])
    assert len(rows)==len(edl["chapter_starts_seconds"])==25
    return rows


def report(root):
    project=root/"Hoseg.song"
    marks=verify_timing(project)
    edl=read(root/"Hoseg.edl.json")
    items=read(root/"Hoseg.manifest.json")
    assert len(items)==len(edl["tracks"])
    with (root/"Fejezetek.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.writer(stream,delimiter=";")
        writer.writerow(["Cím","Marker mp","Cím előtt mp","Cím után mp"])
        writer.writerows(marks)
    checks=[read(Path(i["labels"]))["checks"] for i in items]
    with ZipFile(items[0]["song"]) as z:
        pool=xml(z,"Song/mediapool.xml")
        song=xml(z,"Song/song.xml")
        replacement={c.get("mediaID") for c in pool.iter("AudioClip")
                     if c.find("Url").get("url").endswith("javitasok.wav")}
        count=sum(e.get("clipID") in replacement and e.get("mute")!="1" for e in song.iter("AudioEvent"))
    lines=["# Hőség – próba és visszatanítás","",
        f"A Hoseg.song {len(items)} egymást követő sávon az eredeti RX-felvételekre hivatkozik. A bemenet {sum(i['seconds'] for i in items)/3600:.3f} óra, a projekt {edl['duration_seconds']/3600:.3f} óra. A projektben {sum(len(t['cuts']) for t in edl['tracks'])} vágás található.",
        f"A szerkezetet a mentett projektből ellenőriztük. {len(marks)} címmarker, a címek után 3 másodperc szünet, a fejezetek között 4,5 + 0,5 másodperc, 50 oldalanként külön marker. A {len(edl['pickups'])} szó–oldal jelölés ellenőrzésre vár, ezek között lehetnek átirathibák. A címoldal szövegét a megjelenített PDF alapján külön rögzítettük.",
        "",f"A kézi projekt {sum(c['events'] for c in checks)} RX-eseményéből {sum(c['verified_events'] for c in checks)} hangmintája egyezett az exporttal. {sum(c['verified_gaps'] for c in checks)} kivágást ellenőriztünk. A kézi projektben {count} esemény külön pótfelvételből származik. A gépi vágás ezt a fájlt nem használja. A tartalmi eltéréseket emiatt sem lehet mind hibának tekinteni.","",
        "## A kézi vágással egyező idő","",
        "A pontosság azt mutatja, a géppel kivett idő mekkora részét hagyta ki a kézi vágás is. A lefedettség azt mutatja, a kézzel kivett idő mekkora részét találta meg a gép. A 150 ms-os feltételnek mindkét határra teljesülnie kell.","",
        "| Minta | Időegyezés % | Pontosság % | Lefedettség % | Többletkivágás mp | Bent maradt mp | Egyezés ±150 ms |",
        "|---|---:|---:|---:|---:|---:|---:|"]
    for file,title in [("Hoseg-proba","Első próba"),("Hoseg","Tanítás után")]:
        result=read(root/(file+".score.json"))
        for label,seq in [("teljes",result["rows"]),("20–22. fájl",result["rows"][-3:])]:
            a,b,c,d,e,n,k=score(seq)
            lines.append(f"| {title}, {label} | {a} | {b} | {c} | {d} | {e} | {n}/{k} |")
    model=read(root/"szunet-model.json")
    active=read(root/"Hoseg.score.json")["active"]
    lines+=["",f"A végső többletkivágásból {active:.2f} mp lépte át a −45 dBFS RMS küszöböt 10 ms-os ablakokban. Ez kockázati mutató, nem beszédfelismerés vagy végighallgatás. A nagyobb lefedettség ára több, a kézi projektben meghagyott csend rövidítése.","",
        "## Tanítás","",
        f"Az 1–16. fájl {model['examples']} szünetéből {model['positives']} rövidítést tanult a döntési és a hosszbecslő modell. A 17–19. fájlon választott küszöb {model['threshold']}. A 20–22. fájl sem a tanításban, sem a küszöbválasztásban nem szerepelt. A teljes könyv eredménye tanítóanyagot is tartalmaz.",
        "A felmondásválasztó 356 igazolt, megtartandó ismétlést kapott a korábbi példák mellé. A 83 új kontrollcsoportban egyik változat sem javasolta jó anyag törlését. Az előző könyvek kontrollján mindkettő 33 helyes választást adott. A fejlesztési mintán mindkét változat egy téves javaslatot tett. A külön tanított változatot ezért nem állítottuk alapértelmezettnek. Új, biztosan törlendő felmondáscsoportot a Hőségből nem sikerült igazolni. A kombinált ág nem adott hozzá új automatikus ismétlésvágást.",
        "", "## Meghallgatás","",
        "Az AB-Hoseg.song fájlban a három félretett felvételből hallható először a kézi, majd a gépi változat. Az összevetés a forráshangokat használja, a kézi projekt effektjeit és pótfelvételeit nem tartalmazza. A Hoseg.csv eltérései eredeti forrásidő és projektidő szerint kereshetők."]
    windows=[]
    for index in range(19,22):
        gaps=checks[index]["gaps"]
        a,b=min(gaps,key=lambda p:abs(p[0]-items[index]["seconds"]*.5))
        windows.append((index,int(a)-12,int(b)+13))
    dest=root/"AB-Hoseg.song"
    if not dest.exists():
        excerpts(items,project,windows,dest)
    with ZipFile(dest) as z:
        assert z.testzip() is None
        tracks=list(xml(z,"Song/song.xml").iter("MediaTrack"))
        assert len(tracks)==6 and all(list(t.iter("AudioEvent")) for t in tracks)
    (root/"Riport.md").write_text("\n".join(lines)+"\n")


if __name__=="__main__":
    report(Path(sys.argv[1]))
