import numpy as np
import pytest
import soundfile as sf

from audiobook_editor.coverage import guard
from audiobook_editor.mel import cached, combine


def words(text):
    return [dict(norm=w,start=i,end=i+0.8) for i,w in enumerate(text)]


def test_unique_word_protected_but_repeated_phrase_can_go():
    book=list("abcdefghijklm")
    spoken=list("abcdefdefghijklm")
    repeat=dict(start_sample=30,end_sample=60)
    unique=dict(start_sample=100,end_sample=110)
    kept,info=guard(words(spoken),book,None,[unique,repeat],10)
    assert kept==[repeat]
    assert info["veto"][0]["text"]=="h"
    assert info["unmatched_after"]==0


def test_gap_report_is_not_a_cut():
    book=list("abcdefghijklmnop")
    cuts,info=guard(words(book[:5]+book[10:]),book,[42]*len(book),[],10)
    assert not cuts
    assert info["possible_gaps"]==[dict(source_seconds=5,reference=5,page=42,count=5,excerpt="f g h i j")]
    with pytest.raises(ValueError):
        guard(words("xyz"),book,None,[],10)


def test_logmel_stereo_block_boundary_and_cache(tmp_path):
    path=tmp_path/"audio.wav"
    samples=np.zeros(301*800)
    samples[-800:]=np.sin(np.arange(800)*np.pi/4)
    sf.write(path,np.stack([samples,samples],axis=1),8000)
    mel=cached(path,301,tmp_path)
    assert combine(np.zeros((301,30)),mel).shape==(301,190)
    assert mel[-1].max()>mel[-2].max()+30
    np.testing.assert_array_equal(mel,cached(path,301,tmp_path))
    with pytest.raises(ValueError,match="Stale"):
        cached(path,300,tmp_path)


def test_word_fragment_between_two_cuts_rolls_back_both():
    text=list("abcdefghijkl")
    cuts=[dict(start_sample=210,end_sample=420),dict(start_sample=440,end_sample=610)]
    kept,info=guard(words(text),text,None,cuts,100)
    assert kept==[]
    assert [v["text"] for v in info["veto"]]==["e","e"]
