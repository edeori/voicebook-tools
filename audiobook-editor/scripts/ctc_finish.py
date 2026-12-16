"""Run training and held-out exports in separate processes to bound memory."""
import subprocess,sys
from pathlib import Path
from join_trial import run
from ctc_report import report


def finish(root,groups,baseline,fusion,out):
    subprocess.run([sys.executable,Path(__file__).with_name("train_ctc_edges.py"),root,groups,out],check=True)
    run(root,out,fusion,out/"projektek",forced=baseline/"hu-ctc",ctc=out/"features")
    report(groups,baseline,out)
    print("Kész",out/"Riport.md",flush=True)


if __name__=="__main__":
    finish(*map(Path,sys.argv[1:]))
