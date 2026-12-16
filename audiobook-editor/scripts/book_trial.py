"""Generate experimental drafts from raw recordings. Reference edits are used only by scoring."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
from audiobook_editor.acoustic import frames, islands
from audiobook_editor.arrangement import auto_cut, _analysis
from audiobook_editor.corpus_model import checks_for_review
from audiobook_editor.manuscript import book_tokens
from audiobook_editor.navigation import pdf_index
from audiobook_editor.training import merge_intervals
from audiobook_editor.pause_training import add_pauses


def load(path):
    return json.loads(path.read_text())


def proposals(spans, review, conservative):
    # Stay inside the quiet margins of the detected sound, never jump blindly to restart.
    selected = {round(r["start"]*50): r for r in review
                if not conservative or r["score"] >= .99}
    ranges = []
    for k, (a,b) in enumerate(spans):
        if a not in selected or not k or k+1 == len(spans):
            continue
        left = a/50 - min(.14, (a-spans[k-1][1])/100)
        right = b/50 + min(.14, (spans[k+1][0]-b)/100)
        if ranges and ranges[-1][2] == k-1:
            ranges[-1][1:] = [right,k]
        else:
            ranges.append([left,right,k])
    return [(x,y) for x,y,_ in ranges]


def generate(root, out, items):
    pdf = next(p for p in Path(items[0]["source"]).parent.parent.glob("*.pdf") if not p.name.startswith("."))
    pauses = load(root/"Hideg-szunet-model.json")
    models = load(root/"vegso/szoveg/model.json")
    book = book_tokens(pdf)
    indexed = pdf_index(pdf)[0]
    with TemporaryDirectory() as temp:
        variants = {"Ovatos": [], "Modell": []}
        for item in items:
            source = Path(item["source"])
            analysis = _analysis(source, None, indexed, root/"atirat")
            analysis.pop("_alignment")
            pred = checks_for_review(str(source), analysis["transcript_words"], book, models)["review"]
            spans = islands(frames(source))
            for variant, paths in variants.items():
                intervals = proposals(spans, pred, variant=="Ovatos")
                base = [tuple(c) for g in analysis["retake_groups"] for c in g["suggested_cut"]]
                cuts = merge_intervals(base + intervals)
                groups = [dict(id=f"speech{i}", suggested_cut=[[a,b]]) for i,(a,b) in enumerate(cuts)]
                data = add_pauses(dict(analysis,retake_groups=groups), pauses)
                path = Path(temp)/(variant+source.stem+".json")
                path.write_text(json.dumps(data))
                paths.append(path)
            print(source.stem,len(pred),flush=True)
        for variant, paths in variants.items():
            dest=out/(variant+".song")
            doc = auto_cut(paths, dest, manuscript=pdf)
            print(dest, doc["markers"],doc["warnings"],flush=True)


if __name__ == "__main__":
    root, out = map(Path, sys.argv[1:3])
    items = load(root/"manifest.json")
    generate(root,out,items[:3])
    generate(root,out/"Kontroll",[next(i for i in items if i["book"]=="Hideg" and i["split"]=="test")])
