"""Resumable offline jobs for the desktop client."""
from pathlib import Path
import hashlib,json,subprocess
from .audio_io import probe
from .asr import transcribe


def run_job(args):
    from .arrangement import auto_cut
    layout = getattr(args, "book_layout", False)
    support = args.out.parent / "Voicebook" if layout else args.out.parent
    sidecar = support / args.out.with_suffix(".edl.json").name
    if sidecar.exists() or args.out.exists() or args.out.with_suffix(".edl.json").exists():
        raise FileExistsError("Choose a new project name")
    root = args.out.with_suffix(".work")
    inputs = args.inputs
    if layout:
        from .book_layout import prepare_book, save_names
        root = support / root.name
        if any(args.out.parent.glob("*.song")) or any(args.out.parent.glob("*/*.song")):
            raise FileExistsError("This folder already contains a Studio One project")
        rows = prepare_book(args.out, inputs)
        save_names(args.out.parent, rows)
        inputs = [dest for _, dest in rows]
    root.mkdir(exist_ok=True,parents=True)
    paths=[]
    cache_map={}
    def report(line):
        temp=root/"progress.tmp"
        temp.write_text(line)
        temp.replace(root/"progress.txt")
    for number,src in enumerate(inputs,1):
        src=src.resolve(strict=True)
        stamp=[str(src),src.stat().st_size,src.stat().st_mtime_ns]
        key=hashlib.sha256(json.dumps(stamp).encode()).hexdigest()[:16]
        prefix=f"{number}/{len(args.inputs)} · {src.name}"
        report(prefix)
        if src.suffix.lower() not in (".wav",".aif",".aiff",".flac"):
            converted=root/(src.stem+"-"+key+".wav")
            if not converted.exists():
                tmp=converted.with_suffix(".part.wav")
                subprocess.run(["ffmpeg","-nostdin","-loglevel","error","-y","-i",str(src),
                                "-vn","-c:a","pcm_s24le",str(tmp)],check=True)
                tmp.replace(converted)
            src=converted
        paths.append(src)
        if args.book:
            cache=root/(key+".json")
            if not cache.exists():
                result=transcribe(src,segmented=True,progress=lambda f: report(f"{prefix} · Whisper {f:.0%}"))
                result.update(source=str(src),duration=probe(src).duration,stamp=stamp)
                temp=cache.with_suffix(".tmp")
                temp.write_text(json.dumps(result,ensure_ascii=False))
                temp.replace(cache)
            cache_map[src]=cache
    from .macro_page import export_macro_page
    export_macro_page(support)
    report("PDF alignment · cut selection · Studio One")
    chapters=[(int(i),float(t)) for i,t in (s.split(":") for s in args.chapter or [])]
    result=auto_cut(paths,args.out,chapters=chapters or None,pause_model=args.pause_model,
                    manuscript=args.book,cache=cache_map,sidecar=sidecar,
                    verify_pdf=True,progress=report)
    report(f"Studio One · {len(paths)} tracks · {sum(len(t['cuts']) for t in result['tracks'])} cuts")
    if layout:
        (root / "progress.txt").unlink(missing_ok=True)
        if not any(root.iterdir()):
            root.rmdir()
    return result
