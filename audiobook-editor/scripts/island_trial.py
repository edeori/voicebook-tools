"""Experimental refit on other training recordings only. Classify consecutive speech spans."""
import sys,json
from pathlib import Path
from tempfile import TemporaryDirectory
from audiobook_editor.acoustic import acoustic_rows, islands, frames
from audiobook_editor.corpus_model import text_rows, predict
from audiobook_editor.training import fit, merge_intervals
from audiobook_editor.arrangement import auto_cut, _analysis
from audiobook_editor.pause_training import add_pauses
from audiobook_editor.navigation import pdf_index
from book_trial import load


def context(rows, model):
    unique={}
    for row in rows:
        a=row["start"]
        p=predict(model,row)
        if a not in unique:
            unique[a]=[row,p]
        elif p>unique[a][1]:
            unique[a]=[row,p]
    rows=list(unique.values())
    def vec(i):
        if not 0<=i<len(rows):
            return [0]*5
        row,p=rows[i]
        f=row["features"]
        return [p,f[13],f[16],f[0],f[1]]
    for i,(r,p) in enumerate(rows):
        f=r["features"]
        x=f+[p,f[13]*min(f[12],6),int(f[13]==0),int(f[13]>.7)]
        for j in [-2,-1,1,2]:
            x+=vec(i+j)
        yield dict(r,features=x)


def refit(d,items,model):
    examples=[]
    for item in items[3:]:
        if item["split"]!="train":
            continue
        rows=load(d/"szoveg"/(Path(item["source"]).stem+".json"))
        for r in context(rows,model):
            r.update(label=int(r["action"]!="keep"),decision=r["start"])
            examples.append(r)
    m=fit(examples)
    m["features"]=["feature"+str(i) for i in range(len(m["mean"]))]
    return m


def decide(rows,spans,threshold):
    decision={round(50*r["start"]):r["p"] for r in rows}
    seq=[decision.get(a,0) for a,b in spans]
    cuts=[]
    for k,(a,b) in enumerate(spans):
        if not k or k+1==len(spans):
            continue
        if seq[k]<threshold and not (seq[k]>.35 and min(seq[k-1],seq[k+1])>threshold):
            continue
        left=spans[k-1][1]
        right=spans[k+1][0]
        start=(left+min((a-left)*.5,12))/50
        end=(right-min((right-b)*.5,9))/50
        if cuts and cuts[-1][2]==k-1:
            cuts[-1][1:]=[end,k]
        else:
            cuts.append([start,end,k])
    return [(x,y) for x,y,_ in cuts]


def guard(cuts,words,mapping):
    # Protect a matched passage unless the neighbouring take covers it too.
    from bisect import bisect_left
    from rapidfuzz.fuzz import ratio
    positions=sorted(((w["start"]+w["end"])/2,i) for i,w in enumerate(words))
    times=[t for t,i in positions]
    tokens=[words[i]["norm"] for _,i in positions]
    for a,b in cuts:
        i,j=bisect_left(times,a),bisect_left(times,b)
        aligned=sum(k in mapping for _,k in positions[i:j])
        if aligned >= 2 or (aligned and j-i<=2):
            phrase=tokens[i:j]
            if j-i<2 or max(ratio(phrase,tokens[k:k+j-i]) for k in range(j,j+6)) < 80:
                continue
        yield a,b


def run(d,out):
    items=load(d/"manifest.json")
    model=load(d/"vegso/szoveg/model.json")["repeat"]
    new=refit(d,items,model)
    out.mkdir(exist_ok=True,parents=True)
    (out/"island-model.json").write_text(json.dumps(new))
    pdf=next(Path(items[0]["song"]).parent.parent.glob("H*.pdf"))
    book=pdf_index(pdf)[0]
    pauses=load(d/"Hideg-szunet-model.json")
    with TemporaryDirectory() as temp:
        variants={"Vedett":[], "Teljes":[]}
        for item in items[:3]+[items[11]]:
            path=Path(item["source"])
            analysis=_analysis(path,None,book,d/"atirat")
            mapping=analysis.pop("_alignment")
            rows=list(context(text_rows(acoustic_rows(path),analysis["transcript_words"],mapping,book),model))
            for r in rows:
                r["p"]=predict(new,r)
            spans=islands(frames(path))
            for key,files in variants.items():
                intervals=decide(rows,spans,.85)
                base=[tuple(c) for g in analysis["retake_groups"] for c in g["suggested_cut"]]
                cuts=merge_intervals(base+intervals)
                if key=="Vedett":
                    cuts=list(guard(cuts,analysis["transcript_words"],mapping))
                if len(mapping)/len(analysis["transcript_words"])>.87 and len(intervals)<.02*len(spans):
                    cuts=[]
                groups=[dict(id=f"speech{i}",suggested_cut=[[a,b]]) for i,(a,b) in enumerate(cuts)]
                data=add_pauses(dict(analysis,retake_groups=groups),pauses)
                dest=Path(temp)/(key+path.stem+".json")
                dest.write_text(json.dumps(data))
                files.append(dest)
            print(path.stem,flush=True)
        for key,files in variants.items():
            for folder,selection in [(out,files[:3]),(out/"Kontroll",files[3:])]:
                result=auto_cut(selection,folder/(key+".song"),manuscript=pdf)
                print(folder,key,result["warnings"],flush=True)

if __name__=="__main__":
    run(*map(Path,sys.argv[1:3]))
