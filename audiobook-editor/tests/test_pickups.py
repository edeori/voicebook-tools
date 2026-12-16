import json

import numpy as np
import pymupdf
import pytest
import soundfile as sf

from audiobook_editor.arrangement import auto_cut
from audiobook_editor.pickups import plausible_change, candidates
from test_arrangement import read_song


def test_pickup_blocks_speech_cut_and_follows_preceding_edits(tmp_path):
    pdf=tmp_path/"book.pdf"
    with pymupdf.open() as doc:
        doc.new_page().insert_text((50,50),"A kis kutya gyorsan szalad haza.")
        doc.save(pdf)
    wav=tmp_path/"take.wav"
    sf.write(wav,np.full(9000,.1),1000)
    words=[dict(norm=w,text=w,probability=.98,start=i+2,end=i+2.5)
           for i,w in enumerate("a kis macska gyorsan szalad haza".split())]
    src=tmp_path/"a.json"
    src.write_text(json.dumps(dict(source_audio=str(wav),sample_rate=1000,channels=1,
        duration_seconds=9,transcript_words=words,retake_groups=[
            dict(id="earlier",suggested_cut=[[.3,1.3]]),
            dict(id="bad",suggested_cut=[[3.8,4.7]])])))
    out=tmp_path/"demo.song"
    edl=auto_cut([src],out,manuscript=pdf)
    tracks,marks=read_song(out)
    assert marks["kutya · 1. oldal"]==pytest.approx(3.495)
    assert edl["tracks"][0]["skipped_for_pickups"][0]["group_id"]=="bad"
    assert len(list(tracks[0].iter("AudioEvent")))==2
    assert edl["chapter_starts_seconds"]==[0]
    assert not out.with_suffix(".baki.csv").exists()


def test_no_marker_for_reread_or_low_confidence():
    book="a kis kutya gyorsan szalad".split()
    wrong="a kis macska gyorsan szalad".split()
    for seq,p in [(wrong+book,.98),(wrong,.2)]:
        words=[dict(norm=w,text=w,start=i,end=i+.5,probability=p) for i,w in enumerate(seq)]
        assert not list(candidates(words,{0:0,1:1,3:3,4:4},book,[1]*5,book,1000))


def test_spelling_variants():
    assert not plausible_change("monarhia","monarchia","Monarchia",set())
    assert plausible_change("el","le","le",{"el","le"})


def test_book_wide_filter_keeps_review_data_and_distinct_meanings():
    from audiobook_editor.pickups import select_pickups
    rows = [dict(expected=a, transcript=b, track=i+1) for i,(a,b) in enumerate([
        ("Raevan","Raven"), ("raevan","Raven."), ("chatbe","csetbe"),
        ("mosollyal","mosolyjal"), ("egy","az"), ("meghall","meghal"), ("itt","ott")])]
    kept, hidden = select_pickups(rows)
    assert kept == rows[-2:]
    assert len(hidden) == 5
    assert hidden[0]["occurrences"] == hidden[1]["occurrences"] == 2
    assert "reason" not in rows[0]


def test_hidden_marker_does_not_unblock_speech_cut(tmp_path):
    pdf=tmp_path/"book.pdf"
    with pymupdf.open() as doc:
        doc.new_page().insert_text((50,50),"A kis kutya gyorsan szalad haza.")
        doc.save(pdf)
    wav=tmp_path/"read.wav"
    sf.write(wav,np.full(9000,.1),1000)
    words=[dict(norm=w,text=w,probability=.98,start=i+2,end=i+2.5)
           for i,w in enumerate("a kis macska gyorsan szalad haza".split())]
    src=tmp_path/"read.json"
    src.write_text(json.dumps(dict(source_audio=str(wav),sample_rate=1000,channels=1,
        duration_seconds=9,transcript_words=words,retake_groups=[
            dict(id="bad",suggested_cut=[[3.8,4.7]])])))
    out=tmp_path/"hidden.song"
    edl=auto_cut([src],out,manuscript=pdf,pickup_evidence={})
    assert not edl["pickups"] and not edl["tracks"][0]["cuts"]
    assert edl["suppressed_pickups"][0]["expected"]=="kutya"
    assert "kutya · 1. oldal" not in read_song(out)[1]
