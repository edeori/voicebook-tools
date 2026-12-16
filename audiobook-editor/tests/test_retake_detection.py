from audiobook_editor.models import Status, Word
from audiobook_editor.normalization import normalize_token
from audiobook_editor.retake_detection import detect_retakes


def words_from(spec: str, pause_at: set[int] = frozenset(), pause: float = 0.6) -> list[Word]:
    """Synthetic transcript: 0.3s per word, 0.05s gap, a longer pause before indices in pause_at."""
    out, t = [], 0.0
    for k, tok in enumerate(spec.split()):
        if k in pause_at:
            t += pause
        out.append(Word(f"w{k + 1}", round(t, 3), round(t + 0.3, 3), tok, normalize_token(tok)))
        t += 0.35
    return out


def test_restart_with_cut_off_word():
    # "Amikor belépett a szobába, meglátta a fér... | Amikor belépett a szobába, meglátta a férfit az ablaknál."
    text = "Amikor belépett a szobába, meglátta a fér Amikor belépett a szobába, meglátta a férfit az ablaknál."
    ws = words_from(text, pause_at={7})
    groups = detect_retakes(ws)
    assert len(groups) == 1
    g = groups[0]
    assert g.kind == "restart"
    assert g.status == Status.SUGGESTED
    assert g.takes[0].word_start == 0 and g.takes[0].word_end == 7
    assert g.suggested_keep_take_id == g.takes[-1].id
    cut_start, cut_end = g.suggested_cut[0]
    assert cut_start == ws[0].start and cut_end == ws[7].start


def test_triple_attempt_and_misread_correction():
    text = "Elindult a a hegyre. Meglátta a nőt meglátta a férfit."
    ws = words_from(text, pause_at={6})
    groups = detect_retakes(ws)
    kinds = [g.kind for g in groups]
    assert kinds == ["stutter", "correction"]
    stutter, correction = groups
    assert stutter.status == Status.REVIEW_REQUIRED  # a single repeated word may be intentional
    assert correction.takes[0].text == "Meglátta a nőt"


def test_clean_reading_has_no_groups():
    ws = words_from("Ez egy teljesen hibátlan mondat, amelyben nincs semmilyen ismétlés.")
    assert detect_retakes(ws) == []


def test_new_sentence_with_same_start_is_not_a_retake():
    # Found on the smoke test: "férfit" / "férfi" are different words, and the first take is a full sentence.
    ws = words_from("meglátta a férfit az ablaknál. A férfi lassan megfordult.")
    assert detect_retakes(ws) == []


def test_word_that_prefixes_the_next_word_is_not_a_stutter():
    # False positives found on a clean 40-minute recording.
    for text in ["a vagy vagyonért harcolt", "ez az azonos eset", "a ma magyar nyelve", "oda vissza -vissza járt"]:
        assert detect_retakes(words_from(text)) == [], text


def test_cut_off_single_word_marked_by_asr_is_a_stutter():
    groups = detect_retakes(words_from("a vagyo... vagyonért harcolt", pause_at={2}))
    assert [g.kind for g in groups] == ["stutter"]


def test_three_takes_are_chained():
    text = "A kapu előtt A kapu előtt áll A kapu előtt állt a ház."
    ws = words_from(text, pause_at={3, 7})
    groups = detect_retakes(ws)
    assert len(groups) == 1
    assert len(groups[0].takes) == 3
    assert groups[0].suggested_cut[0] == (ws[0].start, ws[7].start)


def test_asr_repetition_loop_is_collapsed_not_reported():
    # Whisper loop: no pauses between copies (words_from uses 0.05 s gaps)
    assert detect_retakes(words_from("a két két két két két két év alatt")) == []


def test_comma_doubling_is_dialogue():
    assert detect_retakes(words_from("Nem, nem mondtam ilyet")) == []
