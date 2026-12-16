"""Audit held-out take comparisons against verified source intervals."""
import csv,sys
from pathlib import Path
from zipfile import ZipFile
from audiobook_editor.benchmark import read
from audiobook_editor.take_pairs import label
from score_song import excerpts,xml


def report(root,out,baseline):
    path=out/"Hideg-kontroll.song"
    track=read(path.with_suffix(".edl.json"))["tracks"][0]
    segments=track["keep_segments"]
    assert segments==read(baseline)["tracks"][0]["keep_segments"]
    rate=track["sample_rate"]
    kept=[[s["start_sample"]/rate,s["end_sample"]/rate] for s in segments]
    candidates=track["decision_log"]["pair_review"]["pairs"]
    by_time={str(p["spans"]):p for p in candidates}
    rows=read(out/"review.json")
    windows=[]
    extra=0
    human=["megtartva","kivágva"]
    with (out/"Parok.csv").open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.writer(f,delimiter=";")
        writer.writerow(["Felvétel","Ismételt szöveg","Első mp","Második mp","Kézi első","Kézi második","Kivágásra javasolt","Mindkettő bent a védett projektben"])
        for r in rows:
            a,b=r["spans"]
            k=r["suggested"]
            both=""
            if r["book"]=="Hideg":
                assert by_time[str(r["spans"])]["suggested"]==k
                both=all(label(s,dict(kept=kept,gaps=[]))==0 for s in (a,b))
                if both and k is not None and r["labels"]==([1,0] if k==0 else [0,1]):
                    extra+=1
                    if len(windows)<5 and (not windows or a[0]>windows[-1][2]+5):
                        windows.append((0,max(0,int(a[0])-5),int(b[1])+6))
            writer.writerow([r["source"],r["phrase"],a[0],b[0],*[human[v] for v in r["labels"]],
                             "nincs" if k is None else k+1,both])
    item,=[i for i in read(root/"manifest.json") if Path(i["source"]).samefile(track["source_audio"])]
    ab=out/"AB-parok.song"
    if windows:
        if not ab.exists():
            excerpts([item],path,windows,ab)
        with ZipFile(ab) as z:
            assert z.testzip() is None
            tracks=list(xml(z,"Song/song.xml").iter("MediaTrack"))
            assert len(tracks)==2*len(windows) and all(list(t.iter("AudioEvent")) for t in tracks)
    scores=read(out/"scores.json")
    params=read(out/"model/params.json")
    lines=["# Újramondások kiválasztása a kézi Studio One-vágások alapján","",
        f"30 tanítófelvétel, {params['train_count']} címkézett pár, 2 fejlesztési és 2 kontrollfelvétel. A küszöb {params['threshold']:.2f}. A két felolvasó más anyagait a modell már látta.",
        "A Whisper-átiratban 45 másodpercen és 60 szón belül azonos, legalább kétszavas részleteket keresünk. Mindkét részlet időtartamának legalább 95%-ára egységes, ellenőrzött kézi döntés kell. A párok átfedhetnek, nem tekinthetők önálló mondatoknak. A modell PDF-illesztési, hang- és átírási jellemzőket kap.",
        "", "| Könyv | Ellenőrzött pár | Pontosan egy maradt | Jó választás | Megtartottat törölne | Mindkettőt kivágták, egyet megtartana |",
        "|---|---:|---:|---:|---:|---:|"]
    for book,s in scores.items():
        lines.append(f"| {book} | {s['pairs']} | {s['single']} | {s['correct']} | {s['unsafe']} | {s['both_deleted']} |")
    lines+=["",f"A kontrollon {len(read(out/'test.json'))-len(rows)} párhoz hiányzott az egyértelmű címke. Ezek kimaradtak a mérésből. A Légy az őrangyalom kontrollján csak a téves javaslatok ellenőrizhetők.",
        f"A Hideg kontrollján {extra} helyes javaslatnál mindkét részlet legalább 95%-a még bent volt a védett projektben. Az AB-parok.song {len(windows)} ilyen példát mutat, előbb a kézi, majd a védett gépi változatot.",
        "A modell csak javasol. A Hideg-kontroll.song eseményei az előző védett változattal egyeznek. Az EDL pair_review mezőjében 0 az első, 1 a második kivágásra javasolt részlet, null esetén nincs döntés. A CSV-ben az elsőt 1, a másodikat 2 jelöli. A részletek határai Whisper-idők, önmagukban nem biztonságos vágási pontok."]
    (out/"Riport.md").write_text("\n".join(lines)+"\n")


if __name__=="__main__":
    report(*map(Path,sys.argv[1:]))
