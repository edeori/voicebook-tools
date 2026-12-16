from pathlib import Path
import sys,json
import soundfile as sf
from audiobook_editor.benchmark import read,digest
from audiobook_editor.pause_adapt import candidates,fit,calibrate,apply,label_pauses
from audiobook_editor.arrangement import auto_cut
from blind_score import evaluate


def run(root,pdf):
    items=read(root/"Hoseg-proba.manifest.json")
    frozen=read(root/"Hoseg-proba.freeze.json")
    assert frozen["sha256"]==digest(root/"kezdeti/Hoseg-proba.song")
    assert frozen["edl"]==digest(root/"kezdeti/Hoseg-proba.edl.json")
    assert len(items)==22
    rows={}
    labeled={"train":[],"dev":[]}
    folder=root/"szunet"
    folder.mkdir(exist_ok=True)
    for item in items:
        source=Path(item["source"])
        path=folder/(source.stem+".json")
        if not path.exists():
            words=read(root/"atirat"/(source.stem+".json"))["words"]
            path.write_text(json.dumps(candidates(source,words)))
        rows[source]=read(path)
        if item["split"]=="test":
            continue
        checks=read(Path(item["labels"]))["checks"]
        labeled[item["split"]].extend(label_pauses(rows[source],checks,str(source)))
    model=calibrate(labeled["dev"],fit(labeled["train"]))
    (root/"szunet-model.json").write_text(json.dumps(model,indent=2))
    print("fit",model["examples"],model["positives"],model["threshold"],flush=True)
    paths=[]
    for src,options in rows.items():
        doc=read(root/"analysis"/(src.stem+".json"))
        with sf.SoundFile(src) as audio:
            adjusted=apply(doc,options,model,audio)
        path=folder/(src.stem+".analysis.json")
        path.write_text(json.dumps(adjusted,ensure_ascii=False))
        paths.append(path)
    project=root/"Hoseg.song"
    if not project.exists():
        auto_cut(paths,project,manuscript=pdf)
    evaluate(root,Path(items[0]["song"]),project)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
