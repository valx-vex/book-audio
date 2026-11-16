from pathlib import Path

import pytest

from book_audio.audio import SAMPLE_RATE, read_wav
from book_audio.backend import BackendError, FakeBackend
from book_audio.reader import Chapter, Unit, read_book
from book_audio.render import cache_key, render_chapter, render_sentence, render_text, render_units
from book_audio.settings import MODEL_IDS, Voice, load_book


@pytest.fixture
def book(book_folder):
    return load_book(book_folder / "book.toml")


@pytest.fixture
def chapters(book):
    return read_book(book.source, book.chapter_heading)


def _voice(**kw):
    base = dict(model="customvoice", model_id=MODEL_IDS["customvoice"], voice="Ryan", instruct="warm")
    base.update(kw)
    return Voice(**base)


def test_cache_key_changes_with_voice_and_text(tmp_path):
    k = cache_key("hello", "English", _voice())
    assert k == cache_key("hello", "English", _voice()) and len(k) == 64
    assert k != cache_key("hello!", "English", _voice())
    assert k != cache_key("hello", "French", _voice())
    assert k != cache_key("hello", "English", _voice(voice="Aiden"))
    assert k != cache_key("hello", "English", _voice(instruct="cold"))
    ref = tmp_path / "ref.wav"
    ref.write_bytes(b"abc")
    k_ref = cache_key("hello", "English", _voice(model="base", voice=None, ref_audio=ref, ref_text="abc"))
    ref.write_bytes(b"abcd")
    assert k_ref != cache_key("hello", "English", _voice(model="base", voice=None, ref_audio=ref, ref_text="abc"))


def test_render_sentence_retries_then_warns(tmp_path):
    r = render_sentence("[[silent]] " + "x" * 50, FakeBackend(), tmp_path, "k")
    assert r.attempts == 3 and r.warning == "silent" and r.path.exists() and r.cached is False


def test_render_sentence_uses_cache(tmp_path):
    first = render_sentence("x" * 50, FakeBackend(), tmp_path, "k2")
    second = render_sentence("x" * 50, FakeBackend(), tmp_path, "k2")
    assert first.cached is False and first.attempts == 1
    assert second.cached is True and second.attempts == 0 and second.path == first.path


def test_render_chapter_files_and_report(book, chapters):
    rep = render_chapter(book, chapters[0], FakeBackend(), book.voice)
    base = book.folder / "audio" / "chapters" / "01_the-quiet-year-at-harrow-mill"
    assert base.with_suffix(".wav").exists() and base.with_suffix(".mp3").exists() and base.with_suffix(".md").exists()
    md = rep.to_markdown()
    assert "WARNING" not in md and rep.sentences == len([u for u in chapters[0].units if u.kind == "sentence"])
    assert rep.warnings == [] and rep.retries == 0 and rep.duration > 0


def test_pauses_add_up(book):
    units = [Unit("sentence", "x" * 140), Unit("paragraph_break"), Unit("sentence", "y" * 140)]
    audio, results = render_units(units, book, FakeBackend(), book.voice, False)
    assert abs(len(audio) / SAMPLE_RATE - (10.0 + 0.45 + 10.0)) < 0.15
    assert len(results) == 2


def test_section_pause(book):
    units = [Unit("sentence", "x" * 140), Unit("section_break"), Unit("sentence", "y" * 140)]
    audio, _ = render_units(units, book, FakeBackend(), book.voice, False)
    assert abs(len(audio) / SAMPLE_RATE - (10.0 + 1.0 + 10.0)) < 0.15


def test_crash_mid_chapter_keeps_cache(book):
    chapter = Chapter(7, "Crash", [Unit("sentence", "a" * 40), Unit("sentence", "b" * 40), Unit("sentence", "[[crash]] c"), Unit("sentence", "d" * 40)])
    with pytest.raises(BackendError):
        render_chapter(book, chapter, FakeBackend(), book.voice)
    assert not list((book.folder / "audio" / "chapters").glob("*.wav")) if (book.folder / "audio" / "chapters").exists() else True
    assert len(list((book.folder / ".book-audio" / "cache").glob("*.wav"))) == 2


def test_force_rerenders(book, chapters):
    first = render_chapter(book, chapters[1], FakeBackend(), book.voice)
    second = render_chapter(book, chapters[1], FakeBackend(), book.voice)
    third = render_chapter(book, chapters[1], FakeBackend(), book.voice, force=True)
    assert first.cache_hits == 0 and second.cache_hits == second.sentences and third.cache_hits == 0


def test_render_text_casting(book, tmp_path):
    d = render_text(book, "One sentence here. Two sentences here.", FakeBackend(), book.voice, tmp_path / "c.wav")
    assert (tmp_path / "c.wav").exists() and d > 0
    assert abs(len(read_wav(tmp_path / "c.wav")) / SAMPLE_RATE - d) < 0.01


def test_warning_survives_cache_hit(tmp_path):
    first = render_sentence("[[silent]] " + "x" * 50, FakeBackend(), tmp_path, "kw")
    second = render_sentence("[[silent]] " + "x" * 50, FakeBackend(), tmp_path, "kw")
    assert first.warning == "silent" and second.cached is True and second.warning == "silent"


def test_force_clears_warning_sidecar(book):
    chapter = Chapter(3, "Warn", [Unit("sentence", "[[silent]] " + "a" * 50)])
    render_chapter(book, chapter, FakeBackend(), book.voice)
    cache = book.folder / ".book-audio" / "cache"
    assert list(cache.glob("*.warning"))
    rep = render_chapter(book, chapter, FakeBackend(), book.voice)
    assert rep.warnings and rep.cache_hits == 1

    class GoodBackend(FakeBackend):
        def generate(self, text):
            return super().generate(text.replace("[[silent]]", ""))

    rep2 = render_chapter(book, chapter, GoodBackend(), book.voice, force=True)
    assert rep2.warnings == [] and not list(cache.glob("*.warning"))


def test_crash_then_rerun_reuses_cache(book):
    chapter = Chapter(8, "Crash twice", [Unit("sentence", "a" * 40), Unit("sentence", "b" * 40), Unit("sentence", "[[crash]] c"), Unit("sentence", "d" * 40)])
    with pytest.raises(BackendError):
        render_chapter(book, chapter, FakeBackend(), book.voice)
    fixed = Chapter(8, "Crash twice", [Unit("sentence", "a" * 40), Unit("sentence", "b" * 40), Unit("sentence", "c" * 40), Unit("sentence", "d" * 40)])
    rep = render_chapter(book, fixed, FakeBackend(), book.voice)
    assert rep.cache_hits == 2 and rep.sentences == 4


def test_render_text_never_reuses_cache(book, tmp_path):
    calls = []

    class CountingBackend(FakeBackend):
        def generate(self, text):
            calls.append(text)
            return super().generate(text)

    render_text(book, "An audition sentence here.", CountingBackend(), book.voice, tmp_path / "a.wav")
    render_text(book, "An audition sentence here.", CountingBackend(), book.voice, tmp_path / "b.wav")
    assert len(calls) == 2  # a casting take is always a fresh generation, never a cache hit
