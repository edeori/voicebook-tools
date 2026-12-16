"""Re-run the guarded export from source, then audit final-take and join decisions."""
import sys,json,subprocess
from pathlib import Path
from audiobook_editor.benchmark import read


def run(root,groups,fusion,out,*,acoustic=False,forced=None,ctc=None):
    for item in read(root/"manifest.json"):
        if item["split"]!="test":
            continue
        src=Path(item["source"])
        if ctc and (out/(item["book"]+"-kontroll.song")).exists() and (out/(item["book"]+"-kontroll.edl.json")).exists():
            continue
        pdf,=[f for f in src.parent.parent.glob("*.pdf") if not f.name.startswith(".")]
        subprocess.run([sys.executable,Path(__file__).with_name("neural_cut.py"),src,"--book",pdf,
            "--model-dir",root.parent/"TensorFlow-vedelem-2026-12-14","--v2-model",fusion,
            "--coverage-guard","--group-model",groups/"model","--join-review",*(["--acoustic-timing"] if acoustic else []),
            *(["--ctc-cache",ctc] if ctc else []),
            *(["--forced-model",forced] if forced else []),"--transcript-dir",root/"atirat","--out",out/(item["book"]+"-kontroll.song")],check=True)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
