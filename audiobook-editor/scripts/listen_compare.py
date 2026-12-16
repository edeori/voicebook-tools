"""Generate offline A/B links for the source, rendered mix and PDF discrepancies."""

from pathlib import Path
import html
import json
import os
from urllib.parse import quote


def page(folder, target):
    load = lambda f: json.loads(f.read_text())
    timeline = load(folder / "idozes.json")
    source = load(folder / "raw/source.json")["path"]
    gaps = load(target / "ellenorzendo.json")["gaps"]
    chapters = timeline["chapters"]
    paths = [source] + [c["mix"] for c in chapters]
    urls = [quote(os.path.relpath(f, target)) for f in paths]

    def button(idx, t, length, title):
        return f'<button onclick="play({idx},{max(0, t):.4f},{length:.3f})">{title}</button>'

    def mix(t):
        idx = max(i for i, c in enumerate(chapters) if c["start"] <= t)
        return button(idx + 1, t - chapters[idx]["start"] - 2, 6, "Kézi mix")

    rows = []
    for gap in sorted(gaps, key=lambda g: not g["noise_check"]):
        a, b = gap["start"], gap["end"]
        prev = max(
            (r for r in timeline["events"] if r["file"] == source and r["offset"] < a),
            key=lambda r: r["offset"],
        )
        t = prev["start"] + prev["length"]
        label = "Hang átirat nélkül" if gap["noise_check"] else f"{gap['asr_words']} szó"
        rows.append(
            f"<tr><td>{int(a // 60)}:{a % 60:05.2f}</td><td>{b - a:.2f} s</td><td>{label}</td><td>{gap['covered']:.0%}</td><td>{button(0, a - 2, b - a + 4, 'Eredeti')} {mix(t)}</td></tr>"
        )
    diffs = []
    for r in load(target / "mix-pdf.json")["check"]:
        diffs.append(
            f"<tr><td>{mix(r['start'])}</td><td>{html.escape(r['expected'])}</td><td>{html.escape(r['heard'])}</td></tr>"
        )
    (
        target / "Osszevetes.html"
    ).write_text(f"""<!doctype html><html lang="hu"><meta charset="utf-8"><title>Vágások ellenőrzése</title>
    <style>body{{font:16px system-ui;max-width:1100px;margin:2em auto;color:#213234}}audio{{position:sticky;top:0;width:100%}}table{{width:100%;border-collapse:collapse}}td,th{{border-bottom:1px solid #ccd5d5;text-align:left;padding:.6em}}button{{padding:.5em;cursor:pointer}}</style>
    <h1>Vágások ellenőrzése</h1><audio id="audio" controls></audio><p>A nyers felvétel ideje mellett a kézzel kivágott rész hossza és az automata átfedése látható. A két gomb ugyanazt a helyet játssza le a nyers hangon és a fejezet kész mixében.</p>
    <details><summary>PDF és kész mix – legalább négy szónyi eltérés ({len(diffs)})</summary><table><tr><th>Lejátszás</th><th>Könyv</th><th>Whisper</th></tr>{"".join(diffs)}</table></details>
    <table><tr><th>Nyers idő</th><th>Hossz</th><th>Átirat</th><th>Átfedés</th><th>Lejátszás</th></tr>{"".join(rows)}</table>
    <script>const urls={json.dumps(urls)}, player=document.querySelector('audio');let stop;
    function play(i,t,len){{player.src=urls[i];player.currentTime=t;stop=t+len;player.play()}}
    player.ontimeupdate=()=>{{if(player.currentTime>=stop)player.pause()}}</script></html>""")


if __name__ == "__main__":
    import sys

    for folder in Path(sys.argv[1]).glob("*/idozes.json"):
        page(folder.parent, folder.parent)
        second = folder.parent / "masodik-meres"
        if (second / "ellenorzendo.json").exists():
            page(folder.parent, second)
