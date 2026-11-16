"""Chapter WAVs → one chaptered M4B with cover art, plus audio/REPORT.md."""

from __future__ import annotations

import re
from pathlib import Path

from book_audio.audio import duration_seconds, run_ffmpeg, wav_to_aac, whole_path
from book_audio.reader import Chapter, slugify
from book_audio.settings import Book


def _escape(value: str) -> str:
    return re.sub(r"([=;#\\\n])", r"\\\1", value)


def ffmetadata(title: str, author: str, chapters: list[tuple[str, float]]) -> str:
    lines = [
        ";FFMETADATA1",
        f"title={_escape(title)}",
        f"artist={_escape(author)}",
        f"album={_escape(title)}",
        "genre=Audiobook",
    ]
    start_ms = 0
    for chapter_title, seconds in chapters:
        end_ms = start_ms + int(round(seconds * 1000))
        lines += ["", "[CHAPTER]", "TIMEBASE=1/1000", f"START={start_ms}", f"END={end_ms}", f"title={_escape(chapter_title)}"]
        start_ms = end_ms
    return "\n".join(lines) + "\n"


def _chapter_title(chapter: Chapter) -> str:
    return f"Chapter {chapter.number} — {chapter.title}" if chapter.title else f"Chapter {chapter.number}"


def _warnings_from_report(md: Path) -> list[str]:
    if not md.exists():
        return []
    return [line[len("- WARNING: ") :] for line in md.read_text(encoding="utf-8").splitlines() if line.startswith("- WARNING: ")]


def safe_filename(title: str) -> str:
    return re.sub(r"[/:]", "-", title).strip() or "book"


def concat_entry(name: str) -> str:
    """One line of an ffconcat list. ffmpeg resolves an entry against the folder of the list, and the parts are
    written next to the list: so an entry is the part's own file name, and the folders above it, where a book may
    have a quote or a line break in its name, never enter the list, which ffmpeg reads line by line.
    A single quote is escaped. The list itself is opened by its own name, from its own folder: see assemble."""
    return "file '" + name.replace("'", "'\\''") + "'\n"


def assemble(book: Book, chapters: list[Chapter]) -> Path:
    audio_dir = book.folder / "audio"
    chapters_dir = audio_dir / "chapters"
    work = book.folder / ".book-audio" / "aac"
    work.mkdir(parents=True, exist_ok=True)
    entries: list[tuple[Chapter, Path, Path, float]] = []
    for chapter in chapters:
        slug = slugify(chapter.number, chapter.title)
        wav = chapters_dir / f"{slug}.wav"
        if not wav.exists():
            raise FileNotFoundError(f"chapter {chapter.number} not rendered: {wav} (run `book-audio render` first)")
        m4a = work / f"{slug}.m4a"
        wav_to_aac(wav, m4a)
        entries.append((chapter, wav, m4a, duration_seconds(m4a)))

    concat_list = work / "chapters.ffconcat"
    concat_list.write_text("ffconcat version 1.0\n" + "".join(concat_entry(m4a.name) for _, _, m4a, _ in entries), encoding="utf-8")
    joined = work / "joined.m4a"
    # ffmpeg resolves the entries of the list against the list's own path, read as an address: a '#' or a '?' in a
    # folder above (`Livres #2/`, `Mon livre #1.audiobook/`) would cut that path and the parts would not be found.
    # So ffmpeg runs in the list's folder, and the list and the joined file are given by their names alone.
    run_ffmpeg(["-f", "concat", "-safe", "0", "-i", concat_list.name, "-c", "copy", joined.name], cwd=work)

    metadata = work / "metadata.txt"
    metadata.write_text(ffmetadata(book.title, book.author, [(_chapter_title(c), d) for c, _, _, d in entries]), encoding="utf-8")

    warnings: list[str] = []
    cover_ok = book.cover is not None and book.cover.is_file()
    if book.cover is not None and not cover_ok:
        warnings.append(f"cover not found: {book.cover}")

    m4b = audio_dir / f"{safe_filename(book.title)}.m4b"
    args = ["-i", whole_path(joined), "-i", whole_path(metadata)]
    if cover_ok:
        args += ["-i", whole_path(book.cover)]
    args += ["-map", "0:a", "-map_metadata", "1", "-map_chapters", "1"]
    if cover_ok:
        args += ["-map", "2:v", "-c:v", "copy", "-disposition:v", "attached_pic"]
    args += ["-c:a", "copy", "-metadata", "media_type=2", "-movflags", "+faststart", "-f", "ipod", whole_path(m4b)]
    run_ffmpeg(args)

    total = sum(d for _, _, _, d in entries)
    lines = [f"# {book.title} — audiobook report", "", f"- author: {book.author}", f"- M4B: `{m4b.name}`", f"- Total duration: {total / 60:.1f} min ({total:.0f} s)", ""]
    for w in warnings:
        lines.append(f"- WARNING: {w}")
    if warnings:
        lines.append("")
    lines += ["| chapter | duration (s) | warnings |", "|---|---|---|"]
    for chapter, wav, _, d in entries:
        chapter_warnings = _warnings_from_report(wav.with_suffix(".md"))
        lines.append(f"| {_chapter_title(chapter)} | {d:.1f} | {'; '.join(chapter_warnings) if chapter_warnings else ''} |")
    (audio_dir / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return m4b
