"""Generate the local two-book pilot manifest and frozen-ASR excerpt analyses."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import soundfile as sf

from audiobook_editor.cli import main
from audiobook_editor.reporting import write_json

# Assign at recording level before looking at model outputs.
SOURCES = [
    ("H*", "I_01_tortenet", "train"),
    ("L*", "01_legyazorangyalom_40ig", "train"),
    ("H*", "I_02_eretnek", "train"),
    ("L*", "02_legyazorangyalom_40tol_70ig", "train"),
    ("H*", "I_03_kiralydrama", "validation"),
    ("L*", "03_legyazorangyalom_70tol_104ig", "validation"),
]


def prepare(root, output, cached_first, duration):
    output.mkdir(parents=True, exist_ok=True)
    entries = []
    for pattern, stem, split in SOURCES:
        (song,) = root.glob(pattern + "/*/" + pattern + ".song")
        source = (song.parent.parent / "RX" / (stem + ".wav")).resolve(strict=True)
        analysis = output / (stem + ".json")
        if stem == "I_01_tortenet" and cached_first:
            analysis = cached_first.resolve(strict=True)
        else:
            with source.open("rb") as f:
                checksum = hashlib.file_digest(f, "sha256").hexdigest()
            if analysis.exists():
                existing = json.loads(analysis.read_text())
                if existing.get("source_sha256") != checksum or existing.get(
                    "analyzed_seconds"
                ) != min(duration, sf.info(source).duration):
                    raise ValueError(
                        f"Incompatible cached excerpt: {analysis}. Choose a fresh output directory."
                    )
            else:
                with TemporaryDirectory(dir=output) as temp, sf.SoundFile(source) as raw:
                    excerpt = Path(temp) / "excerpt.wav"
                    sf.write(
                        excerpt,
                        raw.read(duration * raw.samplerate),
                        raw.samplerate,
                        subtype=raw.subtype,
                    )
                    result = Path(temp) / "analysis.json"
                    main(["analyze", str(excerpt), "--segmented", "--out", str(result)])
                    doc = json.loads(result.read_text())
                    doc.update(
                        source_audio=str(source),
                        source_sha256=checksum,
                        analyzed_seconds=doc["duration_seconds"],
                        duration_seconds=round(raw.frames / raw.samplerate, 3),
                    )
                    write_json(doc, result)
                    result.replace(analysis)
        entries.append(
            {
                "source": str(source),
                "song": str(song),
                "split": split,
                "analysis": str(analysis.resolve()),
            }
        )
    write_json(entries, output / "manifest.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--notion", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--cached-first", type=Path)
    parser.add_argument("--seconds", type=int, default=240)
    args = parser.parse_args()
    if args.seconds <= 0:
        parser.error("--seconds must be positive")
    os.environ["HF_HUB_OFFLINE"] = "1"
    prepare(args.notion, args.out, args.cached_first, args.seconds)
