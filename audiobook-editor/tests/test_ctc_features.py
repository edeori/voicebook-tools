import numpy as np
import pytest
from audiobook_editor.ctc_features import make_features,load_logits
from audiobook_editor.take_groups import windows


def test_ctc_alignment_independent_of_edits_and_grid():
    vocab={"<pad>":0,"<s>":1,"</s>":2,"<unk>":3,"|":4,"Ő":5,"R":6,"A":7,"B":8}
    logits=np.eye(9,dtype="float32")[[0,5,0,6,4,7,0,4,8,0]]*10
    words=[dict(norm=s,start=i*.06,end=(i+1)*.06) for i,s in enumerate(["őr","a","b"])]
    x,t=make_features(logits,words,["őr","a","b"],vocab,2)
    assert x.shape==(2,8)
    assert t[:,0].tolist()==[0,1,2]
    assert np.all(t[:,4]==1)
    assert np.all(x[:,5]==1) and not x[:,6].any()
    assert windows([0,.1],np.c_[np.zeros((2,30)),x]).shape==(2,361,41)
    with pytest.raises(ValueError):
        make_features(logits,words,[],vocab,4)


def test_partial_or_gapped_recording_is_rejected(tmp_path):
    np.save(tmp_path/"000014.npy",np.ones((4,3)))
    with pytest.raises(ValueError):
        load_logits(tmp_path)
    (tmp_path/"done").touch()
    with pytest.raises(ValueError):
        load_logits(tmp_path)
    np.save(tmp_path/"000000.npy",np.ones((700,3)))
    assert load_logits(tmp_path).shape==(704,3)
