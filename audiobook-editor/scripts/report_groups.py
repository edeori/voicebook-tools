"""Measure group selection and proposed cuts together on exported review logs."""
import sys,csv
from pathlib import Path
from zipfile import ZipFile
from audiobook_editor.benchmark import read


def report(out,baseline):
    truth=read(out/"test.json")
    scores=read(out/"scores.json")
    table=[["Könyv","Szöveg","Kezdés mp","Próbák","Kézi megtartás (1-től)",
            "Gépi megtartás (1-től)","Teljes egyezés","Becsült határok mp","Kézi határok mp"]]
    joint={2:[0,0],3:[0,0]}
    unknown=0
    for book in ("Hideg","Orangyal"):
        name=book+"-kontroll"
        with ZipFile(out/(name+".song")) as z:
            assert z.testzip() is None
        track=read(out/(name+".edl.json"))["tracks"][0]
        assert track["keep_segments"]==read(baseline/(name+".edl.json"))["tracks"][0]["keep_segments"]
        predictions=track["decision_log"]["group_review"]["groups"]
        refs=[r for r in truth if r["book"]==book]
        assert len(refs)==len(predictions)
        for r,g in zip(refs,predictions):
            assert r["spans"]==g["spans"]
            pick=g["keep_index"]
            y=r["labels"]
            known=None not in y
            ok=""
            if pick is not None and known:
                ok=y[pick]==0 and y.count(0)==1 and len(g["boundaries"])==len(y)-1
                for b in g["boundaries"]:
                    ref=r["refs"][b["index"]]
                    ok=bool(ok and b["geometry_ok"] and ref and
                            max(abs(a-c) for a,c in zip(ref,b["seconds"]))<=.15)
                stat=joint[min(len(y),3)]
                stat[0]+=int(ok)
                stat[1]+=1
            if pick is not None and not known:
                unknown+=1
            table.append([book,g["phrase"],g["spans"][0][0],len(y),
                          str([i+1 for i,v in enumerate(y) if v==0]) if known else "bizonytalan",
                          pick+1 if pick is not None else "",ok,
                          str([b["seconds"] for b in g["boundaries"]]),str(r["refs"])])
    with (out/"Ellenorzes.csv").open("w",encoding="utf-8-sig",newline="") as f:
        csv.writer(f,delimiter=";").writerows(table)
    train=read(out/"train.json")
    good=[r for r in train if None not in r["labels"]]
    multi=sum(len(r["labels"])>=3 for r in good)
    params=read(out/"model/params.json")
    edges=scores["pred"]
    start,end=edges["within"]
    left,right=edges["median"]
    old=read(out.parent/"tobbszoros/scores.json")["pred"]
    assert {r["book"] for r in read(out/"boundaries.json")}=={"Hideg"}
    missing=sum(None in r["labels"] for r in truth)
    lines=["# Többszörös felmondások és vágáshatárok","",
           f"30 tanító-, 2 fejlesztési és 2 kontrollfelvétel, ugyanattól a két felolvasótól. A {len(good)} ellenőrzött tanítócsoportból {multi} legalább három próbát tartalmaz. A határmodell {params['total_edges']//2} különböző kézi kivágás {params['total_edges']} széléből {params['train_edges']}-at használt a ±18 másodperces tartományban.",
           "A közös szöveg legalább két egyező Whisper-szó. A szomszédos előfordulások legfeljebb 45 másodpercre és 60 szóra lehetnek. Az átfedő csoportok nem független mondatok. A kézi címke a részlet legalább 95%-ára érvényes. A kontroll eredménye alapján bővült a keresési tartomány, ezért új könyvön még ellenőrizni kell.","",
           "| Könyv | Próbák | Ellenőrzött | Egy maradt | Helyes választás | Jó próbát törölne | Tartózkodás |",
           "|---|---|---:|---:|---:|---:|---:|"]
    for key in ("Hideg2","Hideg3","Orangyal2","Orangyal3"):
        s=scores[key]
        lines.append(f"| {key[:-1]} | {'2' if key[-1]=='2' else '3+'} | {s['total']} | {s['single']} | {s['correct']} | {s['unsafe']} | {s['abstain']} |")
    lines+=["","## Pontosság a kézi vágásokhoz képest","",
            f"A {edges['count']} külön mérhető kivágás mind a Hideg kontrollján volt. A vizsgálat kivágásonként a leghosszabb címkézett ismétlést használta. A kezdőpont {start}, a végpont {end}, mindkettő {edges['both']} esetben volt 150 ms-on belül. A rövid kereséssel {old['both']} ilyen egyezés volt. A medián abszolút hiba {left*1000:.0f} és {right*1000:.0f} ms.",
            f"A teljes feldolgozásban a jó választás és minden javasolt határ együttes egyezése két próbánál {joint[2][0]}/{joint[2][1]}, legalább háromnál {joint[3][0]}/{joint[3][1]} a döntést kapott, címkézett csoportokból.",
            f"A {len(truth)} kontrollcsoportból {missing} hiányos címkéjű, ezekre {unknown} javaslat érkezett. Ezek helyessége ismeretlen. Az Őrangyal kontrollján csak a megtartás ellenőrizhető.",
            "A javaslatok az EDL decision_log.group_review részében vannak. A keep_index nullától számoz, null esetén nincs választás. A két .song megtartott szakaszai egyeznek a korábbi védett változattal. A gépi határbecslések kézi ellenőrzésre szolgálnak."]
    (out/"Riport.md").write_text("\n".join(lines)+"\n")
    print(joint,unknown)


if __name__=="__main__":
    report(*map(Path,sys.argv[1:]))
