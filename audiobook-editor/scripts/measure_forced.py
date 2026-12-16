"""Re-run the same source-time estimates, keeping human decisions out of alignment."""
import json,sys
from pathlib import Path
from collections import Counter
import soundfile as sf
from audiobook_editor.benchmark import read
from audiobook_editor.join_review import Manuscript
from audiobook_editor.word_timing import AcousticReview
from audiobook_editor.forced_alignment import HungarianCTC,ForcedReview
from report_joins import matches


def measure(root,previous,folder):
    model=HungarianCTC(folder/"hu-ctc")
    records=read(previous/"meres/results.json")
    for item in read(root/"manifest.json"):
        src=Path(item["source"])
        subset=[r for r in records if r["source"]==src.stem]
        if not subset:
            continue
        pdf,=[p for p in src.parent.parent.glob("*.pdf") if not p.name.startswith(".")]
        with sf.SoundFile(src) as audio:
            review=ForcedReview(AcousticReview(read(root/"atirat"/(src.stem+".json"))["words"],
                                               Manuscript(pdf),audio),model)
            for r in subset:
                new=review.refine(audio,r["pred"],r["span"])
                r["forced"]=new
                r["exact"]=matches(new["seconds"],r["ref"])
    print(Counter((r["forced"]["timing"],r["forced"]["ctc_status"],r["exact"]) for r in records))
    (folder/"audit.json").write_text(json.dumps(records,indent=2,ensure_ascii=False))


if __name__=="__main__":
    measure(*map(Path,sys.argv[1:]))
