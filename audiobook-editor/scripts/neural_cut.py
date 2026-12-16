"""Experimental Studio One export from raw audio, PDF and cached corpus-format transcripts."""
import argparse,json
from pathlib import Path
from tempfile import TemporaryDirectory
import soundfile as sf
from audiobook_editor.neural import features,decode,protected_cuts
from audiobook_editor.manuscript import book_tokens
from audiobook_editor.reporting import build_analysis
from audiobook_editor.audio_io import probe
from audiobook_editor.arrangement import auto_cut


def main():
    import tensorflow as tf
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources",nargs="+",type=Path)
    for name in ["model-dir","book","transcript-dir","out"]:
        parser.add_argument("--"+name,required=True,type=Path)
    parser.add_argument("--v2-model",type=Path,help="Experimental calibrated second opinion on protected TCN proposals")
    parser.add_argument("--coverage-guard",action="store_true",help="Re-align the retained transcript and veto lost words")
    parser.add_argument("--pair-model",type=Path,help="Log take comparisons in EDL only")
    parser.add_argument("--group-model",type=Path,help="Log multi-take choices and boundary estimates for review only")
    parser.add_argument("--join-review",action="store_true",help="Review quiet PDF sentence joins and prefer final takes")
    parser.add_argument("--acoustic-timing",action="store_true",help="Refine Whisper intervals for join review only")
    parser.add_argument("--forced-model",type=Path,help="Local Hungarian CTC model for review only")
    parser.add_argument("--ctc-cache",type=Path,help="Full recording CTC features for the retrained edge model")
    parser.add_argument("--trial-analysis",type=Path,help="Save per-source trial decisions for protected assembly")
    args=parser.parse_args()
    if args.trial_analysis:
        if not (args.coverage_guard and args.group_model and args.forced_model):
            parser.error("Trial assembly requires coverage, group and forced models")
        args.trial_analysis.mkdir(parents=True,exist_ok=True)
    if args.forced_model:
        if not args.group_model:
            parser.error("--forced-model requires --group-model")
        from audiobook_editor.forced_alignment import HungarianCTC,ForcedReview
        forced=HungarianCTC(args.forced_model)
        args.join_review=args.acoustic_timing=True
    if args.acoustic_timing:
        if not args.join_review:
            parser.error("--acoustic-timing requires --join-review")
        from audiobook_editor.word_timing import AcousticReview
    if args.join_review:
        if not args.group_model:
            parser.error("--join-review requires --group-model")
        from audiobook_editor.join_review import Manuscript,JoinReview
        manuscript=Manuscript(args.book)
    if args.group_model:
        from audiobook_editor.take_groups import GroupReviewer
        group_model=GroupReviewer(args.group_model)
    if args.pair_model:
        from audiobook_editor.take_pairs import review
        pair_model=tf.keras.models.load_model(args.pair_model/"pairs.keras",compile=False)
        pair_threshold=json.loads((args.pair_model/"params.json").read_text())["threshold"]
    network=tf.keras.models.load_model(args.model_dir/"editor.keras",compile=False)
    params=json.loads((args.model_dir/"decode.json").read_text())
    challenger=None
    if args.v2_model:
        from audiobook_editor.benchmark import EditingModel, digest
        from audiobook_editor.take_plan import consensus
        if not params.get("protect") or params.get("mode","strict")!="strict":
            parser.error("--v2-model requires the strict TCN")
        challenger=EditingModel(args.v2_model)
    book=book_tokens(args.book)
    with TemporaryDirectory() as tmp:
        files=[]
        for idx,source in enumerate(args.sources):
            source=source.resolve(strict=True)
            tr=json.loads((args.transcript_dir/(source.stem+".json")).read_text())
            info=probe(source)
            if not Path(tr["source"]).samefile(source) or abs(tr["duration"]-info.duration)>.01:
                raise ValueError(f"Transcript mismatch for {source}")
            x=features(source,tr["words"],book)
            if x[0,23]<.45:
                raise ValueError(f"Insufficient PDF match for {source}")
            prob=tf.sigmoid(network(x[None],training=False))[0].numpy()
            with sf.SoundFile(source) as audio:
                cuts=decode(audio,prob,params["threshold"],params["floor"])
            doc=build_analysis(source,info,tr,[])
            doc["coverage_guard"]=args.coverage_guard
            if params.get('protect'):
                cuts,retained=protected_cuts(cuts,x,prob,params.get("mode","strict"))
                if challenger:
                    chosen,retained=consensus(tr["words"],book,cuts,retained,
                                             challenger.predict(x,source),x[:,7]>0,challenger.threshold)
                    cuts=sorted(cuts+[(r["start"],r["end"]) for r in chosen])
                    doc["decision_log"]=dict(selected=chosen,review=retained,
                        model=args.v2_model.name,threshold=challenger.threshold,
                        tcn_sha256=digest(args.model_dir/"editor.keras"),
                        calibration_sha256=digest(args.v2_model/"calibration.json"))
                print(source.name, len(retained), 'uncertain proposals retained')
            if args.pair_model:
                doc.setdefault("decision_log",{})["pair_review"]=dict(
                    threshold=pair_threshold,action="review_only",suggested_index_base=0,
                    pairs=review(tr["words"],x,pair_model,pair_threshold))
            if args.group_model:
                with sf.SoundFile(source) as audio:
                    if args.acoustic_timing:
                        joins=AcousticReview(tr["words"],manuscript,audio)
                        if args.forced_model:
                            joins=ForcedReview(joins,forced)
                        doc.setdefault("decision_log",{})["timing_review"]=joins.changes
                    else:
                        joins=JoinReview(tr["words"],manuscript) if args.join_review else None
                    ctc=None
                    if group_model.params.get("ctc_schema"):
                        from audiobook_editor.ctc_features import load_features
                        if not args.ctc_cache:
                            parser.error("The retrained model requires --ctc-cache")
                        ctc=load_features(args.ctc_cache/(source.stem+".npz"),source,
                            args.transcript_dir/(source.stem+".json"),args.book,len(x))
                    reviewed=group_model.review(tr["words"],x,joins=joins,audio=audio,ctc=ctc)
                doc.setdefault("decision_log",{})["group_review"]=dict(
                    action="review_only",index_base=0,groups=reviewed)
            if args.trial_analysis:
                from audiobook_editor.hybrid_plan import trial_plan
                log=doc["decision_log"]["group_review"]
                log["baseline"]=cuts
                cuts,log["proposed"]=trial_plan(cuts,reviewed,info.duration)
                log["action"]="protected_trial"
            doc["retake_groups"]=[dict(id=f"tf{i}",suggested_cut=[[a,b]]) for i,(a,b) in enumerate(cuts)]
            if args.trial_analysis:
                dest=args.trial_analysis/(source.stem+".json")
                with dest.open("x") as stream:
                    json.dump(doc,stream,ensure_ascii=False)
            file=Path(tmp)/f"{idx}.json"
            file.write_text(json.dumps(doc))
            files.append(file)
        result=auto_cut(files,args.out,manuscript=args.book)
        print(args.out,result["warnings"])


if __name__=="__main__":
    main()
