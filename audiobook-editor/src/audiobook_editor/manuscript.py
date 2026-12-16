"""Align narration to a manuscript with unique phrase anchors and bounded local edits."""

import itertools
import re
import unicodedata
from bisect import bisect_left
from collections import Counter

from rapidfuzz.distance import Levenshtein

from .normalization import normalize_token
from .reference import extract_text


def book_tokens(path):
    text = unicodedata.normalize("NFKC", extract_text(path))
    # The print PDF uses exclamation marks for some nonbreaking spaces.
    return [normalize_token(t) for t in re.findall(r"[^\W_]+", text)]


def alignment(words, book):
    """Return exact word correspondences, preserving the order of both sequences."""
    speech = [w["norm"] for w in words]

    def grams(seq):
        return list(zip(seq, seq[1:], seq[2:]))

    phrases = grams(book)
    counts = Counter(phrases)
    where = {g: i for i, g in enumerate(phrases) if counts[g] == 1}
    chain = []
    tails = []
    links = []
    for i, phrase in enumerate(grams(speech)):
        if phrase not in where:
            continue
        pos = where[phrase]
        k = bisect_left(tails, pos)
        links.append((i, pos, chain[k - 1] if k else None))
        if k == len(tails):
            tails.append(pos)
            chain.append(len(links) - 1)
        else:
            tails[k] = pos
            chain[k] = len(links) - 1
    if not chain:
        return {}
    index = chain[-1]
    anchors = []
    while index is not None:
        i, j, index = links[index]
        anchors.append((i, j))
    anchors.reverse()
    matched = dict(anchors)
    bounds = [
        (-1, max(-1, anchors[0][1] - anchors[0][0] - 10)),
        *anchors,
        (len(speech), min(len(book), anchors[-1][1] + len(speech) - anchors[-1][0] + 10)),
    ]
    for (a, b), (c, d) in itertools.pairwise(bounds):
        if c <= a + 1 or d <= b + 1 or max(c - a, d - b) > 350:
            continue
        for tag, i, j, k, _ in Levenshtein.opcodes(speech[a + 1 : c], book[b + 1 : d]):
            if tag == "equal":
                for n in range(j - i):
                    matched[a + 1 + i + n] = b + 1 + k + n
    return dict(sorted(matched.items()))


def discrepancies(words, book, mapping):
    pairs = list(mapping.items())
    return [
        {
            "start": words[i]["end"],
            "end": words[k]["start"],
            "pdf_position": j + 1,
            "expected": " ".join(book[j + 1 : l]),
            "heard": " ".join(w["text"] for w in words[i + 1 : k]),
        }
        for (i, j), (k, l) in itertools.pairwise(pairs)
        if max(k - i, l - j) >= 5
    ]


def supported_restarts(words, book, mapping):
    """Delete only the extra copy of a phrase between two adjacent manuscript anchors."""
    from rapidfuzz.fuzz import ratio

    output = []
    pairs = list(mapping.items())
    for (i, left), (j, right) in itertools.pairwise(pairs):
        size = j - i - 1
        if not 3 <= size <= 90 or right != left + 1:
            continue
        if j + size > len(words):
            continue
        if words[j]["start"] - words[j - 1]["end"] < 0.25:
            continue
        if words[i + 1]["start"] - words[i]["end"] < 0.1:
            continue
        if any(mapping.get(j + n) != right + n for n in range(3)):
            continue
        first = [w["norm"] for w in words[i + 1 : j]]
        again = [w["norm"] for w in words[j : j + size]]
        similarity = ratio(" ".join(first), " ".join(again)) / 100
        if similarity < 0.78 or first[:2] != again[:2]:
            continue
        # Both endpoints lie in the gap between words; leave the last attack intact.
        a = (words[i]["end"] + words[i + 1]["start"]) / 2
        b = words[j]["start"] - 0.12
        if b > a + 0.1:
            output.append(
                {"word_start": i + 1, "restart": j, "start": a, "end": b, "score": similarity}
            )
    return output


def aligned_restarts(words, book, mapping, source):
    """Compare competing takes against the same book span, then snap only to quiet gaps."""
    from rapidfuzz.fuzz import ratio
    from .pause_training import pause_candidates
    from .training import candidates

    pauses = pause_candidates(source)
    ends = [p["end"] for p in pauses]

    def edge(t):
        k = bisect_left(ends, t - 0.28)
        nearby = [p for p in pauses[k : k + 3] if p["start"] < t + 0.08 and p["end"] <= t + 0.35]
        if not nearby:
            return None
        best = min(nearby, key=lambda p: abs(p["end"] - t))
        return max(best["start"] + 0.06, best["end"] - 0.16)

    proposed = []
    for r in candidates(words, extended=True):
        i, j = r["word_start"], r["restart"]
        n = j - i
        if n < 3 or j + 3 > len(words):
            continue
        first = [w["norm"] for w in words[i:j]]
        second = [w["norm"] for w in words[j : j + n]]
        similarity = ratio(" ".join(first), " ".join(second))
        if similarity < 75 or first[:2] != second[:2]:
            continue
        prior = next((k for k in range(i - 1, max(-1, i - 6), -1) if k in mapping), None)
        after = next((k for k in range(j, min(len(words), j + 4)) if k in mapping), None)
        if prior is None or after is None:
            continue
        pos = mapping[after] - (after - j)
        if pos < 0 or abs(pos - (mapping[prior] + i - prior)) > 1:
            continue
        if any(mapping[k] < pos or mapping[k] >= pos + n for k in range(i, j) if k in mapping):
            continue
        text = " ".join(book[pos : pos + n])
        quality = ratio(" ".join(second), text)
        if quality < 80 or quality + 3 < ratio(" ".join(first), text):
            continue
        if ratio(text, " ".join(book[pos + n : pos + 2 * n])) >= 75:
            continue
        a, b = edge(words[i]["start"]), edge(words[j]["start"])
        if a is None or b is None or b - a < 0.3:
            continue
        if a < words[i - 1]["end"] - 0.12 or b < words[j - 1]["end"] - 0.12:
            continue
        proposed.append(
            dict(word_start=i, restart=j, start=a, end=b, score=min(quality, similarity) / 100)
        )
    chosen = []
    for row in sorted(proposed, key=lambda r: -r["score"]):
        if not any(row["start"] < s["end"] and s["start"] < row["end"] for s in chosen):
            chosen.append(row)
    return sorted(chosen, key=lambda r: r["start"])
