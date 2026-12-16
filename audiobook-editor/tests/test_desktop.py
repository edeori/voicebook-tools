from types import SimpleNamespace
import numpy as np
import pymupdf
import soundfile as sf
from audiobook_editor.app_job import run_job
from audiobook_editor.navigation import pdf_index
from audiobook_editor.portable import scores


def test_gru_reset_after_shapes():
    w = [np.zeros((2,9)),np.zeros((3,9)),np.zeros((2,9))]
    result=scores(np.zeros((4,10,2)),w+w+[np.ones((6,1)),np.zeros(1)])
    np.testing.assert_array_equal(result,np.full((4,10),.5))


def test_numbered_pdf_and_cached_job(tmp_path,monkeypatch):
    book=tmp_path/"book.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((60,65),"1\n1.\nA kis kutya gyorsan szalad haza.")
        pdf.save(book)
    assert pdf_index(book)[2]=={1:"1. fejezet"}
    audio=tmp_path/"01.wav"
    samples=np.zeros(9000)
    samples[500:900]=.1
    samples[2000:7800]=.1
    sf.write(audio,samples,1000)
    def transcribe(*args,**kwargs):
        return dict(words=[dict(norm=t,text=t,probability=.98,start=i+1,end=i+1.5)
            if i else dict(norm="1",text="1.",start=.5,end=.9,probability=1)
            for i,t in enumerate("1 a kis kutya gyorsan szalad haza".split())])
    monkeypatch.setattr("audiobook_editor.app_job.transcribe",transcribe)
    args=SimpleNamespace(book=book,chapter=["1:0"],inputs=[audio],out=tmp_path/"test.song",pause_model=None)
    edl=run_job(args)
    assert edl["markers"][0][1]=="1. fejezet · 1. oldal"
    assert (tmp_path/"test.work"/"progress.txt").read_text().startswith("Studio One")
    assert len(list((tmp_path/"test.work").glob("*.json")))==1
