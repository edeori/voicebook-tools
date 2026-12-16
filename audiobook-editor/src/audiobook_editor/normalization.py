"""Hungarian-aware text normalization for matching. Original forms are always kept elsewhere."""

from __future__ import annotations

import re
import unicodedata

# Accents are meaningful in Hungarian (kerek/kerék, sor/sör) so they are NOT stripped.
_PUNCT_RE = re.compile(r"[^\w\s-]", re.UNICODE)
_DASHES = str.maketrans({"–": "-", "—": "-", "‑": "-", "­": ""})
# Long vowels with wrong diacritics that occur in bad PDF exports / OCR.
_DIACRITIC_FIX = str.maketrans({"õ": "ő", "û": "ű", "Õ": "Ő", "Û": "Ű", "ô": "ő", "ũ": "ű"})


def normalize_token(token: str) -> str:
    t = unicodedata.normalize("NFC", token).translate(_DASHES).translate(_DIACRITIC_FIX)
    t = _PUNCT_RE.sub("", t).strip("-").lower()
    return t


def tokenize(text: str) -> list[str]:
    """Split into whitespace tokens and normalize; empty tokens are dropped."""
    out = []
    for raw in text.split():
        n = normalize_token(raw)
        if n:
            out.append(n)
    return out


def tokens_match(a: str, b: str, *, allow_partial: bool = False) -> bool:
    """Loose token equality.

    allow_partial: `a` may be a cut-off beginning of `b` ("fér" vs "férfit"),
    which is typical for the last word of an abandoned take.
    """
    if a == b:
        return True
    if allow_partial and len(a) >= 2 and b.startswith(a):
        return True
    # No edit-distance tolerance: in Hungarian one letter is usually a different suffix
    # ("férfi" vs "férfit"), i.e. a different word, not ASR jitter.
    return False


def ends_sentence(text: str) -> bool:
    """True for a completed sentence ('.', '!', '?'), False for a trailing-off '...'."""
    t = text.rstrip("\"'”»)")
    return t.endswith((".", "!", "?")) and not t.endswith(("...", "…"))


def trails_off(text: str) -> bool:
    return text.rstrip().endswith(("...", "…", "-", "–"))
