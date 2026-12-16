"""Small local progress page for the blind book export."""
import sys,time
from pathlib import Path
from datetime import datetime
from audiobook_editor.benchmark import read


def show(root):
    items=read(root/"manifest.json")
    total=sum(i["seconds"] for i in items)
    asr=ctc=done=0
    for i in items:
        name=Path(i["source"]).stem
        asr+=max(sum(min(300,max(0,i["seconds"]-int(p.stem))) for p in (root/folder/name).glob("[0-9]*.json") if p.stem.isdigit()) for folder in ("blokkok","hosszu"))
        ctc+=min(i["seconds"],sum(14 for p in (root/"logits"/name).glob("[0-9]*.npy") if p.stem.isdigit()))
        done+=int((root/"analysis"/(name+".json")).exists())
    text="""<!doctype html><html lang="hu"><meta charset="UTF-8"><meta http-equiv="refresh" content="30">
<title>Hőség – próbavágás</title><style>body{background:#122443;color:white;font:18px system-ui;margin:9%}progress{width:100%;height:28px;accent-color:#74dcd2}a{color:#74dcd2}</style><h1>Hőség – próbavágás</h1>"""
    for name,value in [("Whisper-átirat",asr/total),("Betűszintű hangfelismerés",ctc/total),("Vágási terv",done/len(items))]:
        text+=f'<p>{name} · {value:.1%}</p><progress value="{value}" max="1"></progress>'
    for p in ["Hoseg-1.song","Hoseg-pilot.song","Hoseg-proba.song","Hoseg.song","Riport.md"]:
        if (root/p).exists():
            text+=f'<p><a href="{p}">{p}</a></p>'
    text+=f'<p>Frissítve {datetime.now():%Y-%m-%d %H:%M:%S}</p></html>'
    tmp=root/"Allapot.tmp"
    tmp.write_text(text)
    tmp.replace(root/"Allapot.html")


if __name__=="__main__":
    root=Path(sys.argv[1])
    while True:
        show(root)
        if (root/"Riport.md").exists():
            break
        time.sleep(30)
