import numpy as np
import soundfile as sf
from audiobook_editor.neural import targets,decode,features


def test_verified_mask():
    y=targets(60,{"kept":[(0,1),(3,4)],"gaps":[(1,3)]})
    assert y[:,3].sum()==40
    assert y[:,0].sum()==20
    assert y[10,1]>0.8 and y[30,2]>0.8
    assert not y[45:].any()


def test_neural_boundaries(tmp_path):
    p=tmp_path/"test.wav"
    a=np.full(4000,.25)
    a[800:1200]=0
    a[2700:3300]=0
    sf.write(p,a,1000)
    pred=np.zeros((40,3))
    pred[10:30,0]=.92
    pred[10,1]=pred[30,2]=.95
    with sf.SoundFile(p) as audio:
        assert decode(audio,pred,.95)==[]
        (x,y),=decode(audio,pred,.85)
        assert .98<x<1.12 and 2.98<y<3.12
    sf.write(p,np.full(4000,.25),1000)
    with sf.SoundFile(p) as audio:
        assert not decode(audio,pred,.85)


def test_alignment_features(tmp_path):
    p=tmp_path/"test.wav"
    sf.write(p,np.zeros(32000),8000)
    text="itt kezdődik a fejezet".split()
    words=[dict(norm=w,text=w,start=i,end=i+.5) for i,w in enumerate(text)]
    x=features(p,words,text)
    assert x.shape==(40,30) and np.isfinite(x).all()
    assert x[:,12].sum()==20 and x[0,23]==1


def test_replay_prioritises_verified_false_cuts():
    from audiobook_editor.neural import keep_weights
    x=np.zeros((5,30))
    x[1:4,7]=1
    y=targets(5,{"kept":[(0,.2),(.4,.5)],"gaps":[(.2,.3)]})
    w,bad=keep_weights(x,y,np.zeros(5),[dict(start_sample=400,end_sample=500)],1000)
    assert w.tolist()==[8,24,1,1,2]
    assert bad.tolist()==[True,True,False,False,False]


def test_veto_preserves_entire_uncertain_take():
    from audiobook_editor.neural import protected_cuts
    x=np.zeros((40,30))
    x[2:6,7]=x[2:6,12]=1
    x[12:16,7]=1
    prob=np.ones((40,3))
    prob[13,0]=.4
    approved,review=protected_cuts([(0,1),(1,2),(2,3)],x,prob)
    assert approved==[(2,3)]
    assert [r["start"] for r in review]==[0,1]
