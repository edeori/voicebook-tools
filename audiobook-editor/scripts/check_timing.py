"""Generate and read back editable control projects, without using labels for inference."""
import sys,json
from pathlib import Path
from audiobook_editor.benchmark import read,digest
from audiobook_editor.arrangement import auto_cut
from blind_score import check
from timing_data import progress


def run(root,versions):
    items=read(root/"index.json")
    for number,name in enumerate(versions):
        folder=root/"studio"/name
        folder.mkdir(parents=True,exist_ok=True)
        for i,b in enumerate(["Onharckep","Hideg","Hoseg","Orangyal"]):
            progress(root,87+10*(number+i/4)/len(versions),"Studio One · visszamérés",name+" · "+b)
            subset=[r for r in items if r["book"]==b and r["split"]=="test"]
            sources=[Path(r["source"]) for r in subset]
            cache={src.resolve():Path(read(root/"files"/r["file"])["tr"]) for src,r in zip(sources,subset)}
            pdf=next(sources[0].parents[2 if b=="Onharckep" else 1].glob("*.pdf"))
            model=root/name/"model.json"
            dest=folder/(b+".song")
            if not dest.exists():
                auto_cut(sources,dest,pause_model=model,manuscript=pdf,cache=cache)
            report=check(dest)
            edl=read(dest.with_suffix(".edl.json"))
            tracks=edl["tracks"]
            assert len(tracks)==len(sources)
            report["unmatched"]=sum(t["coverage"]["unmatched_after"] for t in tracks)
            report["retakes"]=[(Path(t["source_audio"]).name,c["start_sample"],c["end_sample"])
                for t in tracks for c in t["cuts"] if not c["group_id"].startswith("pause")]
            report["model"]=digest(model)
            report["cuts"]=sum(len(t["cuts"]) for t in tracks)
            dest.with_suffix(".audit.json").write_text(json.dumps(report,indent=2,ensure_ascii=False))
            print(name,b,report["cuts"],len(report["retakes"]),report["unmatched"],flush=True)


if __name__=="__main__":
    run(Path(sys.argv[1]),sys.argv[2:])
