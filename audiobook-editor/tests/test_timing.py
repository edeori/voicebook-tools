import numpy as np
import pytest
from audiobook_editor.timing import decide, insert_spaces, apply_timing


def test_timing_direction_and_limits():
    prob=np.array([[.01,.98,.01],[.01,.01,.98],[.93,.06,.01]])
    amount=np.array([[.5,0],[.6,1],[.5,.1]])
    action=decide(np.ones(3),prob,amount,.9,.9)
    np.testing.assert_allclose(action,[-.5,.45,0])


def test_insert_is_non_destructive_and_shifts_later_clips():
    original=[dict(start_sample=0,end_sample=800,crossfade_samples=0,timeline_seconds=1.),
              dict(start_sample=1200,end_sample=1800,crossfade_samples=5,timeline_seconds=1.795)]
    out,end=insert_spaces(original,[dict(at=.3,seconds=.1),dict(at=.6,seconds=.2),
                                    dict(at=.95,seconds=.5)],1000,2.395)
    assert [(s["start_sample"],s["end_sample"]) for s in out]==[(0,300),(300,600),(600,800),(1200,1800)]
    assert [s["timeline_seconds"] for s in out]==pytest.approx([1.,1.4,1.9,2.095])
    assert end==pytest.approx(2.695)
    assert original[0]["end_sample"]==800


def test_protect_speech_and_prior_decisions(monkeypatch):
    monkeypatch.setattr("audiobook_editor.timing.adjustments",lambda *_:[.1,-.2,.3])
    source=dict(retake_groups=[dict(id="take",suggested_cut=[[1.,1.8]])])
    rows=[dict(start=i,end=i+.8) for i in range(3)]
    power=np.zeros(300)
    power[30]=1
    result=apply_timing(source,rows,{},power,.01)
    assert result["spaces"]==[dict(at=2.4,seconds=.3)]
    assert result["retake_groups"]==source["retake_groups"]
