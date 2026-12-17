"""Studio One 7 stores toolbar visibility in the song and pages in the user profile."""
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from .export import _publish


def arrangement_toolbar():
    # Only open the Arrangement macro panel. Let Studio One size the rest of the workspace.
    state = ET.Element("PerspectiveState")
    ET.SubElement(state, "PerspectiveFrameState", name="Song.AddInPanel", visible="1",
                  detached="0", windowID="{7BD5E71B-5622-49CB-BFB2-8DEEF47B257D}")
    return state


def export_macro_page(folder: Path):
    """Provide an importable page without changing Studio One's global preferences."""
    destination = folder / "Hangoskonyv.macropage"
    if destination.exists():
        return
    root = ET.Element("CommandBar.Root")
    page = ET.SubElement(root, "CommandBar.Page", revision="1", title="Hangoskönyv")
    groups = [
        ("Szünet a Loop hosszával", [
            ("− Rövidítés", "Delete Time in Loop"),
            ("+ Hosszabbítás", "Insert Silence in Loop"),
        ]),
        ("Javítás", [("Vissza", "Undo"), ("Újra", "Redo")]),
    ]
    for title, buttons in groups:
        group = ET.SubElement(page, "CommandBar.Group", revision="1", title=title)
        for label, command in buttons:
            ET.SubElement(group, "CommandBar.Button", {
                "type": "Button", "command.category": "Edit", "command.name": command, "title": label,
            })
    ET.indent(root)
    with TemporaryDirectory(dir=folder) as temp:
        staged = Path(temp) / destination.name
        with ZipFile(staged, "x", ZIP_DEFLATED) as archive:
            xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            archive.writestr("macropage.xml", b"\xef\xbb\xbf" + xml)
        try:
            _publish(staged, destination)
        except FileExistsError:
            # Another export in this directory already installed the page.
            pass
