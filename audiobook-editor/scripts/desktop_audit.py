"""Freeze UI output and compare the project events in source time (Media or RX)."""
import csv,json,sys
from pathlib import Path
from zipfile import ZipFile
from urllib.parse import unquote
import numpy as np
import soundfile as sf
from audiobook_editor.book_layout import decision_file
from audiobook_editor.benchmark import read,digest
from audiobook_editor.training import intersections,merge_intervals
from audiobook_editor.song_reference import xml
from blind_score import check
from score_song import score,length


def reference(song,sources,*,within_song=False):
    with ZipFile(song) as z:
        doc=xml(z,"Song/song.xml")
        pool=xml(z,"Song/mediapool.xml")
    stop=float("inf")
    if within_song:
        from audiobook_editor.training_labels import marker_scale
        stop=next(float(m.get("start")) for m in doc.iter("MarkerEvent") if m.get("markerType")=="3")*marker_scale(doc)
    tempos={float(t.get("tempo")) for t in doc.iter("TempoMapSegment") if float(t.get("start",0))*.5<stop}
    if tempos and tempos!={.5}:
        raise ValueError(tempos)
    ids={}
    events={s.name:[] for s in sources}
    for clip in pool.iter("AudioClip"):
        if clip.find("Url") is None:
            continue
        name=Path(unquote(clip.find("Url").get("url"))).name
        if name not in events:
            continue
        src=next(s for s in sources if s.name==name)
        if within_song and src.parent.name=="RX" and "/RX/" not in unquote(clip.find("Url").get("url")):
            continue
        fmt=clip.find("Attributes[@x_id='format']")
        audio=sf.info(src)
        assert abs(audio.frames-int(fmt.get("frameCount")))<=1 and audio.samplerate==int(fmt.get("sampleRate"))
        assert name not in ids.values()
        ids[clip.get("mediaID")]=name
    unit={"0":1,"2":.5}
    for track in doc.iter("MediaTrack"):
        for e in track.findall("List[@x_id='Events']/AudioEvent"):
            if e.get("mute")=="1" or e.get("clipID") not in ids:
                continue
            assert float(e.get("speed","1"))==1
            scale=unit[e.get("timeFormat")]
            start=float(e.get("start",0))*unit[track.get("timeFormat")]
            if start >= stop:
                continue
            a=float(e.get("offset",0))*scale
            events[ids[e.get("clipID")]].append((start,a,a+float(e.get("length"))*scale))
    return events


def gaps(parts):
    return [(b,c) for (_,b),(c,_) in zip(parts,parts[1:]) if c>b]


def active(src,parts):
    total=0
    with sf.SoundFile(src) as f:
        hop=round(f.samplerate*.01)
        for a,b in parts:
            f.seek(round(a*f.samplerate))
            n=int((b-a)*f.samplerate)//hop
            if n:
                x=f.read(n*hop,always_2d=True)
                total+=int(((x.reshape(n,-1)**2).mean(axis=1)>=10**(-45/10)).sum())
    return total*.01


def run(root,project,song):
    frozen=check(project)
    stamp=project.with_suffix(".freeze.json")
    if stamp.exists():
        assert read(stamp)["sha256"]==frozen["sha256"] and read(stamp)["edl"]==frozen["edl"]
    else:
        stamp.write_text(json.dumps(frozen,ensure_ascii=False,indent=2))
    edl=read(decision_file(project))
    sources=[Path(t["source_audio"]) for t in edl["tracks"]]
    assert len(sources)==len(read(root/"manifest.json"))
    for s,r in zip(sources,read(root/"manifest.json")):
        assert Path(r["source"]).samefile(s) and r["stamp"]==[s.stat().st_size,s.stat().st_mtime_ns]
    hand=reference(song,sources)
    stats=[]
    checks={}
    for s,t in zip(sources,edl["tracks"]):
        rate=t["sample_rate"]
        auto=merge_intervals((r["start_sample"]/rate,r["end_sample"]/rate) for r in t["keep_segments"])
        seq=sorted(hand[s.name])
        assert seq and all(a>=-.001 and b<=sf.info(s).duration+.001 for _,a,b in seq)
        kept=merge_intervals((a,b) for _,a,b in seq)
        cuts=gaps(kept)
        checks[s.name]=dict(kept=kept,gaps=cuts,events=seq)
        proposed=gaps(auto)
        missed=intersections(auto,cuts)
        extra=intersections(kept,gaps([(0,0)]+auto+[(sf.info(s).duration,)*2]))
        matched=sum(any(abs(a-x)<=.15 and abs(b-y)<=.15 for a,b in proposed) for x,y in cuts)
        stats.append(dict(name=s.name,checked=length(kept)+length(cuts),removed=length(cuts),
            missed=length(missed),lost=length(extra),matched=matched,gaps=len(cuts),
            active=active(s,extra),events=len(seq),auto=len(proposed),start=seq[0][0],
            speech_cuts=sum(not c["group_id"].startswith("pause") for c in t["cuts"])))
    result=dict(rows=stats,score=score(stats),active=sum(r["active"] for r in stats),
                manual_sha256=digest(song),project_sha256=frozen["sha256"])
    project.with_suffix(".score.json").write_text(json.dumps(result,indent=2))
    (root/"references.json").write_text(json.dumps(checks))
    with project.with_suffix(".csv").open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=list(stats[0]),delimiter=";")
        writer.writeheader()
        writer.writerows(stats)
    print(result["score"],result["active"],frozen["warnings"])


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
