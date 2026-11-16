from pathlib import Path

import numpy as np
import pytest

import book_audio.backend as backend_mod
from book_audio.audio import SAMPLE_RATE, expected_seconds, read_wav, rms_db, silence, tone
from book_audio.backend import BackendError, FakeBackend, MlxBackend, ensure_reference, make_backend
from book_audio.reader import read_book
from book_audio.settings import MODEL_IDS, SettingsError, Voice, load_book


def test_fake_backend_durations():
    b = FakeBackend()
    assert abs(len(b.generate("x" * 140)) / SAMPLE_RATE - 10.0) < 0.01
    assert rms_db(b.generate("[[silent]] " + "x" * 140)) == float("-inf")
    assert abs(len(b.generate("[[long]] " + "x" * 140)) / SAMPLE_RATE - 30.0) < 0.01
    with pytest.raises(BackendError):
        b.generate("[[crash]] boom")


def test_make_backend_fake_from_env(monkeypatch):
    monkeypatch.setenv("BOOK_AUDIO_BACKEND", "fake")
    v = Voice(model="customvoice", model_id=MODEL_IDS["customvoice"], voice="Ryan", instruct="warm")
    assert isinstance(make_backend(v, "English"), FakeBackend)


class _StubModel:
    def __init__(self, speakers=("ryan", "aiden")):
        self._speakers = list(speakers)
        self.calls = []

    def get_supported_speakers(self):
        return self._speakers

    def generate(self, **kwargs):
        self.calls.append(kwargs)

        class R:
            audio = np.zeros(SAMPLE_RATE // 2, dtype=np.float32)
            sample_rate = SAMPLE_RATE

        yield R()
        yield R()


def test_mlx_backend_rejects_unknown_speaker(monkeypatch):
    monkeypatch.setattr(backend_mod, "_load_model", lambda model_id: _StubModel())
    with pytest.raises(SettingsError):
        MlxBackend(MODEL_IDS["customvoice"], "English", "Nobody", "warm", None, None)


def test_mlx_backend_accepts_speaker_case_insensitive_and_concats(monkeypatch):
    stub = _StubModel()
    monkeypatch.setattr(backend_mod, "_load_model", lambda model_id: stub)
    b = MlxBackend(MODEL_IDS["customvoice"], "English", "Ryan", "warm", None, None)
    audio = b.generate("Hello there.")
    assert len(audio) == SAMPLE_RATE and audio.dtype == np.float32
    assert stub.calls[0]["text"] == "Hello there." and stub.calls[0]["voice"] == "Ryan"


def test_mlx_backend_wraps_load_errors(monkeypatch):
    def boom(model_id):
        raise RuntimeError("no model")

    monkeypatch.setattr(backend_mod, "_load_model", boom)
    with pytest.raises(BackendError):
        MlxBackend(MODEL_IDS["base"], "English", None, None, Path("x.wav"), "x")


def test_ensure_reference_designs_once(book_folder):
    p = book_folder / "book.toml"
    p.write_text(
        p.read_text().replace('model = "customvoice"\nvoice = "Ryan"\ninstruct = "warm"', 'model = "voicedesign"\ninstruct = "warm narrator"', 1)
    )
    book = load_book(p)
    assert book.voice.model == "voicedesign"
    chapters = read_book(book.source, book.chapter_heading)
    calls = []

    def factory(voice, language):
        calls.append(voice)
        return FakeBackend()

    v1 = ensure_reference(book, chapters, factory)
    v2 = ensure_reference(book, chapters, factory)
    assert v1.model == "base" and v1.model_id == MODEL_IDS["base"]
    assert v1.ref_audio == book.folder / "voice" / "narrator.wav" and v1.ref_audio.exists()
    ref = (book.folder / "voice" / "reference.txt").read_text()
    assert ref and len(ref) <= 250 and v1.ref_text == ref
    assert v1 == v2 and len(calls) == 1 and calls[0].model == "voicedesign"


def test_a_reference_text_saved_again_with_a_byte_order_mark_is_read_without_it(book_folder):
    """voice/reference.txt is written by the tool, and can be opened and saved again by hand."""
    p = book_folder / "book.toml"
    p.write_text(
        p.read_text().replace('model = "customvoice"\nvoice = "Ryan"\ninstruct = "warm"', 'model = "voicedesign"\ninstruct = "warm narrator"', 1)
    )
    book = load_book(p)
    (book.folder / "voice").mkdir()
    (book.folder / "voice" / "reference.txt").write_bytes("\ufeffThe words of the reference.".encode("utf-8"))
    voice = ensure_reference(book, read_book(book.source, book.chapter_heading), lambda v, l: FakeBackend())
    assert voice.ref_text == "The words of the reference."


def test_ensure_reference_passthrough(book_folder):
    book = load_book(book_folder / "book.toml")
    assert ensure_reference(book, [], lambda v, l: FakeBackend()) == book.voice


def _voicedesign_book(book_folder):
    p = book_folder / "book.toml"
    p.write_text(p.read_text().replace('model = "customvoice"\nvoice = "Ryan"\ninstruct = "warm"', 'model = "voicedesign"\ninstruct = "warm narrator"', 1))
    book = load_book(p)
    return book, read_book(book.source, book.chapter_heading)


def test_reference_text_prefers_prose(book_folder):
    book, chapters = _voicedesign_book(book_folder)
    ensure_reference(book, chapters, lambda v, l: FakeBackend())
    ref = (book.folder / "voice" / "reference.txt").read_text()
    assert not ref.startswith("Chapter 1.")  # the spoken title is not prose
    assert "Day 1." not in ref and "Harrow Mill." not in ref  # ledger lines and short fragments skipped
    assert "The stream had frozen overnight." in ref and len(ref) <= 250


def test_reference_is_validated_and_retried(book_folder):
    book, chapters = _voicedesign_book(book_folder)
    calls = []

    class FlakyBackend:
        def generate(self, text):
            calls.append(text)
            return silence(2.0) if len(calls) == 1 else tone(expected_seconds(text))

    ensure_reference(book, chapters, lambda v, l: FlakyBackend())
    wav = read_wav(book.folder / "voice" / "narrator.wav")
    assert len(calls) == 2 and rms_db(wav) > -50.0


def test_reference_all_silent_is_backend_error(book_folder):
    book, chapters = _voicedesign_book(book_folder)

    class SilentBackend:
        def generate(self, text):
            return silence(2.0)

    with pytest.raises(BackendError):
        ensure_reference(book, chapters, lambda v, l: SilentBackend())
    assert not (book.folder / "voice" / "narrator.wav").exists()


def test_mlx_backend_checks_a_default_preset_voice_before_loading_anything(monkeypatch):
    loads = []
    monkeypatch.setattr(backend_mod, "_load_model", lambda model_id: loads.append(model_id) or _StubModel())
    with pytest.raises(SettingsError, match="unknown preset speaker 'Nobody'; supported: aiden, dylan, eric, ono_anna, ryan, serena, sohee, uncle_fu, vivian"):
        MlxBackend(MODEL_IDS["customvoice"], "English", "Nobody", "warm", None, None)
    assert loads == []  # no load, so no download of 4.5 GB for a typing mistake


def test_mlx_backend_leaves_a_model_of_your_own_to_its_own_list(monkeypatch):
    loads = []
    stub = _StubModel(speakers=("zed",))
    monkeypatch.setattr(backend_mod, "_load_model", lambda model_id: loads.append(model_id) or stub)
    MlxBackend("someone/other-voices", "English", "Zed", None, None, None)  # unknown to us, known to that model
    assert loads == ["someone/other-voices"]
    with pytest.raises(SettingsError, match="supported: zed"):
        MlxBackend("someone/other-voices", "English", "Ryan", None, None, None)  # known to us, unknown to that model
    assert len(loads) == 2


@pytest.mark.parametrize("given", ["-take.wav", "take:1.wav", "my:book/me.wav"])
def test_the_speech_library_gets_the_whole_path_of_the_recording(monkeypatch, tmp_path, given):
    """The speech library hands an M4A (and every format it does not read itself) to ffprobe and ffmpeg, path as given:
    relative, `-take.m4a` would be an option and `my:book/` a protocol. The clips are keyed on the recording's bytes,
    not on its path, so this changes no clip already rendered."""
    stub = _StubModel(speakers=())
    monkeypatch.setattr(backend_mod, "_load_model", lambda model_id: stub)
    monkeypatch.chdir(tmp_path)
    MlxBackend(MODEL_IDS["base"], "English", None, None, Path(given), "The exact words.").generate("Hello there.")
    assert stub.calls[0]["ref_audio"] == str(tmp_path / given)
