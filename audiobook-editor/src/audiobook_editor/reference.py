"""Reference (book) text extraction from PDF/TXT. Used later for monotonic alignment."""

from __future__ import annotations

import re
from pathlib import Path

_HYPHEN_BREAK = re.compile(r"(\w)-\n(\w)")


def extract_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        import pymupdf

        with pymupdf.open(str(path)) as doc:
            pages = [page.get_text("text") for page in doc]
        text = "\n".join(pages)
    else:
        text = path.read_text(encoding="utf-8")
    # Join words hyphenated across line breaks ("szo-\nba" -> "szoba"). Real hyphenated
    # compounds that happen to break at their hyphen get merged too; acceptable for matching.
    text = _HYPHEN_BREAK.sub(r"\1\2", text)
    text = text.replace("­", "")
    return re.sub(r"\s+", " ", text).strip()
