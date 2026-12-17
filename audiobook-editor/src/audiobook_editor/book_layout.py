"""Non-destructive Studio One media and book layout for desktop exports."""
import csv
import filecmp
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unicodedata
from urllib.parse import unquote

from .export import _publish

DIRECT = {".wav", ".aif", ".aiff", ".flac"}


def media_name(source, index):
    # Decode only the stem. Encoded slashes must never become path components.
    decoded = unquote(source.stem)
    decoded = re.sub(r"(?<=[a-záéíóöőúüű])(?=[A-ZÁÉÍÓÖŐÚÜŰ])", "_", decoded)
    folded = unicodedata.normalize("NFKD", decoded.casefold())
    stem = re.sub("[^a-z0-9]+", "_", folded.encode("ascii", "ignore").decode()).strip("_")
    match = re.fullmatch(r"(\d+)(?:_(.*))?", stem)
    if match:
        stem = match[1].zfill(2) + ("_" + match[2] if match[2] else "")
    else:
        stem = f"{index:02d}_{stem or 'audio'}"
    ext = source.suffix.lower()
    return stem[:200] + (ext if ext in DIRECT else ".wav")


def prepare_book(output, inputs):
    project = output.parent
    if project.name != output.stem or output.suffix != ".song":
        raise ValueError("Expected Book/Title/Title.song")
    (project / "Voicebook").mkdir(parents=True, exist_ok=True)
    names = set()
    rows = []
    for index, src in enumerate(inputs):
        source = src.resolve(strict=True)
        if not source.is_file():
            raise ValueError(f"Expected an audio file: {source}")
        name = media_name(source, index)
        if name == source.name and name not in names:
            dest = source
        else:
            dest = _media(source, project / "Media", name, names)
        names.add(dest.name)
        rows.append((source, dest))
    return rows


def _media(source, folder, name, used):
    folder.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=folder) as temp:
        candidate = source
        if source.suffix.lower() not in DIRECT:
            candidate = Path(temp) / name
            subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(source),
                            "-vn", "-c:a", "pcm_s24le", str(candidate)], check=True)
        dest = folder / name
        number = 1
        while dest.name in used or dest.exists() or dest.is_symlink():
            if (dest.name not in used and not dest.is_symlink() and dest.is_file()
                    and filecmp.cmp(candidate, dest, shallow=False)):
                return dest
            number += 1
            dest = folder / f"{Path(name).stem}_{number:02d}{Path(name).suffix}"
        if candidate == source:
            candidate = Path(temp) / name
            shutil.copyfile(source, candidate)
        _publish(candidate, dest)
        return dest


def save_names(project, rows):
    support = project / "Voicebook"
    with TemporaryDirectory(dir=support) as temp:
        staged = Path(temp) / "Fajlnevek.csv"
        with staged.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream, delimiter=";")
            writer.writerow(["Eredeti fájl", "Studio One forrás"])
            writer.writerows(rows)
        dest = support / staged.name
        number = 1
        while dest.exists():
            if dest.is_file() and filecmp.cmp(staged, dest, shallow=False):
                return
            number += 1
            dest = support / f"Fajlnevek-{number:02d}.csv"
        _publish(staged, dest)


def decision_file(song):
    """Locate a desktop EDL or a legacy standalone EDL."""
    legacy = song.with_suffix(".edl.json")
    grouped = song.parent / "Voicebook" / legacy.name
    return grouped if grouped.is_file() else legacy
