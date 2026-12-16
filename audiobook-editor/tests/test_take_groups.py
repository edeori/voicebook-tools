import numpy as np
from audiobook_editor.take_groups import groups,sequence,proposal,windows,decode,boundary_safe,RADIUS


def test_three_attempts_jointly():
    words=[dict(norm=w,start=i,end=i+.8) for i,w in enumerate("abcxabc yabc".replace(" ",""))]
    g,=groups(words)
    assert g["phrase"]=="a b c"
    assert len(g["spans"])==3
    assert sequence(g,np.zeros((120,30))).shape==(3,40)
    assert proposal([.98,.02,.99],.8)==1
    assert proposal([.98,.95,.99],.8) is None
    assert proposal([.98,.02,.01],.8) is None
    assert proposal([.98,.02,.6],.8) is None


def test_reverse_end_and_protect_kept_take():
    x=np.arange(1000*30).reshape(1000,30)
    w=windows([25.,27.],x)
    assert w[0,RADIUS+1,0]==x[251,0]
    assert w[1,RADIUS+1,0]==x[269,0]
    scores=np.zeros(w.shape[:2])
    scores[0,RADIUS-5]=1
    scores[1,RADIUS-10]=1
    cut=decode([25.,27.],scores)
    assert cut==[24.5,28.]
    assert boundary_safe([25,27],cut,[29,31],100)
    assert not boundary_safe([25,27],cut,[27.5,31],100)
    assert not boundary_safe([25,27],[26,27],[29,31],100)
