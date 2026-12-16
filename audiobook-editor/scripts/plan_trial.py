"""Re-run the same approved cuts with and without the take planner; only score after export."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,sys
from audiobook_editor.take_plan import plan
from audiobook_editor.benchmark import read
from audiobook_editor.manuscript import book_tokens
from audiobook_editor.arrangement import auto_cut
from audiobook_editor.reporting import build_analysis
from audiobook_editor.audio_io import probe
from score_song import compare,score
from neural_report import audit


def run(root,baseline,out,challenger=None,cache=None,mel_cache=None):
    if challenger:
        from audiobook_editor.benchmark import EditingModel
        from audiobook_editor.take_plan import consensus
        import numpy as np
        model=EditingModel(challenger)
    out.mkdir(parents=True,exist_ok=False)
    items={Path(i["source"]).stem:i for i in read(root/"manifest.json")}
    proposals=read(baseline/"review.json")
    results={}
    for name in ("Hideg-kontroll","Orangyal-kontroll","Hideg-1-3"):
        tracks=read(baseline/(name+".edl.json"))["tracks"]
        sources=[Path(r["source_audio"]) for r in tracks]
        pdf,=[f for f in sources[0].parent.parent.glob("*.pdf") if not f.name.startswith(".")]
        book=book_tokens(pdf)
        log={}
        with TemporaryDirectory() as tmp:
            files={"strict":[],"v2":[]}
            if mel_cache:
                files["guarded"]=[]
            for s,t in zip(sources,tracks):
                tr=read(root/"atirat"/(s.stem+".json"))
                if not Path(tr["source"]).samefile(s):
                    raise ValueError(s)
                cuts=[c["proposed_seconds"] for c in t["cuts"]+t["skipped_at_chapters"]]
                if challenger:
                    with np.load(cache/(s.stem+".npz")) as f:
                        x=f["x"]
                    picked,review=consensus(tr["words"],book,cuts,proposals[s.stem],
                                            model.predict(x,s,mel_cache),x[:,7]>0,model.threshold)
                else:
                    picked,review=plan(tr["words"],book,cuts,proposals[s.stem])
                log[s.stem]=dict(selected=picked,review=review)
                for variant in files:
                    spans=cuts+([[p["start"],p["end"]] for p in picked] if variant!="strict" else [])
                    doc=build_analysis(s,probe(s),tr,[])
                    doc["coverage_guard"]=variant=="guarded"
                    if variant!="strict":
                        doc["decision_log"]=dict(selected=picked,review=review)
                    doc["retake_groups"]=[dict(id=f"tf{i}",suggested_cut=[span]) for i,span in enumerate(spans)]
                    f=Path(tmp)/(variant+s.stem+".json")
                    f.write_text(json.dumps(doc))
                    files[variant].append(f)
            results[name]={}
            for variant,paths in files.items():
                dest=out/variant/(name+".song")
                edl=auto_cut(paths,dest,manuscript=pdf)
                rows=[compare(items[s.stem],dest) for s in sources]
                active=sum(r[-1] for s in sources for r in audit(items[s.stem],dest) if r[1]=="téves kivágás")
                result=dict(score=score(rows),active_lost=round(active,3),warnings=edl["warnings"],
                            edits=sum(len(t["cuts"]) for t in edl["tracks"]))
                print(name,variant,result,flush=True)
                results[name][variant]=result
        (out/(name+".json")).write_text(json.dumps(log,indent=2,ensure_ascii=False))
        (out/"scores.json").write_text(json.dumps(results,indent=2,ensure_ascii=False))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
