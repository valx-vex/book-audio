import os
import shutil
from pathlib import Path

import pytest

os.environ["BOOK_AUDIO_BACKEND"] = "fake"

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def book_folder(tmp_path: Path) -> Path:
    """Copy test fixtures into a temporary directory and return it."""
    for f in FIXTURES.iterdir():
        shutil.copy2(f, tmp_path / f.name)
    return tmp_path


NARRATOR = 'model = "customvoice"\nvoice = "Ryan"\ninstruct = "warm"'  # the [voice] lines of the fixture book.toml


@pytest.fixture
def narrator(book_folder: Path):
    """Replace the [voice] lines of the fixture book.toml (the first match: [[casting]] keeps its own) and return its path."""

    def replace(lines: str) -> Path:
        path = book_folder / "book.toml"
        text = path.read_text(encoding="utf-8")
        assert NARRATOR in text
        path.write_text(text.replace(NARRATOR, lines, 1), encoding="utf-8")
        return path

    return replace


@pytest.fixture
def model_loads(monkeypatch) -> list[str]:
    """The real backend, with the loading of the model replaced by a witness that records each call.
    Outside the tests a load is a download of about 4.5 GB the first time: a mistake in book.toml must never get there.
    The witness answers like the VoiceDesign and Base models: no preset voice, and a missing recording fails late."""
    import book_audio.backend as backend_mod

    loads: list[str] = []

    class Witness:
        def get_supported_speakers(self):
            return []

        def generate(self, **kwargs):
            raise RuntimeError(f"Audio file not found: {kwargs.get('ref_audio')}")

    monkeypatch.delenv("BOOK_AUDIO_BACKEND")
    monkeypatch.setattr(backend_mod, "_load_model", lambda model_id: loads.append(model_id) or Witness())
    return loads
