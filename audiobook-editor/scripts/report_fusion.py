"""Report acoustic model trials against the same source-time reference."""
import csv
import json
import sys
from pathlib import Path
from zipfile import ZipFile

from score_song import excerpts, xml
from trial_report import verify


def read(path):
    return json.loads(path.read_text())


def project_time(track, seconds):
    rate=track["sample_rate"]
    sample=seconds*rate
    for seg in track["keep_segments"]:
        if seg["start_sample"]<=sample<=seg["end_sample"]:
            return round(seg["timeline_seconds"]+(sample-seg["start_sample"])/rate,3)
    return ""


def report(root,out):
    base=out/"vedett"/"guarded"
    main=base/"Hideg-1-3.song"
    marks=verify(main)
    lines=["# Akusztikai modell és szövegellenőrzés","",
           "30 tanítófelvétel, 2 fejlesztési és 2 külön kontrollfelvétel. Mindkét felolvasó ismert. A Hideg első három fájlja a tanítóanyag része, a szótöredékek védelmét az itt talált hiba alapján fejlesztettük.",
           "", "## A két kontroll 100 ms-os időablakai",""]
    for folder,key in [(out.parent,"bigru"),(out,"fusion")]:
        result=read(folder/"benchmark/scores.json")[key]
        r=result["both"]
        lines.append(f"- {key} – pontosság {r['precision']:.2%}, lefedettség {r['recall']:.2%}, F1 {r['f1']:.3f}.")
    lines+=["","## A szerkeszthető Studio One-projektek","",
            "A kézi vágások ellenőrzött szakaszait az eredeti felvétel idejére visszaszámolva hasonlítottuk össze. A pontosság az automata által kivágott idő helyes hányada. A lefedettség a kézzel törölt idő megtalált hányada. Az aktív veszteség a tévesen kivágott időből a −45 dBFS RMS feletti rész 10 ms-os ablakokban. Ez zaj is lehet. A nulla érték sem garantál hibátlan beszédet.","",
            "| Fájl | Változat | Időegyezés % | Pontosság % | Lefedettség % | Téves s | Aktív s | Bent maradt s | Mindkét határ ±150 ms |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    checks=[["Projekt","Forrás","Forrás mp","Projekt mp","Ok","Szöveg","PDF-oldal"]]
    notes=[]
    trials={key:read(out/key/"scores.json") for key in ("bigru","fusion","vedett")}
    for name in trials["vedett"]:
        for folder,key,label in [("bigru","strict","TCN"),("bigru","v2","TCN + BiGRU"),
                                 ("fusion","v2","TCN + hangág"),("fusion","guarded","+ szöveg"),
                                 ("vedett","guarded","+ szótöredék-védelem")]:
            row=trials[folder][name][key]
            a,b,c,l,m,n,k=row["score"]
            lines.append(f"| {name} | {label} | {a} | {b} | {c} | {l} | {row['active_lost']} | {m} | {n}/{k} |")
        notes.extend(row["warnings"])
        for t in read(base/(name+".edl.json"))["tracks"]:
            src=Path(t["source_audio"]).name
            info=t["coverage"]
            notes.append(f"{src} – {len(info['veto'])} visszatartott vágás, {len(info['possible_gaps'])} lehetséges szöveghézag, {info['unmatched_after']} eltűnt szópozíció az újraillesztés után.")
            for v in info["veto"]:
                s=v["cut"]["start_sample"]/t["sample_rate"]
                checks.append([name,src,round(s,3),project_time(t,s),v["reason"],v["text"],""])
            for h in info["possible_gaps"]:
                s=h["source_seconds"]
                checks.append([name,src,s,project_time(t,s),"Lehetséges szöveghézag",h["excerpt"],h["page"]])
    with (out/"Ellenorzes.csv").open("w",encoding="utf-8-sig",newline="") as f:
        csv.writer(f,delimiter=";").writerows(checks)
    items={Path(x["source"]).name:x for x in read(root/"manifest.json")}
    tracks=read(main.with_suffix(".edl.json"))["tracks"]
    selected=[items[Path(t["source_audio"]).name] for t in tracks]
    ab=out/"AB-reszletek.song"
    windows=[(1,1638,1668),(1,369,390),(2,90,120)]
    if not ab.exists():
        excerpts(selected,main,windows,ab)
    for path in [ab,*[base/(n+".song") for n in trials["vedett"]]]:
        with ZipFile(path) as z:
            assert z.testzip() is None
            tr=list(xml(z,"Song/song.xml").iter("MediaTrack"))
            assert len(tr)==(6 if path==ab else 3 if path==main else 1)
            assert all(list(t.iter("AudioEvent")) for t in tr)
    lines+=["","## Visszahallgatás","",
            "A vedett/guarded mappában vannak a legóvatosabb projektek. Az AB-reszletek.song minden részletnél előbb a kézi, majd a gépi vágást játssza az eredeti hangfájlokból. Az első pár a második felvétel 1645–1657. másodpercénél talált ismétlést tartalmazza. A védelem mindkét szomszédos vágást visszatarthatja, ezért ismétlést hagyhat bent.",
            "Az Ellenorzes.csv a visszatartott vágásokat és a gyanús szöveghézagokat mutatja. A PDF fejléce és az átírás hibája is okozhat jelzést. A vizsgálat felvételenként, a megmaradó Whisper-szavak középpontjai alapján történik a szélek igazítása előtt. A fájlhatárokon átnyúló szöveg és az elkészült hang újraátírása még nincs ellenőrizve.","",
            *["- "+n for n in notes],"","## Fejezetek és szünetek","",*marks]
    (out/"Riport.md").write_text("\n".join(lines)+"\n")


if __name__=="__main__":
    report(*map(Path,sys.argv[1:]))
