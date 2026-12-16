"""Compare the same boundary predictions before and after timing refinement."""
import sys,json
from pathlib import Path
from collections import Counter
import soundfile as sf
from audiobook_editor.benchmark import read
from audiobook_editor.join_review import Manuscript
from audiobook_editor.word_timing import AcousticReview
from report_joins import matches


def measure(root,previous,out):
    out.mkdir(exist_ok=True,parents=True)
    records=[]
    for item in read(root/"manifest.json"):
        if item["split"]!="test":
            continue
        source=Path(item["source"])
        pdf,=[f for f in source.parent.parent.glob("*.pdf") if not f.name.startswith(".")]
        words=read(root/"atirat"/(source.stem+".json"))["words"]
        with sf.SoundFile(source) as audio:
            review=AcousticReview(words,Manuscript(pdf),audio)
            print(source.stem,len(review.changes),len(words),flush=True)
            (out/(source.stem+".json")).write_text(json.dumps(review.changes,ensure_ascii=False))
            for r in read(previous/"joins.json"):
                if r["source"]!=source.stem:
                    continue
                new=review.refine(audio,r["pred"],r["span"])
                records.append(dict(**r,adjusted=new,match=matches(new["seconds"],r["ref"])))
    assert len(records)==len(read(previous/"joins.json"))
    print(Counter((r["adjusted"]["status"],r["adjusted"]["timing"],r["match"]) for r in records))
    (out/"results.json").write_text(json.dumps(records,indent=2))


if __name__=="__main__":
    measure(*map(Path,sys.argv[1:]))
