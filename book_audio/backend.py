"""TTS backends: a fake one for tests and mlx-audio (Qwen3-TTS) for real; design-once-clone-forever."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Protocol

import numpy as np

from book_audio.audio import SAMPLE_RATE, expected_seconds, silence, tone, trim_silence, validate, write_wav
from book_audio.reader import Chapter
from book_audio.settings import MODEL_IDS, Book, SettingsError, Voice, check_preset_speaker

REFERENCE_MAX_CHARS = 250
REFERENCE_MIN_SENTENCE = 20
REFERENCE_ATTEMPTS = 3


class BackendError(RuntimeError):
    """The TTS model could not be loaded or raised during generation."""


class Backend(Protocol):
    def generate(self, text: str) -> np.ndarray: ...


class FakeBackend:
    """A tone whose duration follows the text; markers make it misbehave on demand."""

    def generate(self, text: str) -> np.ndarray:
        if "[[crash]]" in text:
            raise BackendError("fake backend crash")
        multiplier = 3.0 if "[[long]]" in text else 1.0
        silent = "[[silent]]" in text
        clean = text.replace("[[silent]]", "").replace("[[long]]", "").strip()
        seconds = expected_seconds(clean) * multiplier
        return silence(seconds) if silent else tone(seconds)


def _load_model(model_id: str):
    from mlx_audio.tts.utils import load_model  # imported lazily: tests never touch mlx

    return load_model(model_id)


class MlxBackend:
    def __init__(
        self,
        model_id: str,
        language: str,
        voice: str | None,
        instruct: str | None,
        ref_audio: Path | None,
        ref_text: str | None,
    ) -> None:
        self.language = language
        self.voice = voice
        self.instruct = instruct
        self.ref_audio = Path(ref_audio) if ref_audio else None
        self.ref_text = ref_text
        check_preset_speaker(model_id, voice)  # a typing mistake must not cost a download
        try:
            self.model = _load_model(model_id)
        except Exception as e:  # noqa: BLE001 — any load failure is a backend failure
            raise BackendError(f"could not load {model_id}: {e}") from e
        if voice is not None:
            supported = [s.lower() for s in self.model.get_supported_speakers()]
            if voice.lower() not in supported:
                raise SettingsError(f"unknown preset speaker {voice!r}; supported: {', '.join(sorted(supported))}")

    def generate(self, text: str) -> np.ndarray:
        kwargs = {"text": text, "lang_code": self.language}
        if self.voice is not None:
            kwargs["voice"] = self.voice
        if self.instruct:
            kwargs["instruct"] = self.instruct
        if self.ref_audio is not None:
            kwargs["ref_audio"] = str(self.ref_audio.absolute())  # the library hands some formats to ffmpeg as given
            kwargs["ref_text"] = self.ref_text
        chunks: list[np.ndarray] = []
        try:
            for result in self.model.generate(**kwargs):
                rate = getattr(result, "sample_rate", SAMPLE_RATE)
                if rate != SAMPLE_RATE:
                    raise BackendError(f"model produced {rate} Hz, expected {SAMPLE_RATE}")
                chunks.append(np.asarray(result.audio, dtype=np.float32).reshape(-1))
        except BackendError:
            raise
        except Exception as e:  # noqa: BLE001
            raise BackendError(f"generation failed: {e}") from e
        return np.concatenate(chunks) if chunks else silence(0)


def make_backend(voice: Voice, language: str) -> Backend:
    if os.environ.get("BOOK_AUDIO_BACKEND") == "fake":
        return FakeBackend()
    return MlxBackend(voice.model_id, language, voice.voice, voice.instruct, voice.ref_audio, voice.ref_text)


def _is_prose(text: str) -> bool:
    if len(text) < REFERENCE_MIN_SENTENCE or ":" in text:
        return False
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(c.isupper() for c in letters) / len(letters) < 0.3


def _reference_text(chapters: list[Chapter]) -> str:
    """Prose sentences from chapter 1 (never the spoken title, ledger-like lines or fragments), up to 250 characters."""
    sentences = [u.text for u in (chapters[0].units if chapters else []) if u.kind == "sentence"][1:]
    out = ""
    for text in sentences:
        if not _is_prose(text):
            continue
        candidate = f"{out} {text}".strip()
        if len(candidate) > REFERENCE_MAX_CHARS:
            if out:
                break
            continue
        out = candidate
    return out


def ensure_reference(book: Book, chapters: list[Chapter], factory: Callable[[Voice, str], Backend] = make_backend) -> Voice:
    """Design once, clone forever: a voicedesign narrator becomes a base (cloning) voice with a saved reference."""
    if book.voice.model != "voicedesign":
        return book.voice
    folder = book.folder / "voice"
    folder.mkdir(parents=True, exist_ok=True)
    text_path, wav_path = folder / "reference.txt", folder / "narrator.wav"
    if not text_path.exists():
        text = _reference_text(chapters)
        if not text:
            raise SettingsError("cannot build a voice reference: chapter 1 has no sentences")
        text_path.write_text(text, encoding="utf-8")
    ref_text = text_path.read_text(encoding="utf-8-sig")  # it can be saved again by hand
    if not wav_path.exists():
        backend = factory(book.voice, book.language)
        reason = "no attempt"
        for _ in range(REFERENCE_ATTEMPTS):
            audio = trim_silence(backend.generate(ref_text))
            reason = validate(audio, ref_text)
            if reason is None:
                write_wav(wav_path, audio)
                break
        else:
            raise BackendError(f"voice reference failed validation {REFERENCE_ATTEMPTS} times ({reason}); nothing written to {wav_path}")
    return Voice(model="base", model_id=MODEL_IDS["base"], voice=None, instruct=None, ref_audio=wav_path, ref_text=ref_text)
