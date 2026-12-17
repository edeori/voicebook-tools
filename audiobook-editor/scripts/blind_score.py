"""Verify the frozen trial before any access to manually edited clips."""
from audiobook_editor.studio_one import review_in_seconds
from pathlib import Path
import sys,json,csv
from zipfile import ZipFile
import soundfile as sf
from audiobook_editor.book_layout import decision_file
from audiobook_editor.benchmark import read,digest
from audiobook_editor.arrangement import _active_edge
from audiobook_editor.training_labels import verified_edits
from score_song import xml,compare,score
from neural_report import audit


def check(project):
    edl=read(decision_file(project))
    with ZipFile(project) as z:
        assert z.testzip() is None
        doc=xml(z,"Song/song.xml")
        review_in_seconds(doc)
        pool=xml(z,"Song/mediapool.xml")
        media={c.get("mediaID"):Path(c.find("Url").get("url")[7:]) for c in pool.iter("AudioClip")}
        tracks=list(doc.iter("MediaTrack"))
        assert len(tracks)==len(media)==len(edl["tracks"])==len(list(xml(z,"Devices/audiomixer.xml").iter("AudioTrackChannel")))
        end=0
        timing=[]
        for t,r in zip(tracks,edl["tracks"]):
            s=Path(r["source_audio"])
            seq=list(t.iter("AudioEvent"))
            assert float(seq[0].get("start"))>=end-1e-6
            with sf.SoundFile(s) as audio:
                rate=audio.samplerate
                for ev,seg in zip(seq,r["keep_segments"],strict=True):
                    assert s.samefile(media[ev.get("clipID")])
                    at=float(ev.get("start"))
                    assert abs(seg["timeline_seconds"]-at)<1e-5
                    offset=round(float(ev.get("offset"))*rate)
                    size=round(float(ev.get("length"))*rate)
                    assert offset==seg["start_sample"] and offset+size==seg["end_sample"]<=len(audio)
                    end=at+size/rate
                def edge(idx,reverse):
                    seg=r["keep_segments"][idx]
                    a,b=seg["start_sample"],seg["end_sample"]
                    return seg["timeline_seconds"]+(_active_edge(audio,a,b,reverse)-a)/rate
                timing.append([s.name,edge(0,False),edge(1,False)-edge(0,True) if len(seq)>1 else None,edge(-1,True)])
        marks=[(float(m.get("start")),m.get("name")) for m in doc.iter("MarkerEvent") if m.get("markerType")=="0"]
        assert len(marks)==len(edl["markers"])
    return dict(sha256=digest(project),edl=digest(decision_file(project)),timing=timing,
                warnings=edl["warnings"],markers=marks,tracks=len(tracks),pickups=len(edl["pickups"]))


def evaluate(root,song,project):
    frozen=check(project)
    stamp=root/(project.stem+".freeze.json")
    if stamp.exists():
        assert read(stamp)["sha256"]==frozen["sha256"]
    stamp.write_text(json.dumps(frozen,ensure_ascii=False,indent=2))
    dest=root/"reference"
    dest.mkdir(exist_ok=True)
    records=read(root/"manifest.json")[:frozen["tracks"]]
    results=[]
    diffs=[]
    for i,item in enumerate(records,1):
        src=Path(item["source"])
        path=dest/(src.stem+".json")
        item.update(song=str(song),labels=str(path),split="train" if i<=16 else "dev" if i<=19 else "test")
        if not path.exists() or not read(path)["checks"]["verified_events"]:
            checks=verified_edits(item,dict(source_audio=str(src),duration_seconds=item["seconds"]))
            path.write_text(json.dumps(dict(checks=checks),ensure_ascii=False))
        checks=read(path)["checks"]
        print(src.name,checks["events"],checks["verified_events"],checks["verified_gaps"],flush=True)
        results.append(compare(item,project))
        diffs.extend(audit(item,project))
    with (root/(project.stem+".csv")).open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.writer(stream,delimiter=";")
        writer.writerow(["Forrás","Eltérés","Projekt mp","Forrás kezdete","Forrás vége","Hossz mp","Aktív hang mp"])
        writer.writerows(diffs)
    active=sum(r[-1] for r in diffs if r[1]=="téves kivágás")
    if not sum(r["checked"] for r in results):
        raise ValueError("No verified overlapping audio")
    summary=dict(rows=results,score=score(results),active=round(active,3))
    (root/(project.stem+".score.json")).write_text(json.dumps(summary,indent=2))
    (root/(project.stem+".manifest.json")).write_text(json.dumps(records,ensure_ascii=False,indent=2))
    print(summary["score"],summary["active"],flush=True)


if __name__=="__main__":
    evaluate(*map(Path,sys.argv[1:]))
