"""Use only frozen trial references. Hold out the last three files from adaptation."""
from pathlib import Path
import sys,json
from all_books import examples
from audiobook_editor.benchmark import read,digest
from audiobook_editor.pause_adapt import candidates,label_pauses
from audiobook_editor.neural import features
from audiobook_editor.navigation import pdf_index
from audiobook_editor.arrangement import auto_cut
from desktop_audit import run
from score_song import score


def transcripts(root):
    files=[p for p in (root/"Onharckep.work").glob("*.json") if not p.name.startswith(".")]
    by_id={Path(read(p)["source"]).stat().st_ino:p for p in files}
    result={}
    for item in read(root/"manifest.json"):
        src=Path(item["source"]).resolve()
        p=by_id[src.stat().st_ino]
        assert Path(read(p)["source"]).samefile(src)
        result[src]=p
    return result


def prepare(root,pdf,song):
    project=root/"Onharckep.song"
    run(root,project,song)
    stats=read(project.with_suffix(".score.json"))
    checks=read(root/"references.json")
    assert stats["project_sha256"]==digest(project) and stats["manual_sha256"]==digest(song)
    records=read(root/"manifest.json")
    cache=transcripts(root)
    book=pdf_index(pdf)[0]
    out=root/"feedback"
    out.mkdir(exist_ok=True)
    index=read(root.parent/"data/index.json")
    for record in records[:-3]:
        src=Path(record["source"])
        ref=checks[src.name]
        words=read(cache[src.resolve()])["words"]
        pauses=label_pauses(candidates(src,words),ref,str(src))
        takes=examples(words,features(src,words,book),ref)
        dest=out/(src.stem+".json")
        dest.write_text(json.dumps(dict(pauses=pauses,takes=takes)))
        index.append(dict(**record,file=str(dest),pauses=len(pauses),groups=len(takes),split="train"))
        print(src.name,len(pauses),len(takes),flush=True)
    (out/"index.json").write_text(json.dumps(index,indent=2,ensure_ascii=False))


def evaluate(root,pdf,song):
    project=root/"Onharckep-visszatanitva.song"
    items=read(root/"manifest.json")
    if not project.exists():
        auto_cut([Path(i["source"]) for i in items],project,manuscript=pdf,
                 pause_model=root.parent/"Model-4/model.json",cache=transcripts(root))
    run(root,project,song)
    report=["# Önharckép – a megnyitott alkalmazás vaktesztje",
            "A kiinduló modell 56 felvételből tanult. A vakteszt az alkalmazásban készült 12 WAV-ból. "
            "Az összevetés előtt a projekt és a vágási lista SHA-256 lenyomata rögzítve lett. "
            "A második futás az első kilenc felvételt is felhasználta, az utolsó három kontroll maradt.",
            "A mérés a kézi projektben hivatkozott fájlnevek, mintaszámok és forrásidők alapján készült. "
            "A kézi klipek közötti forrásidőbeli réseket vizsgálja. A sávon hozzáadott szünet nem kivágás. "
            "Az aktív hang mérése −45 dBFS küszöbbel történt, 10 ms-os ablakokban. Ez önmagában nem igazol beszédvesztést.",
            "| Futás | Időegyezés % | Kivágási pontosság % | Lefedettség % | Többlet s | Bent maradt s | ±150 ms | Rések | Aktív többlet s |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for title,stem in [("Vakteszt","Onharckep"),("Visszatanítás","Onharckep-visszatanitva")]:
        data=read(root/(stem+".score.json"))["rows"]
        for name,subset in [("mind a 12",data),("10–12. kontroll",data[-3:])]:
            report.append("| "+title+" · "+name+" | "+" | ".join(map(str,score(subset)+[round(sum(r["active"] for r in subset),3)]))+" |")
    for stem in ["Onharckep","Onharckep-visszatanitva"]:
        e=read(root/(stem+".edl.json"))
        report.extend(["",f"## {stem}.song",f"{len(e['tracks'])} sáv, {sum(len(t['cuts']) for t in e['tracks'])} javasolt vágás, {len(e['pickups'])} szójelölés.",
                       *e["warnings"]])
    (root/"Riport.md").write_text("\n".join(report))


if __name__=="__main__":
    {"prepare":prepare,"evaluate":evaluate}[sys.argv[1]](*map(Path,sys.argv[2:]))
