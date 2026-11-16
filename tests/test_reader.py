from pathlib import Path

import pytest

from book_audio.reader import Chapter, Unit, clean_inline, read_book, slugify, split_sentences


def all_sentence_texts(chapter: Chapter) -> list[str]:
    return [u.text for u in chapter.units if u.kind == "sentence"]


@pytest.fixture
def chapters(book_folder):
    return read_book(book_folder / "mini_book.md", "# Chapter ")


def test_a_book_that_starts_with_a_byte_order_mark_keeps_its_chapter_1(tmp_path):
    """Some editors save UTF-8 with a byte order mark. It sat before "# Chapter 1", so the first heading was not
    seen and chapter 1 was dropped, with no message. The app read both chapters."""
    book = tmp_path / "book.md"
    book.write_bytes("\ufeff# Chapter 1 — One\n\nThe first.\n\n# Chapter 2 — Two\n\nThe second.\n".encode("utf-8"))
    chapters = read_book(book, "# Chapter ")
    assert [(c.number, c.title) for c in chapters] == [(1, "One"), (2, "Two")]
    assert all("\ufeff" not in unit.text for c in chapters for unit in c.units)


def test_chapters_and_titles(chapters):
    assert [(c.number, c.title) for c in chapters] == [(1, "The Quiet Year at Harrow Mill"), (11, "")]


def test_title_page_not_read(chapters):
    joined = " ".join(all_sentence_texts(chapters[0]))
    assert "fixture author" not in joined and "must not be read" not in joined


def test_chapter_one_units(chapters):
    units = chapters[0].units
    assert units[0] == Unit("sentence", "Chapter 1. The Quiet Year at Harrow Mill.")
    assert units[1].kind == "paragraph_break"
    assert units[2].kind == "section_break"  # byline, image and caption dropped; `---` after the caption
    assert units[3] in (Unit("sentence", "Harrow Mill. Year 1902."), Unit("sentence", "Harrow Mill."))
    texts = all_sentence_texts(chapters[0])
    assert "Day 1. The wheel turns." in texts or ("Day 1." in texts and "The wheel turns." in texts)  # code block lines are read
    assert '"Quoted line."' in texts  # blockquote read, * stripped
    assert "Dr. Pell came up on foot, which was good of him… and then the thaw began!" in texts
    assert "Was it over?" in texts
    assert "…" not in texts and "" not in texts  # punctuation-only line dropped
    assert "Written by the author" not in " ".join(texts)
    assert "Plate 1" not in " ".join(texts)


def test_empty_title_chapter(chapters):
    assert chapters[1].units[0] == Unit("sentence", "Chapter 11.")
    assert slugify(11, "") == "11_chapter-11"
    assert slugify(1, "The Quiet Year at Harrow Mill") == "01_the-quiet-year-at-harrow-mill"


def test_end_and_coda(chapters):
    texts = all_sentence_texts(chapters[1])
    assert "The end." in texts
    assert "not read" not in " ".join(texts)  # coda caption dropped
    assert any("And the wheel went KLAKKAKLAKKAKLAKKA" in t for t in texts)  # epigraph read after a section break, capitals and all
    assert not any("🌾" in t for t in texts)
    idx = chapters[1].units.index(Unit("sentence", "The end."))
    kinds_after = [u.kind for u in chapters[1].units[idx + 1 :]]
    assert "section_break" in kinds_after


def test_line_endings_and_nbsp(tmp_path):
    p = tmp_path / "b.md"
    p.write_text("# Chapter 1 — A\r\n\r\nHello world.\r\n", encoding="utf-8")
    assert all_sentence_texts(read_book(p, "# Chapter ")[0])[-1] == "Hello world."


def test_clean_inline():
    assert clean_inline('**bold** *it* _u_ `code` [link](http://x) « q »') == 'bold it u code link "q"'


def test_split_sentences_basic():
    assert split_sentences('He said "Stop." Then he left! Really? Yes.') == ['He said "Stop."', "Then he left!", "Really?", "Yes."]
    assert split_sentences("No terminator here") == ["No terminator here"]


def test_split_sentences_resplits_long():
    long = ("word " * 70).strip() + ", " + ("word " * 70).strip() + "."
    parts = split_sentences(long)
    assert len(parts) == 2 and all(len(p) <= 400 for p in parts)
    assert parts[0].endswith(",") and parts[1].endswith(".")


def test_split_sentences_resplits_long_without_commas():
    long = ("word " * 180).strip() + "."
    parts = split_sentences(long)
    assert len(parts) >= 3 and all(len(p) <= 400 for p in parts) and " ".join(parts) == long


def test_dots_leaders_collapse():
    assert clean_inline("UFO sightings ...................... 0") == "UFO sightings 0"
    assert clean_inline("Wait... what") == "Wait... what"  # three dots stay (an ellipsis)


# The heading forms that this engine and the Narrateur app both accept, and the two they both refuse.
# The same list is in the tests of the app: a form is never opened on one side only.
SHARED_HEADINGS = [
    ("# Chapter 1 — Title", 1, "Title"),
    ("# Chapter 1 - Title", 1, "Title"),
    ("# Chapter 1: Title", 1, "Title"),
    ("# Chapter 1. Title", 1, "Title"),
    ("# Chapter 11", 11, ""),
]


@pytest.mark.parametrize("heading, number, title", SHARED_HEADINGS)
def test_heading_forms_shared_with_the_app(tmp_path, heading, number, title):
    p = tmp_path / "b.md"
    p.write_text(f"{heading}\n\nHello world.\n", encoding="utf-8")
    chapters = read_book(p, "# Chapter ")
    assert [(c.number, c.title) for c in chapters] == [(number, title)]
    assert chapters[0].units[0] == Unit("sentence", f"Chapter {number}. {title}." if title else f"Chapter {number}.")
    assert all_sentence_texts(chapters[0])[-1] == "Hello world."


def test_shared_with_the_app_a_chapter_0_and_a_book_that_mixes_the_forms(tmp_path):
    p = tmp_path / "b.md"
    p.write_text("# Chapter 0 — Prologue\n\nBefore.\n\n# Chapter 1\n\nAfter.\n", encoding="utf-8")
    assert [(c.number, c.title) for c in read_book(p, "# Chapter ")] == [(0, "Prologue"), (1, "")]
    assert slugify(0, "Prologue") == "00_prologue"
    p.write_text("# A book\n\n# Chapter 1: One\ntext\n# Chapter 2. Two\ntext\n# Chapter 3 – Three\ntext\n# Chapter 4\ntext\n", encoding="utf-8")
    assert [c.title for c in read_book(p, "# Chapter ")] == ["One", "Two", "Three", ""]


# A full stop separates the number from the title only when a space follows it, or nothing at all:
# "1.5" is not chapter 1 with the title "5". The same vectors are in the tests of the app.
FULL_STOP_READ = [
    ("# Chapter 1. Title", 1, "Title"),
    ("# Chapter 1.", 1, ""),
    ("# Chapter 1 . Title", 1, "Title"),
    ("# Chapter 2.  Two words", 2, "Two words"),
    ("# Chapter 1:Title", 1, "Title"),
    ("# Chapter 1 -Title", 1, "Title"),
    ("# Chapter 3 -. Title", 3, "Title"),
]
FULL_STOP_REFUSED = ["# Chapter 1.5 Title", "# Chapter 1.5", "# Chapter 1.5. Title", "# Chapter 1.Title", "# Chapter 1.- Title", "# Chapter 1..."]


@pytest.mark.parametrize("heading, number, title", FULL_STOP_READ)
def test_a_full_stop_separates_before_a_space_or_at_the_end(tmp_path, heading, number, title):
    p = tmp_path / "b.md"
    p.write_text(heading + "\n", encoding="utf-8")
    assert [(c.number, c.title) for c in read_book(p, "# Chapter ")] == [(number, title)]


@pytest.mark.parametrize("heading", FULL_STOP_REFUSED)
def test_a_full_stop_inside_a_number_or_a_word_does_not_separate(tmp_path, heading):
    p = tmp_path / "b.md"
    p.write_text(f"{heading}\n\nText.\n", encoding="utf-8")
    with pytest.raises(ValueError) as error:
        read_book(p, "# Chapter ")
    assert str(error.value).startswith(f"cannot read chapter heading {heading!r}: ")


# The number of a chapter is written with the digits 0 to 9. Other digits are refused, as in the app:
# Arabic-Indic, full-width, Devanagari, alone or mixed with the usual ones.
OTHER_DIGITS = ["# Chapter ٣", "# Chapter ３ — Title", "# Chapter १: Title", "# Chapter 1٣", "# Chapter ٣. Title"]


@pytest.mark.parametrize("heading", OTHER_DIGITS)
def test_a_chapter_number_in_other_digits_is_refused(tmp_path, heading):
    p = tmp_path / "b.md"
    p.write_text(f"{heading}\n\nText.\n", encoding="utf-8")
    with pytest.raises(ValueError) as error:
        read_book(p, "# Chapter ")
    assert str(error.value).startswith(f"cannot read chapter heading {heading!r}: ")


@pytest.mark.parametrize("second", ["# Chapter 1", "# Chapter 1 — Another title", "# Chapter 01: Again"])
def test_two_headings_with_the_same_number_are_refused(tmp_path, second):
    """The second chapter used to overwrite the first one on the disk, and the audiobook held the second twice."""
    p = tmp_path / "my book.md"
    p.write_text(f"# Chapter 1\n\nThe first chapter has a long first paragraph.\n\n{second}\n\nShort.\n", encoding="utf-8")
    with pytest.raises(ValueError) as error:
        read_book(p, "# Chapter ")
    assert str(error.value) == "chapter 1 appears twice in my book.md: each chapter needs its own number"


@pytest.mark.parametrize("heading", ["# Chapter Three", "# Chapter One — The Beginning", "# Chapter — The Beginning", "# Chapter 1 The Beginning"])
def test_a_heading_the_reader_cannot_number_is_refused_and_quoted(tmp_path, heading):
    p = tmp_path / "b.md"
    p.write_text(f"{heading}\n\nText.\n", encoding="utf-8")
    with pytest.raises(ValueError) as error:
        read_book(p, "# Chapter ")
    message = str(error.value)
    assert message.startswith(f"cannot read chapter heading {heading!r}: ")
    assert "'# Chapter 3 — Title'" in message and "\n" not in message
