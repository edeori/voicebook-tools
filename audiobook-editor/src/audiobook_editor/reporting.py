"""JSON + standalone HTML review report. Read-only: links to the source audio, never alters it."""

from __future__ import annotations

import html
import json
import os
from pathlib import Path
from urllib.parse import quote

from .models import RetakeGroup, Word


def build_analysis(source: Path, info, transcript: dict, groups: list[RetakeGroup]) -> dict:
    return {
        "source_audio": str(source),
        "sample_rate": info.sample_rate,
        "channels": info.channels,
        "duration_seconds": round(info.duration, 3),
        "asr": {k: transcript[k] for k in ("model", "language", "audio_seconds", "asr_seconds", "rtf") if k in transcript},
        "summary": {
            "groups": len(groups),
            "suggested": sum(g.status.value == "SUGGESTED" for g in groups),
            "review_required": sum(g.status.value == "REVIEW_REQUIRED" for g in groups),
            "suggested_cut_seconds": round(sum(e - s for g in groups for s, e in g.suggested_cut), 2),
        },
        "retake_groups": [g.to_dict() for g in groups],
        "transcript_words": transcript["words"],
        "note": "Phase A: proposals only. No audio was modified. Scores are heuristic, not calibrated.",
    }


def _ts(sec: float) -> str:
    m, s = divmod(sec, 60)
    h, m = divmod(int(m), 60)
    return f"{h}:{m:02d}:{s:06.3f}"


def write_html(analysis: dict, out_path: Path) -> None:
    words = [Word.from_dict(w) for w in analysis["transcript_words"]]
    audio_rel = quote(os.path.relpath(analysis["source_audio"], out_path.parent))
    rows = []
    for g in analysis["retake_groups"]:
        first, last = g["takes"][0], g["takes"][-1]
        ctx_a = max(0, first["word_start"] - 6)
        ctx_b = min(len(words), last["word_end"] + 4)
        cut_s, cut_e = g["suggested_cut"][0]
        spans = []
        for k in range(ctx_a, ctx_b):
            w = words[k]
            cls = "cut" if cut_s <= w.start < cut_e else ("keep" if last["word_start"] <= k < last["word_end"] else "")
            spans.append(f'<span class="{cls}">{html.escape(w.text)}</span>')
        reasons = "".join(f"<li>{html.escape(r)}</li>" for r in g["reasons"])
        rows.append(
            f"""<tr class="{g['status']}">
<td><b>{g['id']}</b><br>{g['kind']}<br><span class="badge">{g['status']}</span><br>score {g['score']}</td>
<td><button onclick="play({max(0, cut_s - 2):.3f},{last['end'] + 1:.3f})">▶ {_ts(cut_s)}</button><br>
<small>cut {cut_e - cut_s:.2f}s</small><br>
<label><input type="checkbox" class="approval" value="{html.escape(g['id'], quote=True)}"> Vágás elfogadása</label></td>
<td class="text">{' '.join(spans)}<ul>{reasons}</ul></td></tr>"""
        )
    s = analysis["summary"]
    asr = analysis.get("asr", {})
    page = f"""<!doctype html><html lang="hu"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Retake review</title>
<style>
:root{{--bg:#fff;--fg:#1d1d1f;--mut:#6e6e73;--line:#e5e5ea;--cut:#ffd6d6;--keep:#d7f5dd;--rev:#fff4d6}}
@media (prefers-color-scheme:dark){{:root{{--bg:#1c1c1e;--fg:#f2f2f7;--mut:#a1a1a6;--line:#38383a;--cut:#5c2b2b;--keep:#24452d;--rev:#4a3f1f}}}}
body{{font:14px/1.5 -apple-system,system-ui,sans-serif;background:var(--bg);color:var(--fg);margin:0;padding:16px}}
table{{border-collapse:collapse;width:100%}} td{{border-top:1px solid var(--line);padding:10px 8px;vertical-align:top}}
.cut{{background:var(--cut);text-decoration:line-through}} .keep{{background:var(--keep)}}
tr.REVIEW_REQUIRED td:first-child{{background:var(--rev)}} .badge{{font-size:11px;color:var(--mut)}}
ul{{margin:6px 0 0;padding-left:18px;color:var(--mut);font-size:12px}} audio{{width:100%;position:sticky;top:0}}
.text{{max-width:900px}} button{{font:inherit;cursor:pointer}}
</style></head><body>
<h1>Retake review</h1>
<p>{html.escape(analysis['source_audio'])} · {_ts(analysis['duration_seconds'])} · ASR {html.escape(str(asr.get('model','')))} (RTF {asr.get('rtf')})<br>
{s['groups']} groups · {s['suggested']} suggested · {s['review_required']} review required · {s['suggested_cut_seconds']}s proposed cuts<br>
<small>Phase A: proposals only, no audio was modified. Red = proposed cut, green = kept take.</small></p>
<p><label>Jóváhagyott vágások az export parancshoz <input id="flags" readonly size="48" placeholder="Nincs kiválasztott vágás"></label></p>
<audio id="a" controls preload="metadata" src="{html.escape(audio_rel)}"></audio>
<table>{''.join(rows)}</table>
<script>
function updateSelection(){{
  const ids = Array.from(document.querySelectorAll('.approval:checked'), box => box.value);
  document.getElementById('flags').value = ids.length ? '--approve ' + ids.join(' ') : '';
}}
document.addEventListener('change', updateSelection);
window.addEventListener('pageshow', updateSelection);
let stopAt=null;const a=document.getElementById('a');
function play(s,e){{a.currentTime=s;stopAt=e;a.play();}}
a.addEventListener('timeupdate',()=>{{if(stopAt!==null&&a.currentTime>=stopAt){{a.pause();stopAt=null;}}}});
</script></body></html>"""
    out_path.write_text(page, encoding="utf-8")


def write_json(obj: dict, out_path: Path) -> None:
    out_path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
