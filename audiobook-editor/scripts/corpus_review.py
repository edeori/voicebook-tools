"""Non-destructive Studio One QC markers on the full-length source."""

from pathlib import Path
import argparse
import json
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED
from xml.etree import ElementTree as ET

import soundfile as sf

from audiobook_editor.corpus_model import checks_for_review, sentence_audit
from audiobook_editor.manuscript import alignment, book_tokens
from audiobook_editor.studio_one import beats, write_song, node
from audiobook_editor.export import _publish
from audiobook_editor.song_reference import xml


def marker_song(path, source, checks):
    with TemporaryDirectory(dir=path.parent) as tmp, sf.SoundFile(source) as raw:
        skeleton = Path(tmp) / "source.song"
        write_song(
            skeleton,
            path.stem,
            source,
            raw,
            [dict(start_sample=0, end_sample=len(raw), crossfade_samples=0)],
            [],
        )
        draft = Path(tmp) / "review.song"
        with ZipFile(skeleton) as archive, ZipFile(draft, "x", ZIP_DEFLATED) as out:
            for name in archive.namelist():
                if name not in ("Song/song.xml", "Devices/audiomixer.xml"):
                    out.writestr(name, archive.read(name))
                    continue
                doc = xml(archive, name)
                if name == "Song/song.xml":
                    next(doc.iter("MediaTrack")).set("name", "Meghallgatás")
                    markers = next(doc.iter("MarkerTrack"))
                    for idx, row in enumerate(checks["review"], 1):
                        title = "Hanghiba?" if row["kind"] == "isolated" else "Újramondás?"
                        node(
                            markers,
                            "MarkerEvent",
                            markerType=0,
                            timeFormat=2,
                            start=beats(row["start"]),
                            name=f"{idx}. {title}",
                        )
                    for row in checks["pdf_checks"]:
                        node(
                            markers,
                            "MarkerEvent",
                            markerType=0,
                            timeFormat=2,
                            start=beats(row["start"]),
                            name="PDF eltérés",
                        )
                else:
                    next(doc.iter("AudioTrackChannel")).set("label", "Meghallgatás")
                out.writestr(
                    name,
                    ET.tostring(doc, encoding="utf-8", xml_declaration=True).replace(
                        b"x_id=", b"x:id="
                    ),
                )
        _publish(draft, path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcript", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("book", type=Path)
    parser.add_argument("song", type=Path)
    args = parser.parse_args()
    doc = json.loads(args.transcript.read_text())
    source = Path(doc["source"])
    words = doc["words"]
    book = book_tokens(args.book)
    models = json.loads(args.model.read_text())
    checks = checks_for_review(source, words, book, models)
    checks["sentences"] = sentence_audit(
        words, book, alignment(words, book), [(r["start"], r["end"]) for r in checks["review"]]
    )
    args.song.parent.mkdir(parents=True, exist_ok=True)
    marker_song(args.song, source, checks)
    with args.song.with_suffix(".json").open("x") as f:
        json.dump(checks, f, ensure_ascii=False, indent=2)
