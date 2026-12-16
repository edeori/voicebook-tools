import numpy as np
from audiobook_editor.benchmark import windows,metrics,select_threshold
from audiobook_editor.take_plan import choose,consensus,plan


def test_seams():
    x=np.arange(773)[:,None]
    w=windows(x)
    np.testing.assert_array_equal(w[:,32:-32].reshape(-1)[:len(x)],x.ravel())
    np.testing.assert_array_equal(w[0,-64:],w[1,:64])


def test_scoring_and_protection():
    y=np.array([True,False,True,False])
    p=np.array([.99,.85,.77,.1])
    active=np.ones(4,bool)
    assert select_threshold(y,p,active)>.85
    scores=metrics(y,p,active,.9)
    assert scores["precision"]==1 and scores["recall"]==.5
    assert scores["active_lost_s"]==0


def test_global_choice_reserves_replacement():
    a,b,c=[dict(start=x,reserve_until=y,benefit=w) for x,y,w in [(0,4,4),(1,8,7),(4,9,5)]]
    assert choose([c,b,a])==[a,c]


def test_retake_and_intentional_repeat():
    phrase="indul a vonat ma este"
    text=f"az állomáson most {phrase} {phrase} aztán csend lesz"
    words=[dict(norm=t,start=i,end=i+.8) for i,t in enumerate(text.split())]
    review=[dict(start=3,end=8)]
    p=np.ones(80)*.99
    active=np.ones(80,bool)
    book=f"az állomáson most {phrase} aztán csend lesz".split()
    assert consensus(words,book,[],review,p,active,.93)[0]
    assert not consensus(words,text.split(),[],review,p,active,.93)[0]
    assert not consensus(words,book,[],review,p*.5,active,.93)[0]
    assert not plan(words,text.split(),[],review)[0]


def test_unique_word_loss():
    text="az állomáson most indul a vonat ma este aztán csend lesz"
    words=[dict(norm=t,start=i,end=i+.8) for i,t in enumerate(text.split())]
    assert not consensus(words,text.split(),[],[dict(start=3,end=5)],
                         np.ones(110),np.ones(110,bool),.93)[0]


def test_never_use_replacement_across_an_edit():
    phrase="indul a vonat ma este"
    text=f"az állomáson most {phrase} {phrase} aztán csend lesz"
    words=[dict(norm=t,start=i,end=i+.8) for i,t in enumerate(text.split())]
    book=f"az állomáson most {phrase} aztán csend lesz".split()
    pick,review=consensus(words,book,[(7.9,8.0)],[dict(start=3,end=7.85)],
                          np.full(160,.99),np.ones(160,bool),.93)
    assert not pick and len(review)==1
