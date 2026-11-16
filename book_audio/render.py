"""Sentence-level rendering with cache, validation and retries; chapter assembly and reports."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from book_audio.audio import (
    SAMPLE_RATE,
    concat,
    expected_seconds,
    read_wav,
    silence,
    trim_silence,
    validate,
    wav_to_mp3,
    write_wav,
)
from book_audio.backend import Backend
from book_audio.reader import Chapter, Unit, slugify, split_sentences
from book_audio.settings import Book, Voice

MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class SentenceResult:
    text: str
    path: Path
    attempts: int
    cached: bool
    warning: str | None


@dataclass
class ChapterReport:
    number: int
    title: str
    sentences: int
    duration: float
    cache_hits: int
    retries: int
    warnings: list[str] = field(default_factory=list)
    seconds: float = 0.0

    def to_markdown(self) -> str:
        lines = [
            f"# Chapter {self.number} — {self.title}" if self.title else f"# Chapter {self.number}",
            "",
            f"- sentences: {self.sentences}",
            f"- duration: {self.duration:.1f} s",
            f"- cache hits: {self.cache_hits}",
            f"- retries: {self.retries}",
            f"- render seconds: {self.seconds:.1f}",
        ]
        for w in self.warnings:
            lines.append(f"- WARNING: {w}")
        return "\n".join(lines) + "\n"


def _sha256_file(path: Path) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def cache_key(text: str, language: str, voice: Voice) -> str:
    payload = {
        "text": text,
        "language": language,
        "model": voice.model,
        "model_id": voice.model_id,
        "voice": voice.voice,
        "instruct": voice.instruct,
        "ref_sha256": _sha256_file(voice.ref_audio) if voice.ref_audio else None,
        "ref_text": voice.ref_text,
    }
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def render_sentence(text: str, backend: Backend, cache_dir: Path, key: str, max_attempts: int = MAX_ATTEMPTS) -> SentenceResult:
    cache_dir = Path(cache_dir)
    path = cache_dir / f"{key}.wav"
    sidecar = cache_dir / f"{key}.warning"
    if path.exists():
        warning = sidecar.read_text(encoding="utf-8").strip() or None if sidecar.exists() else None
        return SentenceResult(text, path, 0, True, warning)
    best: np.ndarray | None = None
    best_gap = float("inf")
    warning: str | None = None
    attempts = 0
    expected = expected_seconds(text)
    for attempts in range(1, max_attempts + 1):
        audio = trim_silence(backend.generate(text))
        reason = validate(audio, text)
        if reason is None:
            best, warning = audio, None
            break
        gap = abs(len(audio) / SAMPLE_RATE - expected)
        if gap < best_gap:
            best, best_gap, warning = audio, gap, reason
    assert best is not None
    write_wav(path, best)
    if warning:
        sidecar.write_text(warning, encoding="utf-8")
    else:
        sidecar.unlink(missing_ok=True)
    return SentenceResult(text, path, attempts, False, warning)


def render_units(units: list[Unit], book: Book, backend: Backend, voice: Voice, force: bool) -> tuple[np.ndarray, list[SentenceResult]]:
    cache_dir = book.folder / ".book-audio" / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    parts: list[np.ndarray] = []
    results: list[SentenceResult] = []
    previous_was_sentence = False
    for unit in units:
        if unit.kind == "paragraph_break":
            parts.append(silence(book.pauses.paragraph))
            previous_was_sentence = False
        elif unit.kind == "section_break":
            parts.append(silence(book.pauses.section))
            previous_was_sentence = False
        else:
            if previous_was_sentence:
                parts.append(silence(book.pauses.sentence))
            key = cache_key(unit.text, book.language, voice)
            if force:
                (cache_dir / f"{key}.wav").unlink(missing_ok=True)
                (cache_dir / f"{key}.warning").unlink(missing_ok=True)
            result = render_sentence(unit.text, backend, cache_dir, key)
            results.append(result)
            parts.append(read_wav(result.path))
            previous_was_sentence = True
    return concat(parts), results


def render_chapter(book: Book, chapter: Chapter, backend: Backend, voice: Voice, force: bool = False) -> ChapterReport:
    started = time.monotonic()
    audio, results = render_units(chapter.units, book, backend, voice, force)
    out_dir = book.folder / "audio" / "chapters"
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = slugify(chapter.number, chapter.title)
    wav, mp3, md = out_dir / f"{slug}.wav", out_dir / f"{slug}.mp3", out_dir / f"{slug}.md"
    write_wav(wav, audio)
    wav_to_mp3(wav, mp3)
    report = ChapterReport(
        number=chapter.number,
        title=chapter.title,
        sentences=len(results),
        duration=len(audio) / SAMPLE_RATE,
        cache_hits=sum(1 for r in results if r.cached),
        retries=sum(max(0, r.attempts - 1) for r in results),
        warnings=[f"{r.warning} — {r.text[:60]}" for r in results if r.warning],
        seconds=time.monotonic() - started,
    )
    md.write_text(report.to_markdown(), encoding="utf-8")
    return report


def render_text(book: Book, text: str, backend: Backend, voice: Voice, out_wav: Path) -> float:
    units: list[Unit] = []
    for paragraph in [p for p in text.split("\n\n") if p.strip()]:
        for s in split_sentences(paragraph):
            units.append(Unit("sentence", s))
        units.append(Unit("paragraph_break"))
    while units and units[-1].kind == "paragraph_break":
        units.pop()
    # An audition is always a fresh generation: two casting entries with the same settings must give two takes.
    audio, _ = render_units(units, book, backend, voice, force=True)
    write_wav(out_wav, audio)
    return len(audio) / SAMPLE_RATE
