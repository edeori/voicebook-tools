"""Match typeset headings and page starts to the spoken words, in source time."""
from collections import Counter
import re
import unicodedata

import numpy as np
from rapidfuzz.fuzz import ratio

from .normalization import normalize_token


def tokens(text):
    return [normalize_token(t) for t in re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text))]


def pdf_index(path, *, display=None):
    import pymupdf

    pages = []
    sizes = Counter()
    with pymupdf.open(path) as doc:
        for page in doc:
            lines = []
            for block in page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)["blocks"]:
                for line in block.get("lines", []):
                    spans = line["spans"]
                    text = " ".join("".join(s["text"] for s in spans).split())
                    if not text:
                        continue
                    size = round(max(s["size"] for s in spans), 1)
                    sizes[size] += len(text)
                    lines.append((size, text))
            pages.append((page.get_label(), lines))
    if not sizes:
        raise ValueError("PDF has no searchable text")
    body = sizes.most_common(1)[0][0]
    book, numbers, titles = [], [], {}
    for physical, (label, lines) in enumerate(pages, 1):
        page = int(label) if label.isdecimal() else physical
        heading = []
        text = []
        for size, line in lines:
            if size >= body * 1.16 and any(c.isalpha() for c in line):
                heading.append(line)
            elif heading:
                break
        top=[line for _,line in lines[:2] if line != str(page)]
        if not heading and top and re.fullmatch(r"[1-9]\d{0,2}\.",top[0]):
            heading=[top[0]+" fejezet"]
        if heading:
            titles[page] = " ".join(heading).replace("!", " ").strip()
        for _, line in lines:
            if text and text[-1].endswith(("-", "\u00ad")) and line[0].islower():
                text[-1] = text[-1][:-1] + line
            else:
                text.append(line)
        page_text = unicodedata.normalize("NFKC", " ".join(text)).replace("\u00ad","")
        if display is not None:
            display.extend(re.findall(r"[^\W_]+", page_text))
        part = tokens(page_text)
        numbers.extend([page] * len(part))
        book.extend(part)
    return book, numbers, titles


def spoken_title(words, first, title):
    """Match the full heading, including subtitles and an optional spoken 'fejezet'."""
    expected = tokens(title)
    if not expected:
        return None
    if expected[0].isdigit() and first + 1 < len(words) and words[first+1]["norm"] == "fejezet":
        if words[first]["norm"].isdigit() and words[first]["norm"] != expected[0]:
            return None
        first += 2
        expected = expected[2:] if expected[1:2] == ["fejezet"] else expected[1:]
        if not expected:
            return first - 1
    best = (0, None)
    phrase = "".join(expected)
    for stop in range(first + 1, min(len(words), first + len(expected) + 4) + 1):
        heard = "".join(w["norm"] for w in words[first:stop])
        score = ratio(phrase, heard)
        if score > best[0]:
            best = score, stop - 1
    if best[0] < 85:
        return None
    last = best[1]
    # Whisper can split a spoken year and its Hungarian suffix ("1922", "-ig").
    while last + 1 < len(words) and re.fullmatch(r"-[a-záéíóöőúüű]+", words[last+1].get("text", "")):
        last += 1
    return last


def quiet_gap(audio, target, before, after):
    """Find a contiguous quiet run near a word edge. Never split at an ASR timestamp alone."""
    rate = audio.samplerate
    hop = max(1, round(rate * .01))
    lo = max(0, round((target - before) * rate))
    hi = min(len(audio), round((target + after) * rate))
    count = (hi - lo) // hop
    if count <= 0:
        return None
    audio.seek(lo)
    data = audio.read(count * hop, always_2d=True)
    power = np.max(data ** 2, axis=1).reshape(count, hop).mean(axis=1)
    edges = np.flatnonzero(np.diff(np.r_[False, power < 10**(-4.8), False]))
    gaps = [(lo+a*hop, lo+b*hop) for a,b in edges.reshape(-1, 2) if b-a >= 12]
    if not gaps:
        return None
    anchor = target * rate
    a, b = min(gaps, key=lambda g: max(g[0]-anchor, anchor-g[1], 0) - .1*(g[1]-g[0]))
    return int((a+b)//2)


CARDINALS = ("nulla egy kettő három négy öt hat hét nyolc kilenc tíz tizenegy tizenkettő "
             "tizenhárom tizennégy tizenöt tizenhat tizenhét tizennyolc tizenkilenc húsz huszonegy").split()


def heading_words(words):
    # Numeric chapter starts are often written as 1. by Whisper.
    return [dict(w,norm=CARDINALS[int(w["norm"])]) if w["norm"].isdecimal()
            and len(w["norm"])<=2 and int(w["norm"])<len(CARDINALS) else w for w in words]


def locate(audio, words, mapping, numbers, titles, starts):
    rate = audio.samplerate
    pages = {i: numbers[j] for i, j in mapping.items()}
    headings = {}
    seen = set()
    spoken=heading_words(words)
    # A bare chapter number in print can be spoken as an ordinal or cardinal.
    ordinals = ("nulladik első második harmadik negyedik ötödik hatodik hetedik nyolcadik "
                "kilencedik tizedik tizenegyedik tizenkettedik tizenharmadik tizennegyedik "
                "tizenötödik tizenhatodik tizenhetedik tizennyolcadik tizenkilencedik huszadik "
                "huszonegyedik huszonkettedik").split()
    for page,title in titles.items():
        match=re.fullmatch(r"(\d+)\. fejezet",title)
        if not match:
            continue
        num=int(match[1])
        forms={str(num)}
        for names in (ordinals,CARDINALS):
            if num<len(names):
                forms.add(names[num])
        anchor=next((k for k in sorted(pages) if pages[k]==page),None)
        if anchor is None:
            continue
        for i in range(max(0,anchor-3),anchor+1):
            if words[i]["norm"] not in forms:
                continue
            end=i+int(i+1<len(words) and words[i+1]["norm"]=="fejezet")
            if end+1>=len(words) or words[end+1]["start"]-words[end]["end"]<.25:
                continue
            onset=words[i]["start"]
            boundary=max((s for s in starts if 0<=onset-s/rate<5),default=None)
            if boundary is None:
                if not i or onset-words[i-1]["end"]<.5:
                    continue
                boundary=quiet_gap(audio,(onset+words[i-1]["end"])/2,.5,.5)
            split=quiet_gap(audio,words[end]["end"],.15,min(1.7,words[end+1]["start"]-words[end]["end"]))
            if boundary is not None and split and boundary<split<words[end+1]["end"]*rate:
                headings[boundary]=(title,page,split)
                seen.add(page)
                break
    for i, word in enumerate(spoken):
        numeric=word is not words[i]
        if i and word["norm"] != "fejezet" and i not in pages and not numeric:
            continue
        first = i-1 if i and word["norm"] == "fejezet" else i
        page = next((pages[j] for j in range(first, first+45) if j in pages), None)
        if numeric and pages.get(first+1) in titles:
            following=pages[first+1]
            if (page is not None and following==page+1 and
                    tokens(titles[following])[:2]==[word["norm"],spoken[first+1]["norm"]]):
                page=following
        if page not in titles or page in seen:
            continue
        title = titles[page]
        if first and word["norm"] != "fejezet" and [word["norm"]] != tokens(title)[:1]:
            continue
        # A part heading and its first numbered chapter can share one PDF heading.
        # Mark the start of the part, but measure the pause after the complete title.
        combined = re.search(r"\s(\d+\.\s+.+)$", title)
        if combined and word["norm"] == "fejezet" and not title[0].isdigit():
            part = next((k for k in range(first-1, max(0, first-30), -1)
                         if words[k]["norm"] == "rész"), None)
            if part is None:
                continue
            prefix = "".join(tokens(title[:combined.start()])[1:])
            if ratio(prefix, "".join(w["norm"] for w in words[part+1:first])) < 85:
                continue
            last = spoken_title(words, first, combined.group(1))
            first = part - 1
        else:
            last = spoken_title(spoken if numeric and not title[0].isdigit() else words, first, title)
        # A foreign title may be transcribed phonetically. Only accept one
        # isolated token after a confirmed chapter number at the file opening.
        expected=tokens(title)
        if (last is None and first==0 and len(expected)==2 and len(words)>5
                and expected[0] in CARDINALS[1:] and expected[0]==spoken[0]["norm"]
                and words[1]["start"]-words[0]["end"]>=.4
                and words[2]["start"]-words[1]["end"]>=.6
                and words[1]["end"]<=6 and words[1]["norm"].isalpha()
                and sum(pages.get(k)==page for k in range(2,min(len(words),12)))>=5):
            last=1
        if last is None or last+1 >= len(words):
            continue
        onset = words[first]["start"]
        boundary = max((s for s in starts if s <= (onset+.5)*rate), default=None)
        if boundary is None or onset - boundary/rate > 5:
            if not first or onset - words[first-1]["end"] < .4:
                continue
            boundary = quiet_gap(audio, (onset + words[first-1]["end"])/2, 1, 1)
            if boundary is None:
                continue
        if boundary in headings:
            continue
        split = quiet_gap(audio, words[last]["end"], .35, 1.7)
        if split is None or split <= boundary or split >= (words[last+1]["start"]+1.6)*rate:
            raise ValueError(f"No safe pause after {title} ({page}. oldal)")
        headings[boundary] = (title, page, split)
        seen.add(page)
    return headings, pages


def page_marks(words, pages, segments, rate, marked):
    for i, page in pages.items():
        if page <= 0 or page % 50 or page in marked:
            continue
        frame = round(words[i]["start"] * rate)
        for seg in segments:
            if seg["start_sample"] <= frame < seg["end_sample"]:
                marked.add(page)
                yield seg["timeline_seconds"] + (frame-seg["start_sample"])/rate, f"{page}. oldal"
                break
