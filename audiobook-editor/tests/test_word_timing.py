import numpy as np
import soundfile as sf
from audiobook_editor.word_timing import energy,trim,onsets,AcousticContext
from audiobook_editor.join_review import Manuscript


def test_trim_preserves_soft_consonant_and_internal_pause():
    p=np.zeros(100)
    p[15:20]=10**(-52/10)
    p[20:35]=p[65:81]=.01
    w=[dict(start=0,end=1,text="szó")]
    updated,log=trim(w,p,.01)
    assert w[0]["start"]==0 and log[0]["original"]==[0,1]
    assert .11<updated[0]["start"]<.12
    assert .84<updated[0]["end"]<.85
    assert not trim(w,np.zeros(100),.01)[1]


def test_restart_keeps_previous_tail():
    p=np.zeros(100)
    p[:45]=p[80:]=.02
    words=[dict(start=0,end=.4,text="vég."),dict(start=.4,end=1,text="A")]
    revised,_=onsets(words,p,.01)
    assert .45<revised[0]["end"]<.5
    assert .74<revised[1]["start"]<.75


def test_quiet_channel_does_not_hide_speech(tmp_path):
    path=tmp_path/"t.wav"
    samples=np.ones(80400)*.3
    sf.write(path,np.c_[samples,-samples],8000)
    with sf.SoundFile(path) as audio:
        audio.seek(71)
        p,step=energy(audio)
        assert audio.tell()==71 and step==.01
        assert len(p)==1005 and np.all(p>.08)


def test_tightly_attached_note_requires_matching_context(tmp_path):
    path=tmp_path/"book.txt"
    w=[dict(start=i,end=i+.8,text=t,norm=t.lower().strip(".")) for i,t in
       enumerate("Itt volt vége. Baki Most ez következik".split())]
    for sep,expected in [(".221 ","sentence"),(". 221 ","unknown"),(".2024 ","unknown")]:
        path.write_text("Itt volt vége"+sep+"Most ez következik")
        assert AcousticContext(w,Manuscript(path)).context(3,4)==expected
