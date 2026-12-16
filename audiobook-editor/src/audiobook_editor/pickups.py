"""Non-destructive, low-priority pickup candidates for human listening."""
import re
from rapidfuzz.distance import Levenshtein
from bisect import bisect_right


def plausible_change(heard, expected, printed, vocabulary):
    """Suppress spelling-only and common ASR variants, keeping real short word contrasts."""
    if (expected, heard) in {("ún","úgynevezett"), ("pl","például"), ("stb","satöbbi")}:
        return False
    if re.fullmatch("[IVXLCDM]+", printed):
        return False
    def sound(t):
        return t.replace("ly","j").replace("ch","h").replace("cz","c")
    if sound(heard)==sound(expected):
        return False
    if heard in vocabulary:
        return True
    if printed[0].isupper() or Levenshtein.distance(heard, expected)<2:
        return False
    return True


def candidates(words, mapping, book, numbers, display, rate):
    """One substitution between two pairs of consecutive exact book matches."""
    heard = [w["norm"] for w in words]
    vocabulary = set(book)
    for i in range(2, len(words)-2):
        j = mapping.get(i-1, -2)+1
        if i in mapping or j < 2 or j+2 >= len(book):
            continue
        if any(mapping.get(i+d) != j+d for d in (-2,1,2)):
            continue
        word = words[i]
        p = word.get("probability")
        if p is None or not .85 <= p <= 1 or word["end"] <= word["start"]:
            continue
        if heard[i] == book[j] or not (heard[i].isalpha() and book[j].isalpha()):
            continue
        if not plausible_change(heard[i],book[j],display[j],vocabulary):
            continue
        if any(words[k+1]["start"] - words[k]["end"] > 1.5 for k in range(i-2,i+2)):
            continue
        # A nearby complete reread is handled by the retake logic.
        if any(heard[k:k+5] == book[j-2:j+3] for k in range(max(0,i-42),min(len(words),i+41))):
            continue
        yield dict(page=numbers[j],expected=display[j],transcript=word["text"].strip(" .,!?;:„”–—"),
                   probability=p,source_seconds=word["start"],end_seconds=word["end"],
                   context=" ".join(display[max(0,j-6):j]+["["+display[j]+"]"]+display[j+1:j+7]),
                   start_sample=round(word["start"]*rate),end_sample=round(word["end"]*rate))


def locate_pickups(rows, segments, rate, source, track):
    starts = [s["start_sample"] for s in segments]
    for row in rows:
        index = bisect_right(starts,row["start_sample"])-1
        if index < 0 or row["end_sample"] > segments[index]["end_sample"]:
            continue
        segment = segments[index]
        when = segment["timeline_seconds"]+(row["start_sample"]-segment["start_sample"])/rate
        yield dict(row, project_seconds=when, source=source.name, track=track)


def pickup_label(row):
    return f"{row['expected']} · {row['page']}. oldal"


def _sound_key(token):
    # Only collapse specific spelling families. Length can distinguish e.g. meghal/meghall.
    for stem, spoken in (("chat","cset"), ("steak","szték"), ("snack","sznekk"),
                         ("chip","csipp"), ("randevú","rendezvú")):
        if token.startswith(stem):
            token = spoken + token[len(stem):]
            break
    return token.replace("lly","jj").replace("nnyá","nyjá").replace("ly","j")


def pickup_pair(row):
    return tuple(re.sub(r"[^\w]", "", row[k].casefold()) for k in ("expected","transcript"))


def select_pickups(rows, evidence=None):
    """Filter only marker visibility, after speech protection and timeline mapping."""
    from collections import Counter


    counts = Counter(map(pickup_pair, rows))
    visible, hidden = [], []
    for row in rows:
        a,b = pickup_pair(row)
        reason = None
        if counts[a,b] > 1:
            reason = "ismétlődő szópár"
        elif (_sound_key(a) == _sound_key(b) or
              any(a.startswith(x) and b.startswith(y) and a[len(x):] == b[len(y):]
                  for x,y in (("steak","szék"), ("mellkas","melkos"))) or (a,b) in {
            ("mennydörgés","mendörgés"), ("ódzkodtam","óckodtam"),
            ("tarot","taró"), ("hova","hová"), ("ahova","ahová"),
            ("lefele","lefelé"), ("felfele","felfelé"), ("hazafele","hazafelé"),
            ("fölfelé","felfelé"), ("fölösleges","felesleges")}):
            reason = "valószínű kiejtési vagy írásváltozat"
        elif (a,b) in {("egy","az"), ("egy","a"), ("a","egy"), ("az","egy"),
                       ("meglepésemre","meglepetésemre"), ("magamat","magam"),
                       ("életedet","életed"), ("eszek","eszem"), ("hosszasabb","hosszabb"),
                       ("épp","éppen"), ("legfőképp","legfőképpen"), ("sem","se")}:
            reason = "névelő vagy gyakori alakváltozat"
        elif evidence is not None:
            verdict = evidence.get((row["source"],row["source_seconds"],a,b))
            if verdict != "Whisper":
                reason = "második felismerő szerint PDF" if verdict == "PDF" else "nincs megerősítés"
        if reason:
            hidden.append(dict(row,reason=reason,occurrences=counts[a,b]))
        else:
            visible.append(row)
    return visible,hidden
