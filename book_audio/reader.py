"""Markdown book → chapters → units (sentences and pauses)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

MAX_SENTENCE = 400

_ABBREVIATIONS = re.compile(r"(?:\b(?:Mr|Mrs|Ms|Dr|St|Prof|Sr|Jr|vs|etc|No)|\be\.g|\bi\.e)\.$")
_TERMINATOR = re.compile(r"[.!?…]+[\"'”’)\]]*(?=\s|$)")
_RULE = re.compile(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
_IMAGE = re.compile(r"\s*!\[")
_ITALIC_LINE = re.compile(r"\s*(?:\*[^*].*\*|_[^_].*_)\s*$")
_FENCE = re.compile(r"\s*(?:```|~~~)")
_QUOTE_PREFIX = re.compile(r"^(?:\s*>\s?)+")
_HEADING_PREFIX = re.compile(r"^\s*#{1,6}\s+")
_PUNCT_ONLY = re.compile(r"[\W_]+")
_WS = re.compile(r"\s+")


@dataclass(frozen=True)
class Unit:
    kind: str  # "sentence" | "paragraph_break" | "section_break"
    text: str = ""


@dataclass(frozen=True)
class Chapter:
    number: int
    title: str
    units: list[Unit] = field(default_factory=list)


def clean_inline(text: str) -> str:
    text = re.sub(r"!\[\[[^\]]*\]\]", "", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]", r"\1", text)
    text = text.replace("**", "").replace("__", "")
    text = re.sub(r"(?<!\w)\*(?=\S)(.+?)(?<=\S)\*(?!\w)", r"\1", text)
    text = re.sub(r"(?<!\w)_(?=\S)(.+?)(?<=\S)_(?!\w)", r"\1", text)
    text = text.replace("*", "").replace("`", "")
    text = re.sub(r"\.{4,}", " ", text)
    text = re.sub(r"«\s*", '"', text)
    text = re.sub(r"\s*»", '"', text)
    return _WS.sub(" ", text).strip()


def _resplit(sentence: str) -> list[str]:
    if len(sentence) <= MAX_SENTENCE:
        return [sentence]
    middle = len(sentence) // 2
    best = None
    for sep in (";", ","):
        for m in re.finditer(re.escape(sep) + r"\s", sentence):
            if best is None or abs(m.start() - middle) < abs(best - middle):
                best = m.start()
        if best is not None:
            break
    if best is None:
        for m in re.finditer(r" ", sentence):
            if best is None or abs(m.start() - middle) < abs(best - middle):
                best = m.start()
        if best is None:
            return [sentence]
        best -= 1  # split at the space: keep it out of both halves
    left, right = sentence[: best + 1].strip(), sentence[best + 1 :].strip()
    return _resplit(left) + _resplit(right)


def split_sentences(paragraph: str) -> list[str]:
    text = _WS.sub(" ", paragraph).strip()
    if not text:
        return []
    out: list[str] = []
    start = 0
    for m in _TERMINATOR.finditer(text):
        candidate = text[start : m.end()].strip()
        rest = text[m.end() :].lstrip()
        if _ABBREVIATIONS.search(candidate):
            continue
        if m.group().startswith("…") and rest and rest[0].islower():
            continue
        if candidate:
            out.append(candidate)
        start = m.end()
    tail = text[start:].strip()
    if tail:
        out.append(tail)
    return [part for s in out for part in _resplit(s)]


def slugify(number: int, title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    if not slug:
        slug = f"chapter-{number}"
    return f"{number:02d}_{slug}"


# After the heading text: a number, then nothing, or a dash, a colon or a full stop and the title.
# A full stop counts only before a space or at the end of the line: "1.5" is not chapter 1 with the title "5".
# The number is written with the digits 0 to 9: Python's \d would also take the digits of other scripts.
# The Narrateur app reads the same headings: a form is never accepted on one side only.
_HEADING = re.compile(r"\s*([0-9]+)\s*(?:(?:[—–:-]|\.(?=\s|$))+\s*(.*?))?\s*$")


def _parse_heading(line: str, chapter_heading: str) -> tuple[int, str]:
    m = _HEADING.match(line[len(chapter_heading) :])
    if not m:
        example = f"{chapter_heading}3 — Title"
        raise ValueError(
            f"cannot read chapter heading {line.strip()!r}: after {chapter_heading!r} it needs a number, "
            f"then a title if you want one, like {example!r}"
        )
    return int(m.group(1)), clean_inline(m.group(2) or "")


class _ChapterBuilder:
    def __init__(self, number: int, title: str) -> None:
        self.number = number
        self.title = title
        self.units: list[Unit] = []
        self.paragraph: list[str] = []
        self.in_code = False
        self.in_comment = False
        self.skip_italic = True  # the byline after the heading
        spoken = f"Chapter {number}. {title}." if title else f"Chapter {number}."
        self.units.append(Unit("sentence", spoken))
        self.units.append(Unit("paragraph_break"))

    def _emit_paragraph(self, text: str) -> None:
        cleaned = clean_inline(text)
        if not cleaned or _PUNCT_ONLY.fullmatch(cleaned):
            return
        if cleaned == "END":
            self.units.append(Unit("sentence", "The end."))
        else:
            for s in split_sentences(cleaned):
                if not _PUNCT_ONLY.fullmatch(s):
                    self.units.append(Unit("sentence", s))
        self.units.append(Unit("paragraph_break"))

    def _flush(self) -> None:
        if self.paragraph:
            self._emit_paragraph(" ".join(self.paragraph))
            self.paragraph = []

    def _section_break(self) -> None:
        self._flush()
        if self.units and self.units[-1].kind != "section_break":
            self.units.append(Unit("section_break"))

    def line(self, raw: str) -> None:
        line = raw.rstrip()
        if self.in_comment:
            if "-->" in line:
                self.in_comment = False
            return
        if self.in_code:
            if _FENCE.match(line):
                self.in_code = False
                return
            if line.strip():
                self._emit_paragraph(line)
            return
        if _FENCE.match(line):
            self._flush()
            self.in_code = True
            return
        stripped = line.strip()
        if stripped.startswith("<!--"):
            if "-->" not in stripped:
                self.in_comment = True
            return
        if not stripped or _QUOTE_PREFIX.fullmatch(line) is not None and not _QUOTE_PREFIX.sub("", line).strip():
            self._flush()
            return
        if _IMAGE.match(line):
            self._flush()
            self.skip_italic = True
            return
        if self.skip_italic:
            self.skip_italic = False
            if _ITALIC_LINE.fullmatch(stripped):
                return
        if _RULE.fullmatch(line):
            self._section_break()
            return
        body = _QUOTE_PREFIX.sub("", line)
        body = _HEADING_PREFIX.sub("", body)
        self.paragraph.append(body.strip())

    def finish(self) -> Chapter:
        self._flush()
        while self.units and self.units[-1].kind in ("paragraph_break", "section_break"):
            self.units.pop()
        return Chapter(self.number, self.title, self.units)


def read_book(source: Path, chapter_heading: str) -> list[Chapter]:
    try:
        text = Path(source).read_text(encoding="utf-8-sig")  # a byte order mark would hide a first "# Chapter 1"
    except UnicodeDecodeError as e:
        raise ValueError(f"{Path(source).name} is not text in UTF-8: save it again as UTF-8") from e
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace(" ", " ")
    chapters: list[Chapter] = []
    numbers: set[int] = set()
    builder: _ChapterBuilder | None = None
    for raw in text.split("\n"):
        if raw.startswith(chapter_heading) and (builder is None or not builder.in_code):
            if builder is not None:
                chapters.append(builder.finish())
            number, title = _parse_heading(raw, chapter_heading)
            if number in numbers:  # with the same title too, the second chapter would replace the files of the first
                raise ValueError(f"chapter {number} appears twice in {Path(source).name}: each chapter needs its own number")
            numbers.add(number)
            builder = _ChapterBuilder(number, title)
            continue
        if builder is not None:
            builder.line(raw)
    if builder is not None:
        chapters.append(builder.finish())
    return chapters
