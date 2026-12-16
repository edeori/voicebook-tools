import numpy as np
import soundfile as sf
from audiobook_editor.join_review import JoinReview,Manuscript
from audiobook_editor.take_groups import prefer_last


def test_preference_never_overrides_an_earlier_choice():
    assert prefer_last([.01,.99],.8)==0
    assert prefer_last([.99,.99,.27],.8)==2
    assert prefer_last([.45,.25],.8) is None
    assert prefer_last([.99,.7],.8) is None


def test_join_requires_quiet_audio_and_agreement(tmp_path):
    text=tmp_path/"book.txt"
    text.write_text("Ez marad. Itt folytatódik.")
    words=[dict(start=i+.1,end=i+.8,text=t,norm=t.lower().strip("."))
           for i,t in enumerate("Ez marad. Rossz rész Itt folytatódik.".split())]
    review=JoinReview(words,Manuscript(text))
    assert review.context(2,4)=="sentence"
    assert review.inside(2.5) and not review.inside(2)
    path=tmp_path/"test.wav"
    sf.write(path,np.zeros(6000),1000)
    with sf.SoundFile(path) as audio:
        result=review.refine(audio,[2,4],[2.1,3.8],[4.1,5.8])
        assert result==dict(status="sentence",seconds=[2.,4.])
        assert review.refine(audio,[2,4],[2.1,3.8],[3,4])["seconds"] is None
    sf.write(path,np.ones(6000)*.1,1000)
    with sf.SoundFile(path) as audio:
        assert review.refine(audio,[2,4],[2.1,3.8])["seconds"] is None
    words[1]["text"]="marad"
    assert review.context(2,4)=="disagree"
    text.write_text("Ez marad itt folytatódik.")
    assert JoinReview(words,Manuscript(text)).context(2,4)=="internal"
