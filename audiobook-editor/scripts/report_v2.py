"""Publish measured V2 results and selected audio comparisons."""
import sys
from pathlib import Path
from zipfile import ZipFile
from audiobook_editor.benchmark import read
from score_song import excerpts,xml
from trial_report import verify


def report(d,out):
    base=out/"vedett"
    models=read(out/"benchmark/scores.json")
    results=read(base/"scores.json")
    lines=["# V2 · Első összehasonlítás","",
        "30 tanítófájl, két fejlesztési és két kontrollfájl. A három első Hideg-felvétel tanítóanyag. A kontrollok a tanításból kimaradtak, de a fejlesztés során már láttuk az eredményeiket. Új könyvön még nem igazolt a teljesítmény.",
        "","## Időlépésenkénti osztályozás a két kontrollon","",
        "| Modell | Pontosság % | Lefedettség % | F1 % | Átlagos precizitás % | Téves pozitív arány % | Tanítás s | Kiértékelés s |",
        "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name,obj in models.items():
        m=obj["both"]
        values=[100*m[k] for k in ("precision","recall","f1","average_precision","false_positive_rate")]
        lines.append("| "+name+" | "+" | ".join(f"{v:.2f}" for v in values+[obj["training_s"],obj["inference_s"]])+" |")
    lines+=["","100 ms-os időlépések, közös bemenetek, fejlesztési fájlokon kalibrált küszöbök. Az időmérés a gyorsítótárazott adatokra vonatkozik. A modell itt még nem szerkeszt hangot.",
        "","## Visszamérés a kész Studio One-projektekből","",
        "| Projekt | Mód | Kivágott idő pontossága % | Kézi kivágásból megtalált % | Téves kivágás s | Ebből aktív s | Bent maradt s | Egyező vágások ±150 ms |",
        "|---|---|---:|---:|---:|---:|---:|---:|"]
    for project,versions in results.items():
        for variant,r in versions.items():
            _,prec,rec,lost,missed,match,total=r["score"]
            lines.append(f"| {project} | {variant} | {prec} | {rec} | {lost} | {r['active_lost']} | {missed} | {match}/{total} |")
            with ZipFile(base/variant/(project+".song")) as z:
                assert z.testzip() is None
    lines+=["","A szigorú TCN után a V2 a bizonytalan javaslatokhoz a kétirányú GRU pontszámát és a PDF-ben megmaradó szöveget is vizsgálja. A pontosság azt mutatja, a gép által kivett időből mennyit vágott ki a kézi változat. Az aktív időt 10 ms-os ablakokban −45 dBFS RMS küszöbbel mértem. A nulla nem garantálja minden szó épségét.",
            "A Légy az Őrangyalom kontrollfájlja fejezet közben kezdődik, ezért nincs igazolt fejezetcím a fájl elején. A kézi referencia bizonytalan szakaszai nem szerepelnek a mérésben.",
            "","## A háromsávos projekt időzítése","",*verify(base/"v2/Hideg-1-3.song")]
    stem,info=next(iter(read(base/"Hideg-kontroll.json").items()))
    item=next(i for i in read(d/"manifest.json") if Path(i["source"]).stem==stem)
    windows=[(0,max(0,int(r["start"])-5),min(int(item["seconds"]),int(r["end"])+6)) for r in info["selected"]]
    dest=base/"AB-kontroll.song"
    if not dest.exists():
        excerpts([item],base/"v2/Hideg-kontroll.song",windows,dest)
    with ZipFile(dest) as z:
        tracks=list(xml(z,"Song/song.xml").iter("MediaTrack"))
        assert len(tracks)==len(windows)*2 and all(list(t.iter("AudioEvent")) for t in tracks)
    lines+=["","## Ellenőrző projekt","",f"Az AB-kontroll.song {len(windows)} új javaslat környezetében először a kézi, majd a V2 vágást játssza le. Az eredeti effektlánc és hangerőgörbék nélkül, közös forrásablakokkal. Meghallgatás még nem történt."]
    (out/"Riport.md").write_text("\n".join(lines)+"\n")


if __name__=="__main__":
    report(*map(Path,sys.argv[1:]))
