import numpy as np
from audiobook_editor.take_pairs import pairs, label, decide, inputs


def test_repeated_take_has_distinct_source_times():
    words=[dict(norm=w,start=i,end=i+.5) for i,w in enumerate("abcxabc")]
    pair,=pairs(words)
    assert pair["spans"]==[[0,2.5],[4,6.5]]
    assert inputs(pair,np.ones((70,30))).shape==(2,36)
    assert inputs(pair,np.ones((40,30))) is None
    words[4]["start"]=60
    words[5]["start"]=61
    assert not list(pairs(words))


def test_unverified_or_mixed_take_is_excluded():
    checks=dict(kept=[[0,1],[5,7]],gaps=[[2,5]])
    assert label([0,1],checks)==0
    assert label([2,4],checks)==1
    assert label([4,6],checks) is None
    assert label([1,2],checks) is None


def test_choice_requires_confident_opposite_outcomes():
    assert decide([.95,.05],.8)==0
    assert decide([.1,.9],.8)==1
    for s in [[.9,.95],[.05,.05],[.6,.1],[.95,.4]]:
        assert decide(s,.8) is None
