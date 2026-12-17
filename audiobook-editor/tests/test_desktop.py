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
    monkeypatch.setattr("audiobook_editor.postcheck._recognize", lambda _: transcribe()["words"])
    args=SimpleNamespace(book=book,chapter=["1:0"],inputs=[audio],out=tmp_path/"test.song",pause_model=None)
    edl=run_job(args)
    assert edl["markers"][0][1]=="1. fejezet · 1. oldal"
    assert (tmp_path/"test.work"/"progress.txt").read_text().startswith("Studio One")
    assert len(list((tmp_path/"test.work").glob("*.json")))==1


def test_book_layout_and_media_references(tmp_path):
    import json
    from pathlib import Path
    from zipfile import ZipFile
    import pytest
    from audiobook_editor.cli import main
    from audiobook_editor.book_layout import media_name

    root = tmp_path / "Woman Down - Bukott nő"
    rx = root / "RX"
    rx.mkdir(parents=True)
    inputs = [rx / name for name in (
        "00_El%C5%91sz%C3%B3_BukottN%C5%91.wav", "01_elso_fejezet.wav",
        "02_Második fejezet.wav", "02_Masodik%20fejezet.wav")]
    for f in inputs:
        sf.write(f, .2*np.sin(np.arange(48000)*.05), 48000)
    before = [f.read_bytes() for f in inputs]
    assert media_name(Path("18_tizennyolcadik%20fejezet.wav"), 1) == "18_tizennyolcadik_fejezet.wav"
    assert media_name(Path("1.wav"), 0) == "01.wav"
    assert media_name(Path("%2E%2E%2FHang.mp3"), 3) == "03_hang.wav"
    folder = root / root.name
    out = folder / (root.name + ".song")
    model = Path(__file__).resolve().parents[2] / "models/Model-3/model.json"
    args = ["auto-cut", "--desktop", "--book-layout", *map(str, inputs),
            "--pause-model", str(model), "--out", str(out)]
    main(args)
    from audiobook_editor.book_layout import decision_file
    assert {f.name for f in folder.iterdir()} == {out.name, "Media", "Voicebook"}
    assert not (root / "Serpent Tongue").exists()
    assert (folder / "Voicebook/Fajlnevek.csv").is_file()
    assert decision_file(out).parent == folder / "Voicebook"
    data = json.loads(decision_file(out).read_text())
    refs = [Path(row["source_audio"]) for row in data["tracks"]]
    assert refs == [folder / "Media/00_eloszo_bukott_no.wav", inputs[1],
                    folder / "Media/02_masodik_fejezet.wav", folder / "Media/02_masodik_fejezet_02.wav"]
    from xml.etree import ElementTree as ET
    with ZipFile(out) as song:
        perspective = ET.fromstring(song.read("Workspace/perspective.xml"))
        panel = perspective.find("./PerspectiveFrameState[@name='Song.AddInPanel']")
        assert panel.get("visible") == "1"
        assert panel.get("windowID") == "{7BD5E71B-5622-49CB-BFB2-8DEEF47B257D}"
        xml = song.read("Song/mediapool.xml").decode()
        assert all("file://" + str(path) in xml for path in refs)
    assert [f.read_bytes() for f in inputs] == [f.read_bytes() for f in refs] == before
    with ZipFile(folder / "Voicebook/Hangoskonyv.macropage") as archive:
        page = ET.fromstring(archive.read("macropage.xml")).find("CommandBar.Page")
        assert page.get("title") == "Hangoskönyv"
        buttons = list(page.iter("CommandBar.Button"))
        assert [b.get("title") for b in buttons[4:]] == ["120%  (+24)", "100%  (-24)"]
        assert [(b.get("command.category"), b.get("command.name")) for b in buttons[:4]] == [
            ("Edit", "Delete Time in Loop"), ("Edit", "Insert Silence in Loop"),
            ("Edit", "Undo"), ("Edit", "Redo")]
    content = out.read_bytes()
    with pytest.raises(SystemExit):
        main(args)
    assert out.read_bytes() == content


def test_preserve_existing_macro_page(tmp_path):
    from audiobook_editor.macro_page import export_macro_page
    existing = tmp_path / "Hangoskonyv.macropage"
    existing.write_bytes(b"custom page")
    export_macro_page(tmp_path)
    assert existing.read_bytes() == b"custom page"

def test_clean_book_reuses_rx_and_keeps_transcript(tmp_path, monkeypatch):
    rx = tmp_path / "RX"
    rx.mkdir()
    audio = rx / "01.wav"
    sf.write(audio, np.ones(9000) * .1, 1000)
    text = tmp_path / "book.txt"
    text.write_text("a kis kutya gyorsan szalad haza")
    monkeypatch.setattr("audiobook_editor.app_job.transcribe", lambda *a, **k: dict(words=[
        dict(norm=w, text=w, start=i+1, end=i+1.5, probability=.98)
        for i,w in enumerate(text.read_text().split())]))
    folder = tmp_path / "Book"
    args = SimpleNamespace(book=text, chapter=[], inputs=[audio], out=folder / "Book.song",
                           book_layout=True, pause_model=None)
    run_job(args)
    assert {f.name for f in folder.iterdir()} == {"Book.song", "Voicebook"}
    work = folder / "Voicebook/Book.work"
    assert len(list(work.glob("*.json"))) == 1
    assert not (work / "progress.txt").exists()


def test_existing_nested_song_blocks_export(tmp_path):
    import pytest
    folder = tmp_path / "Book"
    nested = folder / "Edited"
    nested.mkdir(parents=True)
    (nested / "Final.song").write_bytes(b"manual")
    args = SimpleNamespace(inputs=[], out=folder / "Book.song", book_layout=True)
    with pytest.raises(FileExistsError):
        run_job(args)
    assert list(folder.iterdir()) == [nested]
