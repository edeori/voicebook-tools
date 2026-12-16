"""Report local CTC evidence separately from selection and actual project events."""
from pathlib import Path
import csv,sys
from zipfile import ZipFile
from audiobook_editor.benchmark import read
from report_joins import matches


def report(previous,groups,folder):
    rows=read(folder/"audit.json")
    lines=["# Magyar szöveg–hang illesztés","",
           "A helyi Wav2Vec2 modell betűkhöz rendel időpontokat. Ezek a felismerés legerősebb pontjai, a tényleges hangkezdet és hangvég eltérhet. A csatlakozás mindkét oldalán egyező PDF-szöveget, a Whisper időpontjai körül kimutatható betűket és 60 ms halk hangot keresünk. A korábbi mondathatár-javaslatok megmaradnak.","",
           "## Külön határteszt a Hideg Polgárháború felvételén","",
           "| Módszer | Mondathatár-javaslat | Mindkét határ ±150 ms | Összes vizsgált kivágás |",
           "|---|---:|---:|---:|"]
    for key,name in [("adjusted","Korábbi"),("forced","CTC-vel kiegészítve")]:
        cases=[r for r in rows if r[key]["status"]=="sentence"]
        good=sum(matches(r[key]["seconds"],r["ref"]) for r in cases)
        lines.append(f"| {name} | {len(cases)} | {good} | {len(rows)} |")
    table=[["Forrás","Új CTC-javaslat","Bal oldal","Jobb oldal","Kézi eleje mp","Kézi vége mp",
            "Javasolt eleje mp","Javasolt vége mp","Eltérés eleje mp","Eltérés vége mp","Mindkettő ±150 ms"]]
    for r in rows:
        c=r["forced"]
        if r["adjusted"]["status"]=="sentence":
            assert c["seconds"]==r["adjusted"]["seconds"]
        sec=c["seconds"] if c["status"]=="sentence" else None
        delta=[round(a-b,3) for a,b in zip(sec,r["ref"])] if sec else ["",""]
        table.append([r["source"],c["timing"]=="ctc",*[ (c.get(k) or {}).get("text","") for k in ("ctc_left","ctc_right")],
                      *r["ref"],*(sec or ["",""]),*delta,matches(sec,r["ref"]) if sec else ""])
    with (folder/"Hatarok.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        csv.writer(stream,delimiter=";").writerows(table)
    worst=max((r for r in rows if r["forced"]["timing"]=="ctc"),
              key=lambda r:abs(r["forced"]["seconds"][1]-r["ref"][1]),default=None)
    if worst:
        lines+=["",f"A legnagyobb új végponteltérés a forrás {worst['pred'][0]:.1f}. másodpercénél kezdődő jelöltnél van. A javasolt vég {worst['forced']['seconds'][1]:.3f} s, a kézi vég {worst['ref'][1]:.3f} s. Visszahallgatást igényel."]
    lines+=["","## Teljes feldolgozás","",
            "A csoportok átfedhetnek, így egyetlen kivágás több csoporthoz is tartozhat. A teljes egyezéshez a megtartott felmondásnak és minden határnak egyeznie kell. A hiányos címkéket külön számoljuk.",""]
    for book in ("Hideg","Orangyal"):
        name=book+"-kontroll"
        with ZipFile(folder/"projektek"/(name+".song")) as z:
            assert z.testzip() is None
        prior=None
        for path,title in [(previous,"korábbi"),(folder,"CTC")]:
            track=read(path/"projektek"/(name+".edl.json"))["tracks"][0]
            if prior is not None:
                assert prior==track["keep_segments"]
            prior=track["keep_segments"]
            gs=track["decision_log"]["group_review"]["groups"]
            candidates=exact=unknown=0
            for r,g in zip([r for r in read(groups/"test.json") if r["book"]==book],gs,strict=True):
                assert r["spans"]==g["spans"]
                if not g["sentence_verified"]:
                    continue
                y=r["labels"]
                if None in y:
                    unknown+=1
                    continue
                candidates+=1
                exact+=y.count(0)==1 and y[g["keep_index"]]==0 and all(
                    matches(e["join"]["seconds"],r["refs"][e["index"]]) for e in g["boundaries"])
            lines.append(f"- {book}, {title} – {candidates} ellenőrizhető javaslat, {exact} teljes egyezés, {unknown} hiányos címke.")
    lines+=["","Az Őrangyal kontrollján nincs mérhető kivágott újramondás. A két ismert kontrollon kapott eredmény nem bizonyítja az új könyveken várható pontosságot. A .song fájlok megtartott eseményei változatlanok. A javaslatok a projektek mellett az EDL decision_log.group_review mezőjében találhatók."]
    (folder/"Riport.md").write_text("\n".join(lines)+"\n")


if __name__=="__main__":
    report(*map(Path,sys.argv[1:]))
