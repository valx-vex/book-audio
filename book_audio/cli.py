"""book-audio command line: casting, render, assemble, all, doctor.
Exit codes: 0, 2 usage or settings, 3 ffmpeg, 4 model, 130 interrupted with Ctrl-C."""

from __future__ import annotations

import argparse
import sys
import time
from importlib import metadata
from pathlib import Path

from book_audio.assemble import assemble
from book_audio.audio import FfmpegError, duration_seconds, require_ffmpeg
from book_audio.backend import BackendError, ensure_reference, make_backend
from book_audio.reader import read_book
from book_audio.render import render_chapter, render_text
from book_audio.settings import Book, CastingEntry, SettingsError, Voice, load_book
from book_audio.start import interrupted


class UsageError(ValueError):
    """A user error that is not a settings error (exit 2)."""


def _fail(message: str) -> None:
    print(f"book-audio: {message}", file=sys.stderr)


def package_version() -> str:
    """The version of the installed package (pyproject.toml is the only place it is written)."""
    try:
        return metadata.version("book-audio")
    except metadata.PackageNotFoundError:  # run from a source tree that was never installed
        return "unknown"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="book-audio", description="Markdown book → chaptered M4B with a local Qwen3-TTS narrator")
    p.add_argument("--version", action="version", version=f"book-audio {package_version()}")
    sub = p.add_subparsers(dest="command", required=True)
    c = sub.add_parser("casting", help="render a paragraph with every [[casting]] voice")
    c.add_argument("book")
    c.add_argument("--text", required=True)
    c.add_argument("--out")
    r = sub.add_parser("render", help="render chapters to WAV and MP3")
    r.add_argument("book")
    r.add_argument("--chapter", type=int)
    r.add_argument("--force", action="store_true")
    a = sub.add_parser("assemble", help="build the chaptered M4B from rendered chapters")
    a.add_argument("book")
    al = sub.add_parser("all", help="render then assemble")
    al.add_argument("book")
    al.add_argument("--force", action="store_true")
    sub.add_parser("doctor", help="check that this machine is ready (loads and downloads nothing)")
    return p


def _casting_voice(entry: CastingEntry) -> Voice:
    return Voice(model=entry.model, model_id=entry.model_id, voice=entry.voice, instruct=entry.instruct)


def cmd_casting(book: Book, text_path: Path, out: Path) -> list[Path]:
    require_ffmpeg()
    if not text_path.is_file():
        raise UsageError(f"text file not found: {text_path}")
    if not book.casting:
        raise UsageError("no [[casting]] entries in book.toml")
    text = text_path.read_text(encoding="utf-8-sig")
    out.mkdir(parents=True, exist_ok=True)
    rows = ["| name | model | voice | instruct | duration (s) | render (s) |", "|---|---|---|---|---|---|"]
    written: list[Path] = []
    for entry in book.casting:
        voice = _casting_voice(entry)
        backend = make_backend(voice, book.language)
        started = time.monotonic()
        wav = out / f"{entry.name}.wav"
        duration = render_text(book, text, backend, voice, wav)
        rows.append(
            f"| {entry.name} | {entry.model} | {entry.voice or ''} | {(entry.instruct or '').replace('|', '/')} | {duration:.1f} | {time.monotonic() - started:.1f} |"
        )
        written.append(wav)
    (out / "INDEX.md").write_text(f"# Casting\n\nText: `{text_path}`\n\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return written


def cmd_render(book: Book, chapter_number: int | None, force: bool) -> list[Path]:
    require_ffmpeg()
    chapters = read_book(book.source, book.chapter_heading)
    if not chapters:
        raise UsageError(f"no chapter heading {book.chapter_heading!r} found in {book.source}")
    if chapter_number is not None:
        chapters = [c for c in chapters if c.number == chapter_number]
        if not chapters:
            raise UsageError(f"chapter {chapter_number} not found")
    voice = ensure_reference(book, read_book(book.source, book.chapter_heading))
    backend = make_backend(voice, book.language)
    written: list[Path] = []
    for chapter in chapters:
        render_chapter(book, chapter, backend, voice, force=force)
        written.append(book.folder / "audio" / "chapters" / f"{_slug(chapter)}.wav")
    return written


def _slug(chapter) -> str:
    from book_audio.reader import slugify

    return slugify(chapter.number, chapter.title)


def cmd_assemble(book: Book) -> Path:
    require_ffmpeg()
    chapters = read_book(book.source, book.chapter_heading)
    return assemble(book, chapters)


def cmd_doctor() -> int:
    from book_audio.doctor import examine

    report = examine(package_version())
    print(report.text(), end="")
    if report.problems:
        _fail("; ".join(report.problems))
    return report.exit_code


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "doctor":
            return cmd_doctor()
        book = load_book(Path(args.book))
        outputs: list[Path] = []
        if args.command == "casting":
            out = Path(args.out) if args.out else book.folder / "casting"
            outputs = cmd_casting(book, Path(args.text), out)
        elif args.command == "render":
            outputs = cmd_render(book, args.chapter, args.force)
        elif args.command == "assemble":
            outputs = [cmd_assemble(book)]
        elif args.command == "all":
            outputs = cmd_render(book, None, args.force)
            outputs.append(cmd_assemble(book))
        for path in outputs:
            print(path)
        return 0
    except (SettingsError, UsageError, FileNotFoundError, ValueError) as e:
        _fail(str(e))
        return 2
    except OSError as e:  # a file or a folder that cannot be read or written
        _fail(f"{e.strerror}: {e.filename}" if e.strerror and e.filename else str(e))
        return 2
    except FfmpegError as e:
        _fail(str(e))
        return 3
    except BackendError as e:
        _fail(str(e))
        return 4
    except KeyboardInterrupt:  # Ctrl-C: the exit code a shell expects, and one line instead of a traceback
        return interrupted(args.command)
