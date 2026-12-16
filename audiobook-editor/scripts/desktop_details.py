"""Measure explicit pause proposals separately from the trimming of chapter handles."""
import sys
from pathlib import Path
import soundfile as sf
from audiobook_editor.benchmark import read
from audiobook_editor.training import intersections
from audiobook_editor.arrangement import _active_edge
from score_song import length
from desktop_audit import active


def details(root):
    refs=read(root/"references.json")
    lines=["","## A szerkesztési szabályok és a szünetmodell külön mérése","",
           "A fenti időalapú mérés az eredetiből eltávolított, majd üres idővel pótolt csendeket is kivágásként számolja. Az alábbi táblázat csak a modell kifejezett rövidítéseit méri. A pontosság az ezekből kézzel is kivett idő aránya. A viszonyítás a kézi projekt mind a 173 belső forrásrését tartalmazza, beleértve a nagyon rövid réseket is.","",
           "| Futás | Fájlok | Rövidítés | Közös s | Többlet s | Pontosság | Lefedettség | Egyéb többlet a határokon s |",
           "|---|---|---:|---:|---:|---:|---:|---:|"]
    for stem,title in [("Onharckep","Vakteszt"),("Onharckep-visszatanitva","Visszatanítás")]:
        e=read(root/(stem+".edl.json"))
        result=read(root/(stem+".score.json"))
        times=[]
        for t in e["tracks"]:
            with sf.SoundFile(t["source_audio"]) as f:
                for s in t["keep_segments"]:
                    a,b=s["start_sample"],s["end_sample"]
                    if b-a<.1*f.samplerate:
                        continue
                    times.append((s["timeline_seconds"],s,f.name))
        marks=[(ts,lab) for ts,lab in e["markers"] if ". fejezet · " in lab]
        assert len(marks)==12
        for ts,lab in marks:
            i=next(i for i,(when,_,_) in enumerate(times) if when>=ts)
            def edge(i,rev):
                start,seg,path=times[i]
                a,b=seg["start_sample"],seg["end_sample"]
                with sf.SoundFile(path) as f:
                    return start+(_active_edge(f,a,b,rev)-a)/f.samplerate
            assert abs(edge(i,False)-ts-.5)<.011 and abs(edge(i+1,False)-edge(i,True)-3)<.011,lab
        for start,name in [(0,"1–12."),(9,"10–12.")]:
            common=wrong=total=count=0
            for t in e["tracks"][start:]:
                ref=refs[Path(t["source_audio"]).name]
                cuts=[(c["start_sample"]/t["sample_rate"],c["end_sample"]/t["sample_rate"]) for c in t["cuts"]]
                count+=len(cuts)
                common+=length(intersections(cuts,ref["gaps"]))
                wrong+=length(intersections(cuts,ref["kept"]))
                total+=length(ref["gaps"])
            other=sum(r["lost"] for r in result["rows"][start:])-wrong
            lines.append(f"| {title} | {name} | {count} | {common:.2f} | {wrong:.2f} | {100*common/(common+wrong):.2f}% | {100*common/total:.2f}% | {other:.2f} |")
    lines.extend(["","Mindkét projektben mind a 12 fejezetjelölés után 0,5 másodperc a felvezetés, a címek után 3 másodperc a szünet (11 ms tűréssel). Az első fájl elején a külön szerző- és könyvcímbemondást a rendszer nem tudta fejezetként igazolni. Az 50. oldalon külön marker van, a 100. oldalt a 12. fejezet markere jelöli.",
        "A vaktesztben egyetlen ismétlés sem kapott automatikus törlést. A teszt így a hangzó szövegben előforduló újrakezdések felismerését nem igazolja. A második modell kontrollján kevesebb a többletkivágás, a teljes kézi lefedettség nem javult. A telepítő a háromkönyves modellt tartalmazza."])
    report=root/"Riport.md"
    report.write_text(report.read_text().split("## A szerkesztési szabályok")[0].rstrip()+"\n"+"\n".join(lines)+"\n")
    print("\n".join(lines[6:10]))


if __name__=="__main__":
    details(Path(sys.argv[1]))
