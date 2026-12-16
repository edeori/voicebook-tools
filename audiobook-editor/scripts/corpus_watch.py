"""Monitor a local training run and restart interrupted workers from file checkpoints."""
import argparse
import subprocess
import sys
import time
from pathlib import Path
from session_pauses import save


def watch(root,pids):
    jobs=[("asr","asr-ready.json",[]),("train","vegso/szoveg/meres.json",[]),
          ("evaluate","vegso/szoveg/RIPORT.md",["--watch"])]
    attempts=[0]*len(jobs)
    children={}
    while True:
        if not (root/"manifest.json").is_file():
            time.sleep(60)
            continue
        if all((root/marker).exists() for _,marker,_ in jobs):
            save(root/"KESZ.json",{"report":"vegso/szoveg/RIPORT.md","model":"vegso/szoveg/model.json"})
            return
        for n,(name,marker,args) in enumerate(jobs):
            if (root/marker).exists():continue
            script=f"scripts/corpus_{name}.py"
            if n in children and children[n].poll() is None:continue
            cmd=subprocess.run(["ps","-p",str(pids[n]),"-o","command="],
                               capture_output=True,text=True,check=False).stdout
            if script in cmd and str(root) in cmd:continue
            if attempts[n]>=3:
                save(root/"HIBA.json",{"worker":name,"attempts":attempts[n]})
                return
            attempts[n]+=1
            with (root/f"{name}-retry.log").open("ab") as log:
                children[n]=subprocess.Popen([sys.executable,"-u",script,str(root),*args],stdout=log,stderr=log)
            pids[n]=children[n].pid
        save(root/"workers.json",dict(pids=pids,restarts=attempts))
        time.sleep(60)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("pids",type=int,nargs=3)
    args=parser.parse_args()
    watch(args.root,args.pids)
