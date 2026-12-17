"""List source discrepancies and their review positions in each exported song."""
import csv
from audiobook_editor.studio_one import review_in_seconds
from trial_report import verify
from score_song import Path, sys, json, ZipFile, xml, events, intersections, merge_intervals
from bisect import bisect_right


def differences(item,project):
    source=Path(item["source"])
    checks=json.loads(Path(item["labels"]).read_text())["checks"]
    seq=events(project,source,False)
    kept=merge_intervals((a,b) for t,a,b in seq)
    cuts=[(b,c) for (_,b),(c,_) in zip(kept,kept[1:])]
    for label,regions in [("Kézi szerint megtartandó",intersections(cuts,checks["kept"])),
                          ("Kézi szerint kivágandó",intersections(kept,checks["gaps"]))]:
        for a,b in regions:
            if b-a<.5:
                continue
            t,x,y=min(seq,key=lambda e:max(0,e[1]-a,a-e[2]))
            yield [source.stem,label,round(t+max(0,min(a,y)-x),3),round(a,3),round(b,3),round(b-a,3)]


if __name__=="__main__":
    d,out=map(Path,sys.argv[1:3])
    items=json.loads((d/"manifest.json").read_text())
    folder=out/"StudioOne"
    for project in [folder/"Teljes.song",folder/"Vedett.song"]:
        marks=verify(project)
        print(project.name,marks[-1])
        with project.with_suffix(".csv").open("w",encoding="utf-8-sig") as f:
            w=csv.writer(f,delimiter=";")
            w.writerow(["Forrás","Eltérés","Projekt (s)","Forrás eleje (s)","Forrás vége (s)","Hossz (s)"])
            for i in items[:3]:
                w.writerows(sorted(differences(i,project),key=lambda r:r[2]))
    with ZipFile(folder/"AB-reszletek.song") as z:
        doc=xml(z,"Song/song.xml")
        review_in_seconds(doc)
        assert z.testzip() is None
        tracks=list(doc.iter("MediaTrack"))
        assert len(tracks)==14
        last=0
        for track in tracks:
            ev=list(track.iter("AudioEvent"))
            assert float(ev[0].get("start"))>=last
            last=max(float(e.get("start"))+float(e.get("length")) for e in ev)
        print("AB",last)
