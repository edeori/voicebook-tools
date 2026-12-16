"""Measure edited source coverage from the Studio One archives, with rebased A/B excerpts."""
import sys
import hashlib
from pathlib import Path
from zipfile import ZipFile
from types import SimpleNamespace
import json
import soundfile as sf
from audiobook_editor.training import intersections, merge_intervals
from audiobook_editor.song_reference import xml
from audiobook_editor.training_labels import marker_scale
from audiobook_editor.studio_one import write_arrangement


def events(path, source, manual):
    with ZipFile(path) as archive:
        song = xml(archive,"Song/song.xml")
        pool = xml(archive,"Song/mediapool.xml")
    media, = [c.get("mediaID") for c in pool.iter("AudioClip")
              if c.find("Url").get("url").endswith("/RX/"+source.name)]
    end = next(float(m.get("start")) for m in song.iter("MarkerEvent") if m.get("markerType")=="3") * marker_scale(song)
    result=[]
    for track in song.iter("MediaTrack"):
        for e in track.findall("List[@x_id='Events']/AudioEvent"):
            if e.get("clipID") != media or e.get("mute")=="1":
                continue
            assert float(e.get("speed","1")) == 1
            unit = {"0":1,"2":.5}[e.get("timeFormat")]
            timeline = float(e.get("start",0))*{"0":1,"2":.5}[track.get("timeFormat")]
            if timeline >= end:
                continue
            offset = float(e.get("offset",0))*unit
            result.append((timeline,offset,offset+float(e.get("length"))*unit))
    return sorted(result)


def length(parts):
    return sum(b-a for a,b in parts)


def compare(item, path, start=0, stop=None):
    source = Path(item["source"])
    checks = json.loads(Path(item["labels"]).read_text())["checks"]
    assert hashlib.sha256(Path(item["song"]).read_bytes()).hexdigest()==checks["song_sha256"]
    auto = events(path,source,False)
    hand = events(item["song"],source,True)
    spans = merge_intervals((a,b) for _,a,b in auto)
    window = [(start,stop or item["seconds"])]
    keep = intersections(window,checks["kept"])
    gaps = intersections(window,checks["gaps"])
    missed = length(intersections(spans,gaps))
    lost = length(keep)-length(intersections(spans,keep))
    exact = sum(any(abs(b-x)<=.15 and abs(a-y)<=.15 for (_,b),(a,_) in zip(spans,spans[1:])) for x,y in gaps)
    def clock(seq):
        return [seq[0][0],max(t+b-a for t,a,b in seq)]
    return dict(name=source.stem,checked=length(keep)+length(gaps),removed=length(gaps),
                missed=missed,lost=lost,matched=exact,gaps=len(gaps),auto=clock(auto),manual=clock(hand))


def score(data):
    sums={k:sum(r[k] for r in data) for k in ("checked","removed","lost","missed","matched","gaps")}
    hit=sums["removed"]-sums["missed"]
    return [round(v,2) for v in (100*(1-(sums["lost"]+sums["missed"])/sums["checked"]),
            100*hit/max(.0001,hit+sums["lost"]),100*hit/max(.0001,sums["removed"]),
            sums["lost"],sums["missed"],sums["matched"],sums["gaps"])]


def excerpts(items, path, windows, dest):
    tracks,marks=[],[]
    cursor=0
    for index,lo,hi in windows:
        item=items[index]
        source=Path(item["source"])
        info=sf.info(source)
        for label, file in [("Kézi",item["song"]),("Auto",path)]:
            parts=[]
            for t,a,b in events(file,source,label=="Kézi"):
                if b<=lo or a>=hi:
                    continue
                clock=t+max(0,lo-a)
                if not parts:
                    base=clock
                parts.append(dict(timeline_seconds=cursor+clock-base,
                              start_sample=round(max(lo,a)*info.samplerate),
                              end_sample=round(min(hi,b)*info.samplerate),crossfade_samples=0))
            name=f"{label} · {source.stem} · {lo}–{hi} s"
            marks.append((cursor,name))
            tracks.append(SimpleNamespace(source=source,audio=info,segments=parts,label=name))
            cursor=max(p["timeline_seconds"]+(p["end_sample"]-p["start_sample"])/info.samplerate for p in parts)+2
    write_arrangement(dest,dest.stem,tracks,marks,cursor)


if __name__=="__main__":
    root,out=map(Path,sys.argv[1:3])
    items=json.loads((root/"manifest.json").read_text())
    for p in sorted(out.rglob("[!._]*.song")):
        if p.name.startswith("AB-"):
            continue
        selected = [items[11]] if "Kontroll" in p.parts else items[:3]
        rows = [compare(i,p) for i in selected]
        print(p.relative_to(out),score(rows))
        for r in rows:
            print(r["name"],score([r]),[round(t,1) for t in r["auto"]], [round(t,1) for t in r["manual"]])
