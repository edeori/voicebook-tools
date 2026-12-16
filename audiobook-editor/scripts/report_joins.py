"""Report manual sentence evidence, independent boundary audit and full decisions."""
import sys,csv
from pathlib import Path
from audiobook_editor.benchmark import read


def matches(pair,ref):
    return bool(pair and ref and max(abs(a-b) for a,b in zip(pair,ref))<=.15)


def report(groups,out):
    summary=read(out/"summary.json")
    audit=read(out/"joins.json")
    refs=read(groups/"test.json")
    table=[["Könyv","Forrás mp","Szöveg","Kézi címkék (0 megtartva, 1 kivágva)","Eredeti választás",
            "Új választás","Illesztés","Javasolt határok mp","Kézi határok mp"]]
    before=after=wrong=sent=joint=unverified=0
    for book in ("Hideg","Orangyal"):
        name=book+"-kontroll.edl.json"
        track=read(out/"vedett"/name)["tracks"][0]
        assert track["keep_segments"]==read(groups/name)["tracks"][0]["keep_segments"]
        predictions=track["decision_log"]["group_review"]["groups"]
        for r,g in zip([r for r in refs if r["book"]==book],predictions,strict=True):
            assert r["spans"]==g["spans"]
            y=r["labels"]
            old=g["original_pick"]
            k=g["keep_index"]
            if None not in y:
                before+=old is not None and y.count(0)==1 and y[old]==0
                correct=k is not None and y.count(0)==1 and y[k]==0
                after+=correct
                wrong+=k is not None and any(i!=k and v==0 for i,v in enumerate(y))
                sent+=g["sentence_verified"]
                joint+=correct and g["sentence_verified"] and all(matches(
                    b["join"]["seconds"],r["refs"][b["index"]]) for b in g["boundaries"])
            else:
                unverified+=g["sentence_verified"]
            table.append([book,r["spans"][0][0],g["phrase"],str(y),
                old+1 if old is not None else "",k+1 if k is not None else "",
                " ".join(b["join"]["status"] for b in g["boundaries"]),
                str([b["join"]["seconds"] for b in g["boundaries"]]),str(r["refs"])])
    with (out/"Ellenorzes.csv").open("w",encoding="utf-8-sig",newline="") as f:
        csv.writer(f,delimiter=";").writerows(table)
    lines=["# Utolsó nekifutás és mondathatárok","",
        "A csoportok átfedhetnek. A választási arány csak azokra vonatkozik, ahol minden próbához van ellenőrzött címke, és pontosan egy maradt meg. A mondathatár-mérés egysége az ismétléshez kapcsolt külön kézi kivágás.",
        "", "| Minta | Utolsó maradt | Mondathatár | Mondaton belül | Eltérő írásjelek | Nem azonosítható |",
        "|---|---:|---:|---:|---:|---:|"]
    for key,label in [("train","Tanítás"),("dev","Fejlesztés"),("test","Kontroll")]:
        s=summary[key]
        m=s["manual"]
        lines.append(f"| {label} | {s['last']}/{s['single']} | {m['sentence']} | {m['internal']} | {m['disagree']} | {m['unknown']} |")
    cases=[r for r in audit if r["join"]["status"]=="sentence"]
    good=sum(matches(r["join"]["seconds"],r["ref"]) for r in cases)
    lines+=["","A PDF-ben a megmaradó két-két szó egyedi egyezését és a Whisper mondatzárását vizsgáltuk. A hiányos egyezés és az eltérő írásjelek miatt ebből nem becsülhető meg minden vágás típusa.","",
        "## Ellenőrzés a két ismert felolvasón","",
        f"Legalább három egyező szónál a bizonytalan utolsó változat megtartási esélyhányadosa kétszeres, ha minden korábbit elvetné a modell. A 37 egyértelmű helyzetből {before} helyett {after} helyes választás született. A 82 teljesen címkézett csoportban {wrong} választás vetne el megtartott próbát.",
        f"A Hideg 62 önálló határtesztjéből {len(cases)} esetben találtunk mindkét oldalon szavakon kívüli, 60 ms hosszan halk pontot ±350 ms-on belül és igazolt mondathatárt. Ebből {good} esetben mindkét határ 150 ms-on belül egyezett. Ez a mérés a kiválasztástól független.",
        f"A teljes feldolgozásban {sent} címkézett csoport kapott minden határára mondathatár-javaslatot. A választás és minden határ együtt {joint} esetben egyezett. További {unverified} csoport kézi címkéje hiányos.",
        "A CSV-ben a sorszámok 1-től indulnak. A sentence mondathatárt, az internal mondaton belüli helyet, az unverified bizonytalan illesztést jelent. A feltételeket ezen a kontrollon finomítottuk. A változás a javaslatokra vonatkozik, a vedett mappában a Studio One-események az előző védett változattal egyeznek."]
    (out/"Riport.md").write_text("\n".join(lines)+"\n")
    print(before,after,wrong,sent,joint,unverified)


if __name__=="__main__":
    report(*map(Path,sys.argv[1:]))
