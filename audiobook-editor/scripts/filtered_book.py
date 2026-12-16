"""Re-export Hőség with book-wide filtering and the existing second ASR audit."""
import csv
import sys
from collections import Counter
from pathlib import Path
from audiobook_editor.arrangement import auto_cut
from audiobook_editor.benchmark import read
from audiobook_editor.pickups import pickup_pair
from blind_report import verify_timing


def export(root):
    original = read(root/"Hoseg.edl.json")
    out = root/"marker-szures"
    out.mkdir(exist_ok=True)
    with (root/"Marker-magyarazat.csv").open(encoding="utf-8-sig") as file:
        header,*rows = csv.reader(file,delimiter=";")
    by_id = {r[0]:r for r in rows}
    evidence = {}
    for item in original["pickups"]:
        r = by_id[item["id"]]
        assert [item[k] for k in ("source","expected","transcript")] == [r[2],r[5],r[6]]
        evidence[item["source"],item["source_seconds"],*pickup_pair(item)] = r[8]
    tracks = original["tracks"]
    pdf = next(Path(tracks[0]["source_audio"]).parent.parent.glob("*.pdf"))
    paths = [root/"szunet"/(Path(t["source_audio"]).stem+".analysis.json") for t in tracks]
    dest = out/"Hoseg-szurt.song"
    new = auto_cut(paths,dest,manuscript=pdf,pickup_evidence=evidence)
    assert new["tracks"] == tracks and new["chapter_starts_seconds"] == original["chapter_starts_seconds"]
    all_rows = new["pickups"]+new["suppressed_pickups"]
    assert sorted(({**r} if "reason" not in r else {k:v for k,v in r.items() if k not in ("reason","occurrences")}
                   for r in all_rows),key=lambda r:r["id"]) == original["pickups"]
    verify_timing(dest)
    print(Counter(r.get("reason","marker") for r in all_rows))
    with (out/"Jelolesek.csv").open("w",encoding="utf-8-sig",newline="") as file:
        writer=csv.writer(file,delimiter=";")
        writer.writerow(["Döntés","Elhangzott környezet (Whisper)",*header])
        for path in paths:
            doc=read(path)
            words=doc["transcript_words"]
            for row in sorted(all_rows,key=lambda r:r["project_seconds"]):
                if row["source"] != Path(doc["source_audio"]).name:
                    continue
                i=min(range(len(words)),key=lambda i:abs(words[i]["start"]-row["source_seconds"]))
                context=" ".join(w["text"].strip() for w in words[max(0,i-8):i+9])
                writer.writerow([row.get("reason","marker – ellenőrizendő"),context,*by_id[row["id"]]])


if __name__=="__main__":
    export(Path(sys.argv[1]))
