import json
import sys
from pathlib import Path

from session_pauses import save

from audiobook_editor.acoustic import acoustic_rows, label_rows

if __name__ == "__main__":
    root = Path(sys.argv[1])
    out = root / "akusztika"
    out.mkdir(exist_ok=True)
    for i in json.loads((root / "manifest.json").read_text()):
        p = Path(i["source"])
        dest = out / (p.stem + ".json")
        if dest.exists():
            continue
        checks = json.loads(Path(i["labels"]).read_text())["checks"]
        rows = label_rows(acoustic_rows(p), checks, str(p))
        save(dest, rows)
        print(p.name, len(rows), len({r["decision"] for r in rows if r["target"]}), flush=True)
