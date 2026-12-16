from types import SimpleNamespace
import numpy as np
import soundfile as sf
from audiobook_editor.forced_alignment import align,quiet_points,HungarianCTC,ForcedReview
from audiobook_editor.join_review import Manuscript
from audiobook_editor.word_timing import AcousticContext


def test_free_prefix_suffix_and_repeated_characters():
    logits=np.eye(4)[[3,3,1,1,0,1,2,3]]*10
    path=align(logits,[1,1,2])
    assert path[0][0] in (2,3)
    assert path[1:]==[(5,5),(6,6)]
    assert align(logits[:2],[1,1]) is None
    assert align(logits,[]) is None
    assert align(logits,[0]) is None


def test_accented_ctc_evidence():
    model=HungarianCTC.__new__(HungarianCTC)
    model.vocab={"Ő":1,"R":2,"Ű":3}
    model.segment=lambda *args:(np.eye(4)[[0,1,0,2,0]],1.)
    assert model.match(None,1.,False,["őr"])["agreement"]==1
    assert model.match(None,1.,False,["űr"]) is None
    assert model.match(None,1.,False,["ör"]) is None
    assert model.match(None,8.,True,["őr"]) is None


def test_ctc_never_proposes_a_cut_into_kept_take(tmp_path):
    text=tmp_path/"book.txt"
    text.write_text("Ez marad. Itt folytatódik.")
    words=[dict(start=i,end=i+.8,text=t,norm=t.lower().strip("."))
           for i,t in enumerate("Ez marad. Rossz rész Itt folytatódik.".split())]
    context=AcousticContext(words,Manuscript(text))
    base=SimpleNamespace(updated=context,changes=[],span=lambda s:s,
        refine=lambda *args:dict(status="unverified",seconds=None))
    mock=SimpleNamespace(match=lambda *args:dict(last=1.8,first=4.2))
    review=ForcedReview(base,mock)
    path=tmp_path/"test.wav"
    sf.write(path,np.zeros(6000),1000)
    with sf.SoundFile(path) as audio:
        assert review.refine(audio,[2,4],[2.1,3.8],[4.2,5])["seconds"]==[2,4]
        assert review.refine(audio,[2,4],[2.1,3.8],[3.5,5])["seconds"] is None
        assert review.refine(audio,[4,2],[2.1,3.8])["ctc_status"]=="invalid_order"
    sf.write(path,np.c_[np.zeros(6000),np.ones(6000)*.05],1000)
    with sf.SoundFile(path) as audio:
        assert not quiet_points(audio,2)
