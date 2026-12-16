from audiobook_editor.manuscript import alignment, supported_restarts


def transcript(text):
    return [
        {"norm": t, "text": t, "start": n * 0.6, "end": n * 0.6 + 0.22}
        for n, t in enumerate(text.split())
    ]


def test_deliberate_repeat_protected():
    text = "a hang elhalt az éjben az éjben majd elindult a ház felé"
    words = transcript(text)
    mapping = alignment(words, text.split())
    assert len(mapping) == len(words)
    assert not supported_restarts(words, text.split(), mapping)


def test_removes_only_the_discarded_repeat():
    book = ["ő", "egyedül", "indult", "el", "a", "sötét", "utcán", "az", "állomás", "felé"]
    words = transcript("ő egyedül indult el a sötét utcán el a sötét utcán az állomás felé")
    mapping = alignment(words, book)
    proposals = supported_restarts(words, book, mapping)
    assert len(proposals) == 1
    assert proposals[0]["word_start"] == 3 and proposals[0]["restart"] == 7


def test_audio_boundaries_require_pause_on_both_sides(monkeypatch):
    from audiobook_editor.manuscript import aligned_restarts

    text = "ő egyedül indult el a sötét utcán az állomás felé"
    words = transcript("ő egyedül indult el a sötét utcán el a sötét utcán az állomás felé")
    mapping = alignment(words, text.split())
    pauses = [dict(start=1.48, end=1.8), dict(start=3.9, end=4.2)]
    monkeypatch.setattr("audiobook_editor.pause_training.pause_candidates", lambda path: pauses)
    (hit,) = aligned_restarts(words, text.split(), mapping, "file.wav")
    assert 1.48 < hit["start"] < 1.8 and 3.9 < hit["end"] < 4.2
    pauses.pop()
    assert aligned_restarts(words, text.split(), mapping, "file.wav") == []
