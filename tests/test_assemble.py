import json
import shutil
import subprocess
from pathlib import Path

import pytest

from book_audio.assemble import assemble, concat_entry, ffmetadata
from book_audio.backend import FakeBackend
from book_audio.reader import read_book
from book_audio.render import render_chapter
from book_audio.settings import load_book


@pytest.fixture
def book(book_folder):
    return load_book(book_folder / "book.toml")


@pytest.fixture
def chapters(book):
    return read_book(book.source, book.chapter_heading)


def _render_all(book, chapters):
    for c in chapters:
        render_chapter(book, c, FakeBackend(), book.voice)


def test_ffmetadata_arithmetic():
    text = ffmetadata("T", "A", [("Chapter 1 — One", 542.301), ("Chapter 2 — Two", 555.147)])
    assert text.startswith(";FFMETADATA1\n")
    assert "title=T\n" in text and "artist=A\n" in text and "album=T\n" in text and "genre=Audiobook" in text
    assert "[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=542301\ntitle=Chapter 1 — One" in text
    assert "[CHAPTER]\nTIMEBASE=1/1000\nSTART=542301\nEND=1097448\ntitle=Chapter 2 — Two" in text


def test_ffmetadata_escapes_special_characters():
    text = ffmetadata("A=B;C", "X#Y", [("Ch\\apter", 1.0)])
    assert "title=A\\=B\\;C" in text and "artist=X\\#Y" in text and "title=Ch\\\\apter" in text


def test_assemble_builds_m4b_with_chapters(book, chapters):
    _render_all(book, chapters)
    m4b = assemble(book, chapters)
    assert m4b.suffix == ".m4b" and m4b.exists() and m4b.parent == book.folder / "audio"
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-of", "json", str(m4b)], capture_output=True, text=True)
    chapters_json = json.loads(probe.stdout)["chapters"]
    assert len(chapters_json) == 2
    assert chapters_json[0]["tags"]["title"] == "Chapter 1 — The Quiet Year at Harrow Mill"
    assert chapters_json[1]["tags"]["title"] == "Chapter 11"
    report = (book.folder / "audio" / "REPORT.md").read_text()
    assert "Total" in report and "Chapter 1" in report and m4b.name in report


def test_assemble_missing_chapter_raises(book, chapters):
    render_chapter(book, chapters[0], FakeBackend(), book.voice)
    with pytest.raises(FileNotFoundError):
        assemble(book, chapters)


def test_missing_cover_warns_but_builds(book_folder, chapters):
    p = book_folder / "book.toml"
    p.write_text(p.read_text().replace('source = "mini_book.md"', 'source = "mini_book.md"\ncover = "plates/none.png"'))
    book = load_book(p)
    _render_all(book, chapters)
    m4b = assemble(book, chapters)
    assert m4b.exists()
    assert "WARNING: cover" in (book.folder / "audio" / "REPORT.md").read_text()


def test_title_with_slash_and_colon_is_safe(book_folder, chapters):
    p = book_folder / "book.toml"
    p.write_text(p.read_text().replace('title = "Mini Book"', 'title = "Mini: Book/Two"'))
    book = load_book(p)
    _render_all(book, chapters)
    m4b = assemble(book, chapters)
    assert m4b.name == "Mini- Book-Two.m4b"


@pytest.mark.parametrize("name", ["cover.png", "cover.jpg"])
def test_cover_is_attached_picture(book_folder, chapters, name):
    cover = book_folder / name
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=navy:s=64x64:d=1", "-frames:v", "1", str(cover)], check=True)
    p = book_folder / "book.toml"
    p.write_text(p.read_text().replace('source = "mini_book.md"', f'source = "mini_book.md"\ncover = "{name}"'))
    book = load_book(p)
    _render_all(book, chapters)
    m4b = assemble(book, chapters)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(m4b)], capture_output=True, text=True)
    streams = json.loads(probe.stdout)["streams"]
    video = [s for s in streams if s["codec_type"] == "video"]
    assert len(video) == 1 and video[0]["disposition"]["attached_pic"] == 1
    assert "WARNING: cover" not in (book.folder / "audio" / "REPORT.md").read_text()


def test_assemble_with_a_relative_book_path(book_folder, monkeypatch):
    """ffmpeg resolves the entries of a concat list against the list's own folder, not the shell's."""
    monkeypatch.chdir(book_folder.parent)
    book = load_book(Path(book_folder.name) / "book.toml")
    assert not book.folder.is_absolute()
    chapters = read_book(book.source, book.chapter_heading)
    _render_all(book, chapters)
    m4b = assemble(book, chapters)
    assert m4b.exists() and (book.folder / "audio" / "REPORT.md").exists()


def test_assemble_in_a_folder_with_an_apostrophe(tmp_path):
    folder = tmp_path / "Someone's books"
    shutil.copytree(Path(__file__).parent / "fixtures", folder)
    book = load_book(folder / "book.toml")
    chapters = read_book(book.source, book.chapter_heading)
    _render_all(book, chapters)
    assert assemble(book, chapters).exists()


@pytest.mark.parametrize("name", ["line\nbreak", "carriage\rreturn", "Someone's\nbooks"])
def test_assemble_in_a_folder_whose_name_holds_a_line_break(tmp_path, name):
    """The Finder does not make such a name; a script or a terminal can. The concat list is read line by line."""
    folder = tmp_path / name
    shutil.copytree(Path(__file__).parent / "fixtures", folder)
    book = load_book(folder / "book.toml")
    chapters = read_book(book.source, book.chapter_heading)
    _render_all(book, chapters)
    assert assemble(book, chapters).exists()
    listed = (folder / ".book-audio" / "aac" / "chapters.ffconcat").read_text(encoding="utf-8")
    assert "/" not in listed and name not in listed  # the folders above the list never enter it


def test_concat_entry_is_the_name_of_the_part_and_escapes_quotes():
    assert concat_entry("01_the-beginning.m4a") == "file '01_the-beginning.m4a'\n"
    assert concat_entry("it's.m4a") == "file 'it'\\''s.m4a'\n"


# Names a book's folder can have, and that ffmpeg could read as something other than a file name: as an address
# ('#' starts a fragment, '?' a query, '%' an escape), or line by line (a line break in the concat list). The cases
# that already worked stay here, so that the next change to a path is tried against all of them.
HARD_FOLDER_NAMES = [
    "Livres #2",
    "ques?tion",
    "pct 100%",
    "Someone's books",
    "a b  c",
    "Patricia's livre été",
    "日本語 $HOME",
    'quote"double',
    "back\\slash",
    "saut\nde ligne",
]
# All of them in one path, one folder each.
ALL_HARD_NAMES = "/".join(HARD_FOLDER_NAMES)


@pytest.mark.parametrize("name", [*HARD_FOLDER_NAMES, ALL_HARD_NAMES], ids=[*map(repr, HARD_FOLDER_NAMES), "all-in-one-path"])
def test_assemble_in_a_folder_with_a_hard_name(tmp_path, name):
    folder = tmp_path / name
    shutil.copytree(Path(__file__).parent / "fixtures", folder)
    book = load_book(folder / "book.toml")
    chapters = read_book(book.source, book.chapter_heading)
    _render_all(book, chapters)
    m4b = assemble(book, chapters)
    assert m4b == folder / "audio" / "Mini Book.m4b" and m4b.exists()
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-of", "json", str(m4b)], capture_output=True, text=True)
    assert len(json.loads(probe.stdout)["chapters"]) == 2


@pytest.mark.parametrize("above", ["", ALL_HARD_NAMES], ids=["plain-folder", "all-in-one-path"])
def test_all_for_a_book_laid_out_as_the_app_lays_it_out(tmp_path, capsys, above):
    """The app turns `Mon livre #1.md` into `Mon livre #1.audiobook/book.toml`, whose source is `../Mon livre #1.md`,
    and runs `all` with the absolute path. The whole book is rendered before the assembly: a failure there is late."""
    from book_audio.cli import main

    shelf = tmp_path / above if above else tmp_path
    shelf.mkdir(parents=True, exist_ok=True)
    fixtures = Path(__file__).parent / "fixtures"
    shutil.copy2(fixtures / "mini_book.md", shelf / "Mon livre #1.md")
    workspace = shelf / "Mon livre #1.audiobook"
    workspace.mkdir()
    settings = (fixtures / "book.toml").read_text(encoding="utf-8")
    assert 'source = "mini_book.md"' in settings
    (workspace / "book.toml").write_text(settings.replace('source = "mini_book.md"', 'source = "../Mon livre #1.md"'), encoding="utf-8")
    assert main(["all", str(workspace / "book.toml")]) == 0
    assert capsys.readouterr().err == ""
    assert (workspace / "audio" / "Mini Book.m4b").exists()
