"""Deterministic retake detection on a word-level transcript (no reference text needed).

Pattern searched: the narrator reads words[i:j], stops (or makes a mistake), and restarts
at j re-reading from words[i]. The abandoned take words[i:j] is the cut candidate.

  restart     words[i:j] is (almost) a prefix of the new take   "meglátta a fér | meglátta a férfit"
  correction  shares a prefix, then diverges                    "meglátta a nőt | meglátta a férfit"
  stutter     single repeated word                              "a | a férfit"

Phase A only PROPOSES; nothing is cut. The score is a heuristic, not a calibrated probability.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import RetakeGroup, Status, Take, Word
from .normalization import ends_sentence, tokens_match, trails_off


@dataclass
class DetectorConfig:
    max_take_words: int = 120  # longest abandoned take considered (whole re-read passages happen)
    max_take_seconds: float = 60.0
    min_match_across_sentence: int = 4  # restart after a completed sentence needs this many matching words
    min_match_words: int = 2  # matching prefix length to call it a restart (except stutters)
    min_coverage: float = 0.5  # matched / abandoned-take length for "correction"
    restart_pause: float = 0.25  # a pause before the restart is supporting evidence
    suggest_threshold: float = 0.6  # score >= threshold -> SUGGESTED, else REVIEW_REQUIRED


def _match_len(words: list[Word], i: int, j: int, limit: int) -> int:
    """How many consecutive words starting at i match those starting at j (up to `limit`)."""
    m = 0
    while m < limit and j + m < len(words):
        last_of_take = m == limit - 1
        if not tokens_match(words[i + m].norm, words[j + m].norm, allow_partial=last_of_take):
            break
        m += 1
    return m


def _find_restart(words: list[Word], i: int, cfg: DetectorConfig) -> tuple[int, int] | None:
    """Best restart position j > i for a take starting at i. Returns (j, match_len)."""
    best: tuple[float, int, int] | None = None
    for j in range(i + 1, min(len(words), i + cfg.max_take_words + 1)):
        if words[j].start - words[i].start > cfg.max_take_seconds:
            break
        take_len = j - i
        m = _match_len(words, i, j, take_len)
        if m == 0:
            continue
        # A take ending in a completed sentence is usually not abandoned: the next sentence just
        # happens to start the same way ("...az ablaknál. A férfi lassan..."). Narrators do re-read
        # whole passages though, so a long matching prefix overrides this.
        if ends_sentence(words[j - 1].text) and m < cfg.min_match_across_sentence:
            continue
        # Hyphenated reduplication split by ASR ("oda-vissza" -> "vissza", "-vissza") is text, not a retake.
        if words[j].text.startswith(("-", "–")):
            continue
        if take_len == 1:
            # One-word take: a whole word that is just the beginning of the next one ("az | azonos",
            # "vagy | vagyonért") is ordinary text. Accept a partial word only if ASR marked it as cut off.
            exact = words[i].norm == words[j].norm
            # "Nem, nem" / "Jól, jól": comma-separated doubling is deliberate dialogue, not a stutter.
            if exact and words[i].text.rstrip().endswith(","):
                continue
            ok = m == 1 and (exact or trails_off(words[i].text))
        else:
            ok = m >= cfg.min_match_words and m / take_len >= cfg.min_coverage
        if not ok:
            continue
        # Prefer full coverage, then longer matches, then the earliest restart.
        key = (m / take_len, m, -j)
        if best is None or key > best[0]:
            best = (key, j, m)
    return None if best is None else (best[1], best[2])


def _score(words: list[Word], i: int, j: int, m: int, cfg: DetectorConfig) -> tuple[float, list[str]]:
    take_len = j - i
    reasons: list[str] = []
    score = 0.0
    coverage = m / take_len
    if coverage == 1.0:
        score += 0.4
        reasons.append(f"the abandoned take ({take_len} words) is fully repeated at the restart")
    else:
        score += 0.2
        reasons.append(f"{m}/{take_len} words repeat, then the text diverges (likely a misread word)")
    if m >= 3:
        score += 0.2
        reasons.append(f"long matching prefix ({m} words)")
    elif m == 1:
        reasons.append("only one repeated word: could be an intentional repetition in the book")
    pause = words[j].start - words[j - 1].end
    if pause >= cfg.restart_pause:
        score += 0.2
        reasons.append(f"{pause:.2f}s pause before the restart")
    if trails_off(words[j - 1].text):
        score += 0.2
        reasons.append("ASR marked the abandoned take as trailing off ('...')")
    a = words[j - 1].norm
    b = words[j + m - 1].norm if coverage == 1.0 else None
    if b is not None and a != b and b.startswith(a):
        score += 0.2
        reasons.append(f"the last word of the abandoned take is cut off ('{words[j - 1].text}')")
    return min(score, 1.0), reasons


def collapse_asr_loops(words: list[Word], max_gap: float = 0.15, min_repeats: int = 3) -> list[Word]:
    """Remove Whisper repetition loops ("két két két két ...").

    An n-gram repeated >= min_repeats times back to back with no pause in between is an ASR
    hallucination: a narrator restarting always pauses first. Keeps the first occurrence.
    """
    out: list[Word] = []
    i = 0
    while i < len(words):
        collapsed = False
        for n in range(1, 7):
            reps = 1
            while i + (reps + 1) * n <= len(words):
                a, b = words[i + (reps - 1) * n : i + reps * n], words[i + reps * n : i + (reps + 1) * n]
                if [w.norm for w in a] != [w.norm for w in b] or b[0].start - a[-1].end > max_gap:
                    break
                reps += 1
            if reps >= min_repeats:
                out.extend(words[i : i + n])
                i += reps * n
                collapsed = True
                break
        if not collapsed:
            out.append(words[i])
            i += 1
    return out


def detect_retakes(words: list[Word], cfg: DetectorConfig | None = None) -> list[RetakeGroup]:
    cfg = cfg or DetectorConfig()
    words = collapse_asr_loops(words)
    groups: list[RetakeGroup] = []
    i = 0
    while i < len(words):
        found = _find_restart(words, i, cfg)
        if found is None:
            i += 1
            continue
        # Chain consecutive restarts of the same passage: take1 | take2 | ... | final take.
        takes_bounds = [(i, found[0])]
        scored = [_score(words, i, found[0], found[1], cfg)]
        kinds = []
        cur = found[0]
        while True:
            nxt = _find_restart(words, cur, cfg)
            if nxt is None:
                break
            # Only chain if the next restart re-reads the same beginning.
            if not tokens_match(words[cur].norm, words[i].norm):
                break
            takes_bounds.append((cur, nxt[0]))
            scored.append(_score(words, cur, nxt[0], nxt[1], cfg))
            cur = nxt[0]

        for a, b in takes_bounds:
            n = b - a
            m = _match_len(words, a, b, n)
            kinds.append("stutter" if n == 1 else ("restart" if m == n else "correction"))

        # Final (kept) take: from the last restart to the end of the matched region, at least as long
        # as the longest abandoned take. Its true end is unknown without reference text.
        last_len = max(b - a for a, b in takes_bounds)
        final_end = min(len(words), cur + last_len)
        all_bounds = takes_bounds + [(cur, final_end)]

        gid = f"rg{len(groups) + 1}"
        takes = [
            Take(
                id=f"{gid}_t{k + 1}",
                word_start=a,
                word_end=b,
                start=words[a].start,
                end=words[b - 1].end,
                text=" ".join(w.text for w in words[a:b]),
            )
            for k, (a, b) in enumerate(all_bounds)
        ]
        score = min(s for s, _ in scored)
        reasons = [r for _, rs in scored for r in rs]
        if len(takes_bounds) > 1:
            reasons.append(f"{len(takes_bounds) + 1} consecutive attempts; the last one is the default keep")
        kind = "stutter" if all(k == "stutter" for k in kinds) else ("correction" if "correction" in kinds else "restart")
        # Cut = from the start of the first abandoned take to the start of the kept take.
        cut = [(words[takes_bounds[0][0]].start, words[cur].start)]
        groups.append(
            RetakeGroup(
                id=gid,
                kind=kind,
                takes=takes,
                suggested_keep_take_id=takes[-1].id,
                suggested_cut=cut,
                score=round(score, 2),
                # A lone repeated word may be intentional: never auto-suggest stutters.
                status=Status.SUGGESTED if score >= cfg.suggest_threshold and kind != "stutter" else Status.REVIEW_REQUIRED,
                reasons=reasons,
            )
        )
        i = cur + 1  # continue inside the kept take (it may itself contain a later flub)
    return groups
