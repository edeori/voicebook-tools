"""Small local progress file that is readable without a running development server."""
from pathlib import Path
from datetime import datetime
import html,sys,time
from audiobook_editor.benchmark import read


def update(groups,out):
    records=read(groups/"dataset.json")["recordings"]
    total=sum(r["seconds"] for r in records)
    done=0
    ready=0
    for row in records:
        name=row["id"]
        folder=out/"logits"/name
        done+=min(row["seconds"],14*sum(p.stem.isdigit() for p in folder.glob("*.npy")))
        ready+=int((out/"features"/(name+".npz")).is_file())
    finished=(out/"Riport.md").exists()
    phase="Hangfeldolgozás és szövegillesztés"
    if (out/"model").exists():
        phase="A vágáshatárok tanítása és kontrollmérés"
    if (out/"scores.json").exists():
        phase="Studio One-projektek és ellenőrzés"
    if finished:
        phase="Elkészült a riport"
    for name in ("stream","align","train"):
        path=out/(name+".log")
        if path.exists() and "Traceback (most recent call last)" in path.read_text(errors="replace") and not finished:
            phase="Ellenőrizendő hiba a "+name+".log fájlban"
    text=f"""<!doctype html><html lang="hu"><meta charset="utf-8"><meta http-equiv="refresh" content="30">
<title>Hangoskönyvvágó – tanítás</title>
<style>body{{font:18px system-ui;background:#102131;color:white;margin:8%}}progress{{width:100%;height:26px;accent-color:#54cabc}}</style>
<h1>Hangoskönyvvágó</h1><h2>{html.escape(phase)}</h2>
<progress max="{total}" value="{done}"></progress>
<p>A hangfeldolgozás {done/total:.1%}-a kész. {done/3600:.2f} / {total/3600:.2f} óra.</p>
<p>Elkészült szóillesztések: {ready} / {len(records)} felvétel.</p>
<p>Utolsó frissítés: {datetime.now():%Y-%m-%d %H:%M:%S}</p>"""
    if finished:
        text+='<a style="color:white" href="Riport.md">Riport megnyitása</a>'
    path=out/"Allapot.html"
    path.with_suffix(".tmp").write_text(text+"</html>")
    path.with_suffix(".tmp").replace(path)
    return finished or "hiba" in phase


if __name__=="__main__":
    while not update(*map(Path,sys.argv[1:])):
        time.sleep(30)
