"""Portable listening sheet with short mono excerpts, no links to the full recordings."""
from base64 import b64encode
from html import escape
from io import BytesIO
from pathlib import Path
import csv,sys
import soundfile as sf
import soxr
import numpy as np
from audiobook_editor.benchmark import read
from audiobook_editor.manuscript import alignment
from audiobook_editor.navigation import pdf_index


def excerpt(path,start,end):
    with sf.SoundFile(path) as f:
        f.seek(round(max(0,start)*f.samplerate))
        audio=f.read(round((end-max(0,start))*f.samplerate),always_2d=True,dtype="float32")
        return soxr.resample(audio.mean(1),f.samplerate,16000)


def player(audio):
    stream=BytesIO()
    sf.write(stream,audio,16000,format="WAV",subtype="PCM_16")
    return '<audio controls preload="none" src="data:audio/wav;base64,'+b64encode(stream.getvalue()).decode()+'"></audio>'


def review(old,root):
    folder=root/"marker-szures"
    titles=dict(Hoseg="Hőség",Hideg="Hideg polgárháború",Orangyal="Légy az őrangyalom")
    html=['''<!doctype html><html lang="hu"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Felolvasás ellenőrzése</title><style>
body{max-width:920px;margin:auto;padding:2em;background:#f5f4ee;color:#163637;font:17px/1.5 system-ui}
article{background:white;border-radius:12px;padding:1.2em;margin:1em 0}h3{margin:0}a{color:#006862}
section{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:18px}audio{width:100%}
</style><h1>Felolvasás ellenőrzése</h1>
<a href="#manual">Kézi cserék a három könyvben ↓</a>
<h2>Hőség · ellenőrizendő szavak</h2>
<p>A második felismerő is a Whisper változatát támogatta. A jelentésről meghallgatás után lehet dönteni.
A lejátszók a nyers hangot mutatják. A megadott idő a szűrt projektben érvényes.</p>''']
    edl=read(folder/"Hoseg-szurt.edl.json")
    with (folder/"Jelolesek.csv").open(encoding="utf-8-sig") as file:
        by_id={r[2]:r for r in csv.reader(file,delimiter=";")}
    for row in edl["pickups"]:
        r=by_id[row["id"]]
        source=edl["tracks"][row["track"]-1]["source_audio"]
        sound=excerpt(source,row["source_seconds"]-4,row["end_seconds"]+4)
        html.append(f'<article><h3>{escape(r[7])} → {escape(r[8])} · {r[6]}. oldal · {r[3]}</h3>'
                    f'<p>PDF · {escape(r[9])}</p><p>Whisper · {escape(r[1])}</p>{player(sound)}</article>')
    html.append('''<h2 id="manual">Kézzel cserélt szakaszok</h2>
    <p>A csere ténye igazolt. Az okát a projekt nem rögzíti. A két átirat gépi, a PDF-részletet szövegillesztés adja.
    A pótfelvétel lejátszója a csereklippek hangját fűzi össze, a keverés és a köztes szünetek nélkül.</p>''')
    table=[]
    for book,rows in read(folder/"replacements.json").items():
        base=root if book=="Hoseg" else old
        sources={Path(x["source"]).name:Path(x["source"]) for x in
                 read(base/("Hoseg.manifest.json" if base==root else "manifest.json")) if x["book"]==book}
        display=[]
        tokens,pages,_=pdf_index(next(sources[rows[0]["source"]].parent.parent.glob("*.pdf")),display=display)
        html.append(f'<h2>{titles[book]}</h2>')
        cache={}
        for i,row in enumerate(rows,1):
            src=sources[row["source"]]
            if src not in cache:
                words=read(base/"atirat"/(src.stem+".json"))["words"]
                cache[src]=words,alignment(words,tokens)
            words,mapping=cache[src]
            pos=sorted(j for k,j in mapping.items() if row["start"] <= (words[k]["start"]+words[k]["end"])/2 < row["end"])
            page=pdf="bizonytalan"
            if len(pos)>=2 and pos[-1]-pos[0]<150:
                page=str(pages[pos[0]])
                pdf=" ".join(display[max(0,pos[0]-5):pos[-1]+6])
            raw=excerpt(src,row["start"],row["end"])
            fixed=np.concatenate([excerpt(c["source"],c["offset"],c["offset"]+(c["end"]-c["t"])) for c in row["chunks"]])
            text=read(folder/f"{book}-{i}.json")["corrected"].strip()
            table.append([titles[book],src.name,row["start"],row["end"],page,pdf,row["transcript"],text])
            print(book,i,page,pdf[:45])
            html.append(f'<article><h3>{i}. · {escape(src.name)} · {row["start"]:.2f} s · {page}. oldal</h3>'
                        f'<p>PDF · {escape(pdf)}</p><section><div><b>Eredeti</b>{player(raw)}{escape(row["transcript"])}</div>'
                        f'<div><b>Pótfelvétel</b>{player(fixed)}{escape(text)}</div></section></article>')
    (folder/"Meghallgatas.html").write_text("\n".join(html)+"</html>")
    with (folder/"Kezileg-cserelt.csv").open("w",encoding="utf-8-sig",newline="") as file:
        writer=csv.writer(file,delimiter=";")
        writer.writerow(["Könyv","Forrás","Kezdet (s)","Vége (s)","Oldal","PDF-környezet","Eredeti átirat","Pótfelvétel átirata"])
        writer.writerows(table)


if __name__=="__main__":
    review(*map(Path,sys.argv[1:]))
