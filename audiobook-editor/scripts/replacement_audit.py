"""Find source-time replacement spans and verify repair audio against rendered chapters."""
from pathlib import Path
from zipfile import ZipFile
from bisect import bisect_right
import json,sys
import soundfile as sf
from audiobook_editor.song_reference import xml
from audiobook_editor.training_labels import marker_scale,anchored
from audiobook_editor.benchmark import read


def spans(song,sources):
    with ZipFile(song) as z:
        pool=xml(z,'Song/mediapool.xml')
        doc=xml(z,'Song/song.xml')
    clips={c.get('mediaID'):c.find('Url').get('url') for c in pool.iter('AudioClip') if c.find('Url') is not None}
    marks=sorted(float(m.get('start',0))*marker_scale(doc) for m in doc.iter('MarkerEvent') if m.get('markerType')!='3')
    mixes=sorted(song.parent.glob("Mixdown/Mixdown/Mixdown - [0-9][0-9] *.wav"))
    segments=[]
    repairs=[]
    for track in doc.iter('MediaTrack'):
        for ev in track.findall("List[@x_id='Events']/AudioEvent"):
            url=clips.get(ev.get("clipID"),"")
            if ev.get('mute')=='1' or ev.get('speed','1')!='1':
                continue
            t=float(ev.get("start",0))*{"0":1,"2":.5}[track.get("timeFormat")]
            scale={"0":1,"2":.5}[ev.get("timeFormat")]
            length=float(ev.get("length"))*scale
            offset=float(ev.get("offset",0))*scale
            name=Path(url).name
            if name in sources and '/RX/' in url:
                segments.append((t,t+length,offset,offset+length,name))
            if 'jav' not in name.lower():
                continue
            src=song.parent.parent/("RX" if "/RX/" in url else "")/name
            k=bisect_right(marks,t+.02)-1
            if not 0<=k<len(marks):
                continue
            options=[mixes[k]] if len(mixes)==len(marks) else [x for x in mixes if x.name.startswith(f"Mixdown - {k+1:02} ")]
            verified=False
            if len(options)==1 and src.exists():
                with sf.SoundFile(src) as raw,sf.SoundFile(options[0]) as mix:
                    size=min(length*.8,1.5)
                    delta=(length-size)/2
                    verified=anchored(raw,mix,offset+delta,t-marks[k]+delta,size)
            repairs.append(dict(t=t,end=t+length,offset=offset,source=str(src),verified=bool(verified)))
    result=[]
    segments.sort()
    for left,right in zip(segments,segments[1:]):
        if left[4]!=right[4] or right[2]<=left[3] or right[0]<=left[1]:
            continue
        chunks=[c for c in repairs if min(c["end"],right[0])-max(c["t"],left[1])>.05]
        if chunks:
            result.append(dict(source=left[4],start=left[3],end=right[2],timeline=left[1],
                               chunks=sorted(chunks,key=lambda c:c["t"])))
    return result,repairs


def audit(old,root,out):
    out.mkdir(exist_ok=True,parents=True)
    data={}
    for book,items,base in [('Hoseg',read(root/'Hoseg.manifest.json'),root)]+[
            (b,[r for r in read(old/'manifest.json') if r['book']==b],old) for b in ('Hideg','Orangyal')]:
        song=Path(items[0]['song'])
        results,repairs=spans(song,{Path(i['source']).name for i in items})
        print(book,len(repairs),sum(r['verified'] for r in repairs),len(results),flush=True)
        for row in results:
            words=read(base/'atirat'/(Path(row['source']).stem+'.json'))['words']
            row['transcript']=' '.join(w['text'] for w in words if row['start']<=(w['start']+w['end'])/2<row['end'])
            print(row['source'],round(row['start'],2),len(row['chunks']),sum(x['verified'] for x in row['chunks']),row['transcript'][:55])
        data[book]=results
    (out/'replacements.json').write_text(json.dumps(data,indent=2,ensure_ascii=False))


if __name__=="__main__":
    audit(*map(Path,sys.argv[1:]))
