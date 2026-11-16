"""The example a newcomer runs first: two short fables, a preset voice, nothing else to prepare."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from book_audio.cli import main
from book_audio.reader import read_book
from book_audio.settings import load_book

EXAMPLE = Path(__file__).parent.parent / "examples" / "two-fables"

# What a run of book-audio writes next to book.toml, plus the Finder's own file. The README has a newcomer run
# the example in place: these tests look at the example itself, whether or not that run has happened.
LEFT_BY_A_RUN = ("audio", ".book-audio", "voice", "casting", ".DS_Store")


def own_files(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir() if p.name not in LEFT_BY_A_RUN)


def everything_in(folder: Path) -> set[str]:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*")}


@pytest.fixture
def example(tmp_path: Path) -> Path:
    """A copy of the example as it is published: rendering writes next to book.toml, and the repository is left alone."""
    folder = tmp_path / "two-fables"
    shutil.copytree(EXAMPLE, folder, ignore=shutil.ignore_patterns(*LEFT_BY_A_RUN))
    return folder


def test_example_is_two_files_and_needs_no_reference_recording():
    assert own_files(EXAMPLE) == ["book.toml", "fables.md"]
    book = load_book(EXAMPLE / "book.toml")
    assert book.voice.model == "customvoice" and book.voice.voice == "ryan"
    assert book.voice.ref_audio is None and book.voice.ref_text is None and book.cover is None
    assert book.language == "English" and book.source == EXAMPLE / "fables.md"


def test_example_reads_as_two_short_chapters():
    book = load_book(EXAMPLE / "book.toml")
    chapters = read_book(book.source, book.chapter_heading)
    assert [(c.number, c.title) for c in chapters] == [(1, "The North Wind and the Sun"), (2, "The Crow and the Pitcher")]
    for chapter in chapters:
        sentences = [u.text for u in chapter.units if u.kind == "sentence"]
        assert sentences[0] == f"Chapter {chapter.number}. {chapter.title}."
        words = sum(len(s.split()) for s in sentences[1:])
        assert 80 <= words <= 130  # about a hundred words: a first run stays short
    spoken = " ".join(u.text for c in chapters for u in c.units)
    assert "title page" not in spoken  # what is above the first chapter heading is not read
    assert spoken.endswith("The end.")


def test_example_renders_to_a_two_chapter_audiobook_with_the_fake_backend(example, capsys):
    assert own_files(example) == ["book.toml", "fables.md"] and not (example / "audio").exists()  # the copy starts clean
    before = everything_in(EXAMPLE)
    assert main(["all", str(example / "book.toml")]) == 0
    out = capsys.readouterr()
    assert out.err == "" and "WARNING" not in out.out
    chapters_dir = example / "audio" / "chapters"
    for slug in ("01_the-north-wind-and-the-sun", "02_the-crow-and-the-pitcher"):
        for suffix in (".wav", ".mp3", ".md"):
            assert (chapters_dir / f"{slug}{suffix}").exists()
    assert len(list(chapters_dir.glob("*.wav"))) == 2
    m4b = example / "audio" / "Two Fables.m4b"
    assert out.out.strip().splitlines()[-1] == str(m4b) and m4b.exists()
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-of", "json", str(m4b)], capture_output=True, text=True)
    titles = [c["tags"]["title"] for c in json.loads(probe.stdout)["chapters"]]
    assert titles == ["Chapter 1 — The North Wind and the Sun", "Chapter 2 — The Crow and the Pitcher"]
    assert "WARNING" not in (example / "audio" / "REPORT.md").read_text(encoding="utf-8")
    assert everything_in(EXAMPLE) == before  # rendering the copy wrote nothing in the example of the repository


def test_the_example_tests_pass_in_a_clone_where_the_example_was_run(tmp_path):
    """The README has a newcomer run the example in place, in the clone. A developer who then runs the tests
    in that same clone must not see them fail because of the audiobook that run left next to book.toml."""
    root = Path(__file__).parent.parent
    clone = tmp_path / "clone"
    shutil.copytree(root / "tests", clone / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    (clone / "examples" / "two-fables").mkdir(parents=True)
    for name in ("book.toml", "fables.md"):
        shutil.copy2(EXAMPLE / name, clone / "examples" / "two-fables" / name)
    assert main(["all", str(clone / "examples" / "two-fables" / "book.toml")]) == 0  # the command of the README
    assert (clone / "examples" / "two-fables" / "audio" / "Two Fables.m4b").exists()
    inner = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--basetemp={tmp_path / 'inner'}",
         "-k", "not where_the_example_was_run", str(clone / "tests" / "test_example.py")],
        capture_output=True, text=True, cwd=clone,
    )  # fmt: skip
    assert inner.returncode == 0, inner.stdout[-1500:]
