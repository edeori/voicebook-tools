from xml.etree import ElementTree as ET
import soundfile as sf
import numpy as np
from audiobook_editor.training_labels import marker_scale
from audiobook_editor.navigation import locate
from audiobook_editor.pause_adapt import apply


def test_marker_track_units_are_independent_of_event_units():
    doc=ET.fromstring('<Song><MarkerTrack timeFormat="0"><MarkerEvent timeFormat="2"/></MarkerTrack></Song>')
    assert marker_scale(doc)==1
    doc[0].set("timeFormat","2")
    assert marker_scale(doc)==.5


def test_cardinal_on_previous_pdf_page(tmp_path):
    path=tmp_path/"t.wav"
    sf.write(path,np.zeros(7000),1000)
    words=[dict(norm=t,start=i*1.5,end=i*1.5+.5) for i,t in enumerate(["14","először","nem","vagy"])]
    with sf.SoundFile(path) as audio:
        h,_=locate(audio,words,{0:0,1:1,2:2,3:3},[177,178,178,178],{178:"Tizennégy Először"},[0])
    assert h[0][:2]==("Tizennégy Először",178)


def test_quiet_model_cannot_shorten_active_sound(tmp_path):
    audio=tmp_path/"a.wav"
    x=np.zeros(3000)
    x[800:850]=.4
    sf.write(audio,x,1000)
    row=dict(start=.4,end=1.6,features=[0])
    model=dict(mean=[0],scale=[1],coefficients=[0],intercept=10,threshold=.9,margins=[[.15,.15],[0,0]])
    with sf.SoundFile(audio) as stream:
        assert not apply({"retake_groups":[]},[row],model,stream)["retake_groups"]
