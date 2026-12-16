import numpy as np
from audiobook_editor.acoustic import label_rows, similarity
from audiobook_editor.corpus_model import sentence_audit, text_rows


def test_spectral_match_and_unverified_regions():
    x = np.eye(16)
    assert similarity(x, x) > similarity(x, x[::-1])
    row = dict(start=1, end=2, restart=2.3, next_end=4, features=[0]*12)
    assert not label_rows([row], {"gaps": [], "kept": []}, "recording")
    flagged, = label_rows([row], {"gaps": [(0.8, 2.2)], "kept": []}, "recording")
    assert flagged["action"] == "isolated"
    enriched, = text_rows([flagged], [], {}, [])
    assert enriched["features"][16] == 1
    assert np.isfinite(enriched["features"]).all()


def test_sentence_audit_exposes_partial_word():
    words = [dict(start=0.1, end=0.4, text="Ez"), dict(start=0.5,end=1,text="jó.")]
    result, = sentence_audit(words,["ez","jó"],{0:0,1:1},[(0.39,0.42)])
    assert result["affected_words"] == [0]
