"""Report after both full exports. Compare new and previous plans, not waveform renders."""
import csv,sys
from pathlib import Path
from zipfile import ZipFile
import numpy as np
from audiobook_editor.benchmark import read
from report_joins import matches


def report(groups,baseline,out):
    params=read(out/"model/params.json")
    scores=read(out/"scores.json")
    variants=[(baseline,"Korábbi"),(out,"Új")]
    names=[("old","Korábbi"),("new","Új")]
    hybrid=out/"hybrid"
    if (hybrid/"comparison.json").exists():
        variants.append((hybrid,"Kombinált"))
        names.append(("hybrid","Kombinált"))
        scores["hybrid"]=read(hybrid/"comparison.json")["test"]["hybrid"]
    lines=["# Teljes CTC-illesztés és újratanított vágáshatárok","",
           "A háló ugyanazokra a kézzel vágott Studio One-határokra tanult, mint a korábbi változat. Az új nyolc bemenet a magyar betűk időzítését és a könyvhöz illesztett szavakat jelzi. A két kontrollfelvétel nem szerepelt a tanításban vagy a három modell közötti választásban. A felolvasók és a kontrollok korábbi kísérletekből ismertek.",
           "","## Feldolgozás","",
           "| Könyv | Felvételek | Hangóra | Időzített szó | Összes Whisper-szó |",
           "|---|---:|---:|---:|---:|"]
    records=read(groups/"dataset.json")["recordings"]
    for book in sorted({r["book"] for r in records}):
        rows=[r for r in records if r["book"]==book]
        count=total=0
        for r in rows:
            with np.load(out/"features"/(r["id"]+".npz")) as data:
                count+=len(data["times"])
                total+=int(data["total"])
        lines.append(f"| {book} | {len(rows)} | {sum(r['seconds'] for r in rows)/3600:.2f} | {count} | {total} |")
    lines+=["",f"A 30 tanítófelvételből {params['train_edges']} tanítható ismétléshatár származott. A választás a két fejlesztési fájl alapján történt. Kiválasztott futás {params['selected']}.",
            "","## Külön határteszt a Hideg Polgárháború felvételén","",
            "| Modell | Mindkét határ ±150 ms | Kezdőpont medián hiba | Végpont medián hiba | Legalább egyik hiba 1 s felett | Fordított vagy üres |",
            "|---|---:|---:|---:|---:|---:|"]
    for k,label in names:
        s=scores[k]
        lines.append(f"| {label} | {s['both']}/{s['count']} | {1000*s['median'][0]:.0f} ms | {1000*s['median'][1]:.0f} ms | {s['over_one']} | {s['invalid']} |")
    lines+=["","## Védett javaslatok a teljes feldolgozásban","",
            "Teljes egyezéshez a helyes felmondást kell kiválasztani, és valamennyi határnak 150 ms-on belül kell lennie. A csoportok átfedhetnek. A bizonytalan címkék nem számítanak bele a pontosságba.","",
            "| Könyv | Változat | Ellenőrizhető javaslat | Teljes egyezés | Hiányos címke |",
            "|---|---|---:|---:|---:|"]
    for book in ("Hideg","Orangyal"):
        name=book+"-kontroll"
        with ZipFile(out/"projektek"/(name+".song")) as z:
            assert z.testzip() is None
        keep=None
        for folder,label in variants:
            track=read(folder/"projektek"/(name+".edl.json"))["tracks"][0]
            if keep is not None:
                assert keep==track["keep_segments"]
            keep=track["keep_segments"]
            accepted=exact=unknown=0
            refs=[r for r in read(groups/"test.json") if r["book"]==book]
            for r,g in zip(refs,track["decision_log"]["group_review"]["groups"],strict=True):
                assert r["spans"]==g["spans"]
                if not g["sentence_verified"]:
                    continue
                y=r["labels"]
                if None in y:
                    unknown+=1
                    continue
                accepted+=1
                exact+=y.count(0)==1 and y[g["keep_index"]]==0 and all(matches(
                    b["join"]["seconds"],r["refs"][b["index"]]) for b in g["boundaries"])
            lines.append(f"| {book} | {label} | {accepted} | {exact} | {unknown} |")
    if "hybrid" in scores:
        lines+=["","A kombinált modell a korábbi háló kezdőpontját és az új végpontját használja. Ez utólagos kísérlet a kontrollok eredménye alapján. Független felvételen még nem ellenőriztük. A modell helye a hybrid/model/edges.keras fájl."]
    lines+=["","Az Őrangyal kontrollján nincs igazolt kivágott újramondás. Az új modell csak ellenőrzési javaslatokat ad. A két projekt eredeti, védett vágási listája változatlan. A modell helye a model/edges.keras fájl, a felmondást kiválasztó háló változatlan."]
    with (out/"Hatarok.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.writer(stream,delimiter=";")
        writer.writerow(["Forrás","Kézi eleje","Kézi vége","Korábbi eleje","Korábbi vége","Új eleje","Új vége","Korábbi egyezés","Új egyezés"])
        for a,b in zip(read(groups/"boundaries.json"),read(out/"boundaries.json"),strict=True):
            writer.writerow([b["source"],*b["ref"],*a["pred"],*b["pred"],
                             matches(a["pred"],a["ref"]),matches(b["pred"],b["ref"])])
    (out/"Riport.md").write_text("\n".join(lines)+"\n")


if __name__=="__main__":
    report(*map(Path,sys.argv[1:]))
