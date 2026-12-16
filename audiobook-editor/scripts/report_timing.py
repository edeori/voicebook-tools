"""Audit protected exports against the existing recordings and hand edits."""
import csv,sys
from pathlib import Path
from zipfile import ZipFile
from audiobook_editor.benchmark import read
from report_joins import matches


def report(out,previous,groups):
    records=read(out/"meres/results.json")
    lines=["# A Whisper szóhatárainak akusztikai pontosítása","",
        "A mérés a korábbi két kontrollfelvételen készült. A beállításokat ugyanezeken a példákon finomítottuk. Az időeltérés a kézi kivágás két határához viszonyít, a szavak tényleges kezdetéhez és végéhez nincs kézi referencia.",
        "","## Hideg Polgárháború – 62 különálló kivágás","",
        "| Változat | Mondathatár-javaslat | Mindkét határ ±150 ms | Mondaton belüli | Bizonytalan |",
        "|---|---:|---:|---:|---:|"]
    for k,title in [("join","Korábbi"),("adjusted","Pontosított")]:
        sentence=[r for r in records if r[k]["status"]=="sentence"]
        good=sum(matches(r[k]["seconds"],r["ref"]) for r in sentence)
        internal=sum(r[k]["status"]=="internal" for r in records)
        lines.append(f"| {title} | {len(sentence)} | {good} | {internal} | {len(records)-internal-len(sentence)} |")
    table=[["Forrás","Kézi eleje","Kézi vége","Javasolt eleje","Javasolt vége","Kategória","Új hely","Mindkettő ±150 ms"]]
    for r in records:
        adj=r["adjusted"]
        if r["join"]["status"]=="sentence":
            assert adj["seconds"]==r["join"]["seconds"]
        table.append([r["source"],*r["ref"],*(adj["seconds"] or ["",""]),
                      {"sentence":"mondathatár","internal":"mondaton belül","unverified":"bizonytalan"}[adj["status"]],
                      adj["timing"]=="acoustic",r["match"] if adj["seconds"] else ""])
    with (out/"Hatarok.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        csv.writer(stream,delimiter=";").writerows(table)
    lines+=["","## Teljes feldolgozás","",
            "A csoportok átfedhetnek, egy kivágás több csoportban is megjelenhet. A Légy az őrangyalom kontrollján nincs külön mérhető kivágott újramondás.",""]
    for book in ("Hideg","Orangyal"):
        name=book+"-kontroll"
        with ZipFile(out/"projektek"/(name+".song")) as z:
            assert z.testzip() is None
        old,new=[read(folder/(name+".edl.json"))["tracks"][0] for folder in (previous/"vedett",out/"projektek")]
        assert old["keep_segments"]==new["keep_segments"]
        changes=new["decision_log"]["timing_review"]
        assert changes==read(out/"meres"/(Path(new["source_audio"]).stem+".json"))
        lines.append(f"- {book} – {len(changes)} módosított szóintervallum.")
        for t,title in [(old,"Korábbi"),(new,"Pontosított")]:
            gs=t["decision_log"]["group_review"]["groups"]
            counts=[0,0,0]
            for r,g in zip([r for r in read(groups/"test.json") if r["book"]==book],gs,strict=True):
                assert r["spans"]==g["spans"]
                if not g["sentence_verified"]:
                    continue
                if None in r["labels"]:
                    counts[2]+=1
                    continue
                counts[0]+=1
                counts[1]+=r["labels"].count(0)==1 and r["labels"][g["keep_index"]]==0 and all(
                    matches(e["join"]["seconds"],r["refs"][e["index"]]) for e in g["boundaries"])
            lines.append(f"  - {title} – {counts[0]} címkézett javaslatból {counts[1]} teljes egyezés, további {counts[2]} hiányos címkéjű javaslat.")
    lines+=["","A hangvizsgálat 10 ms-os ablakokban keresi a halk részt és a beszéd újraindulását. A szóhatárok módosítása csak az ellenőrzésre vonatkozik. A PDF-ben a ponthoz tapadó lehetséges lábjegyzetet hat egyező szó és a Whisper mondatzárása alapján kezeljük. A határokon továbbra is 60 ms halk hang szükséges.",
        "A Studio One-projektekben a megmaradó hangszeletek megegyeznek az előző védett változattal. A javaslatok az EDL decision_log mezőjében és a Hatarok.csv fájlban olvashatók. A 150 ms-os eltérés túllépése önmagában nem jelent szóvesztést."]
    (out/"Riport.md").write_text("\n".join(lines)+"\n")


if __name__=="__main__":
    report(*map(Path,sys.argv[1:]))
