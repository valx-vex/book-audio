"""book.toml → Book. Unknown keys are errors; relative paths resolve against the file's folder."""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

MODEL_IDS: dict[str, str] = {
    "customvoice": "mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-bf16",
    "voicedesign": "mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-bf16",
    "base": "mlx-community/Qwen3-TTS-12Hz-1.7B-Base-bf16",
}

# The preset voices of the default CustomVoice model, read in its public configuration on Hugging Face on 2026-11-15.
PRESET_SPEAKERS: tuple[str, ...] = ("serena", "vivian", "uncle_fu", "ryan", "aiden", "ono_anna", "sohee", "eric", "dylan")

# The languages of the three default models, read in their configuration (codec_language_id) on 2026-11-15.
# The speech library takes any other word in silence and lets the model guess; "auto" asks for that guess on purpose.
LANGUAGES: tuple[str, ...] = ("chinese", "english", "french", "german", "italian", "japanese", "korean", "portuguese", "russian", "spanish")

# The assembly copies the cover into the M4B as it is, without converting it. PNG and JPEG are the two formats tried.
COVER_SUFFIXES: tuple[str, ...] = (".png", ".jpg", ".jpeg")
_COVER_SIGNATURES: tuple[bytes, ...] = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")

_TOP_KEYS = {"title", "author", "language", "source", "cover", "chapter_heading", "voice", "pauses", "casting"}
_VOICE_KEYS = {"model", "model_id", "voice", "instruct", "ref_audio", "ref_text"}
_PAUSE_KEYS = {"sentence", "paragraph", "section"}
_CASTING_KEYS = {"name", "model", "model_id", "voice", "instruct"}


class SettingsError(ValueError):
    """A problem in book.toml that the user must fix."""


@dataclass(frozen=True)
class Voice:
    model: str
    model_id: str
    voice: str | None = None
    instruct: str | None = None
    ref_audio: Path | None = None
    ref_text: str | None = None


@dataclass(frozen=True)
class Pauses:
    sentence: float = 0.15
    paragraph: float = 0.45
    section: float = 1.0


@dataclass(frozen=True)
class CastingEntry:
    name: str
    model: str
    model_id: str
    voice: str | None = None
    instruct: str | None = None


@dataclass(frozen=True)
class Book:
    folder: Path
    title: str
    author: str
    language: str
    source: Path
    cover: Path | None
    chapter_heading: str
    voice: Voice
    pauses: Pauses
    casting: list[CastingEntry] = field(default_factory=list)


def check_preset_speaker(model_id: str, voice: str | None, where: str = "") -> None:
    """A misspelled preset voice is refused here, before the model is downloaded or loaded.
    Only the default CustomVoice model is checked: a model of your own has voices this tool does not know."""
    if voice is None or model_id != MODEL_IDS["customvoice"]:
        return
    if str(voice).lower() not in PRESET_SPEAKERS:
        prefix = f"{where}: " if where else ""
        raise SettingsError(f"{prefix}unknown preset speaker {voice!r}; supported: {', '.join(sorted(PRESET_SPEAKERS))}")


def check_language(language: str, model_ids: list[str]) -> None:
    """A misspelled language is refused here. Only the default models are checked: a model of your own reads
    languages this tool does not know."""
    if not any(model_id in MODEL_IDS.values() for model_id in model_ids):
        return
    if language.lower() in LANGUAGES or language.lower() == "auto":
        return
    names = [name.capitalize() for name in LANGUAGES]
    raise SettingsError(
        f"book.toml: unknown language {language!r}; the speech model reads {', '.join(names[:-1])} and {names[-1]} "
        '(or "auto" to let it guess)'
    )


def _check_voice_goes_with_model(model: str, voice: object, where: str) -> None:
    """A preset voice name left behind with another kind of voice is refused here. The other models have no
    preset voice at all: they would be downloaded and loaded only to answer that the name is unknown."""
    if voice is not None and model != "customvoice":
        raise SettingsError(
            f"{where}: 'voice' names a preset voice and only goes with model 'customvoice'; with model {model!r}, remove the 'voice' line"
        )


def _check_keys(table: dict, allowed: set[str], where: str) -> None:
    for key in table:
        if key not in allowed:
            raise SettingsError(f"unknown key '{key}' in {where}")


def _show(value: object) -> str:
    """A value of book.toml, as it is shown in a message."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict):
        return "a section"
    if isinstance(value, list):
        return "a list"
    return repr(value) if isinstance(value, str) else str(value)


def _text(table: dict, key: str, where: str) -> str | None:
    """The value of a key that must be text; None when the key is not there."""
    value = table.get(key)
    if value is not None and not isinstance(value, str):
        raise SettingsError(f"{where}: '{key}' must be text in quotes, got {_show(value)}")
    return value


def _section(data: dict, key: str) -> dict:
    value = data.get(key, {})
    if not isinstance(value, dict):
        raise SettingsError(f"book.toml: '{key}' must be a [{key}] section, got {_show(value)}")
    return value


def _check_casting_name(name: str, where: str) -> None:
    """The name becomes a file name in casting/: it cannot lead out of that folder, nor break a line of a report.
    "." would make "..wav", a name the sound library cannot give a format to."""
    if name == "." or "/" in name or "\\" in name or ".." in name or any(ord(character) < 32 or ord(character) == 127 for character in name):
        raise SettingsError(
            f"{where}: 'name' becomes a file name in casting/, so it cannot be '.' or hold '/', '\\', '..' or a line break, got {_show(name)}"
        )


def _model_id(table: dict, where: str) -> tuple[str, str]:
    model = _text(table, "model", where)
    if model not in MODEL_IDS:
        raise SettingsError(f"{where}: model must be one of {sorted(MODEL_IDS)}, got {model!r}")
    return model, _text(table, "model_id", where) or MODEL_IDS[model]


def _check_recording(path: Path) -> None:
    """The recording of a cloned voice is read by the speech library only once the model is downloaded and loaded.
    So it is looked at here: it must be readable, not empty, and hold a sound that lasts. The speech library reads
    WAV, MP3 and FLAC itself and hands the other formats (M4A, AAC, Ogg, CAF, AIFF...) to ffmpeg: ffprobe reads all
    of them, so it is the judge. Without ffprobe the last test is left to the run, which stops on the missing ffmpeg
    before any model is loaded."""
    try:
        with path.open("rb") as recording:
            empty = not recording.read(1)
    except OSError as e:
        raise SettingsError(f"[voice]: ref_audio cannot be read: {e.strerror or e}: {path}") from e
    if empty:
        raise SettingsError(f"[voice]: ref_audio is empty: {path}")
    if shutil.which("ffprobe") is None:
        return
    # ffprobe gets the whole path: relative, `-take.wav` would be read as an option and `take:1.wav` or `my:book/...`
    # as a protocol, and a real sound would be called "not a sound recording".
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_type:format=duration", "-of", "json", str(path.absolute())],
        capture_output=True,
        text=True,
    )
    try:
        found = json.loads(probe.stdout) if probe.returncode == 0 else {}
        sound = [stream for stream in found.get("streams", []) if stream.get("codec_type") == "audio"]
        seconds = float(found.get("format", {}).get("duration", 0))  # a WAV with no samples has no duration at all
    except (ValueError, TypeError, AttributeError):
        sound, seconds = [], 0.0
    if not sound or not seconds > 0:
        raise SettingsError(f"[voice]: ref_audio is not a sound recording (WAV, MP3, M4A, FLAC...): {path}")


def _voice(table: dict, folder: Path) -> Voice:
    _check_keys(table, _VOICE_KEYS, "[voice]")
    model, model_id = _model_id(table, "[voice]")
    voice = _text(table, "voice", "[voice]")
    instruct = _text(table, "instruct", "[voice]")
    ref_audio = _text(table, "ref_audio", "[voice]")
    ref_text = _text(table, "ref_text", "[voice]")
    if model == "customvoice" and not voice:
        raise SettingsError("[voice]: model 'customvoice' needs a 'voice' (preset speaker name)")
    if model == "voicedesign" and not instruct:
        raise SettingsError("[voice]: model 'voicedesign' needs an 'instruct' (voice description)")
    if model == "base" and not (ref_audio and ref_text):
        raise SettingsError("[voice]: model 'base' needs 'ref_audio' and 'ref_text'")
    _check_voice_goes_with_model(model, voice, "[voice]")
    check_preset_speaker(model_id, voice, "[voice]")
    if ref_audio and not (folder / ref_audio).is_file():  # found now, not after the model is downloaded and loaded
        raise SettingsError(f"[voice]: ref_audio not found: {folder / ref_audio}")
    if ref_audio:
        _check_recording(folder / ref_audio)
    return Voice(
        model=model,
        model_id=model_id,
        voice=voice,
        instruct=instruct,
        ref_audio=(folder / ref_audio) if ref_audio else None,
        ref_text=ref_text,
    )


def _casting(entries: object, folder: Path) -> list[CastingEntry]:
    if not isinstance(entries, list):
        raise SettingsError(f"book.toml: 'casting' must be a list of [[casting]] sections, got {_show(entries)}")
    out: list[CastingEntry] = []
    for i, table in enumerate(entries):
        where = f"[[casting]] #{i + 1}"
        if not isinstance(table, dict):
            raise SettingsError(f"{where}: must be a [[casting]] section, got {_show(table)}")
        _check_keys(table, _CASTING_KEYS, where)
        name = _text(table, "name", where)
        if not name:
            raise SettingsError(f"{where}: needs a 'name'")
        _check_casting_name(name, where)
        model, model_id = _model_id(table, where)
        voice = _text(table, "voice", where)
        instruct = _text(table, "instruct", where)
        if model == "customvoice" and not voice:
            raise SettingsError(f"{where}: model 'customvoice' needs a 'voice'")
        if model == "voicedesign" and not instruct:
            raise SettingsError(f"{where}: model 'voicedesign' needs an 'instruct'")
        _check_voice_goes_with_model(model, voice, where)
        check_preset_speaker(model_id, voice, where)
        out.append(CastingEntry(name, model, model_id, voice, instruct))
    return out


def _pauses(table: dict) -> Pauses:
    _check_keys(table, _PAUSE_KEYS, "[pauses]")
    seconds: dict[str, float] = {}
    for key, value in table.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise SettingsError(f"[pauses]: '{key}' must be a number of seconds, zero or more, got {_show(value)}")
        seconds[key] = float(value)
    return Pauses(**seconds)


def _cover(folder: Path, cover: str | None) -> Path | None:
    """A cover in another format (the HEIC of an iPhone photo, for one) is refused here, by its name and by its
    first bytes: the assembly would fail on it, after the whole book is rendered. A cover that is not there
    yet is left to the assembly, which builds the audiobook without it and says so in the report."""
    if not cover:
        return None
    path = folder / cover
    if path.suffix.lower() not in COVER_SUFFIXES:
        raise SettingsError(f"book.toml: the cover must be a PNG or JPEG image (.png, .jpg or .jpeg), got {cover!r}")
    if path.is_file():
        with path.open("rb") as picture:
            head = picture.read(8)
        if not head.startswith(_COVER_SIGNATURES):
            raise SettingsError(f"book.toml: the cover {cover!r} is not a PNG or JPEG image, whatever its name says")
    return path


def _read_settings(path: Path) -> dict:
    """The contents of book.toml. Whatever is wrong with the file itself is said in one line."""
    if path.is_dir():
        inside = path / "book.toml"
        hint = f"give the book.toml inside it, {inside}" if inside.is_file() else "give the path of a book.toml file"
        raise SettingsError(f"{path} is a folder: {hint}")
    try:
        text = path.read_text(encoding="utf-8-sig")  # TOML does not take a byte order mark
    except FileNotFoundError as e:
        raise SettingsError(f"settings file not found: {path}") from e
    except UnicodeDecodeError as e:
        raise SettingsError(f"{path} is not text in UTF-8: save it again as UTF-8") from e
    except OSError as e:
        raise SettingsError(f"cannot read {path}: {e.strerror or e}") from e
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise SettingsError(f"bad TOML in {path}: {e}") from e


def load_book(path: Path) -> Book:
    path = Path(path)
    data = _read_settings(path)
    folder = path.parent
    _check_keys(data, _TOP_KEYS, "book.toml")
    for key in ("title", "author", "language", "source"):
        if not _text(data, key, "book.toml"):
            raise SettingsError(f"book.toml: '{key}' is required")
    cover = _cover(folder, _text(data, "cover", "book.toml"))
    chapter_heading = _text(data, "chapter_heading", "book.toml")
    if chapter_heading is None:
        chapter_heading = "# Chapter "
    elif not chapter_heading:
        raise SettingsError("book.toml: 'chapter_heading' cannot be empty")
    if "voice" not in data:
        raise SettingsError("book.toml: [voice] is required")
    voice_table = _section(data, "voice")
    pauses_table = _section(data, "pauses")
    source = folder / data["source"]
    if not source.is_file():
        raise SettingsError(f"source not found: {source}")
    voice = _voice(voice_table, folder)
    casting = _casting(data.get("casting", []), folder)
    readers = [voice.model_id, *(entry.model_id for entry in casting)]
    if voice.model == "voicedesign":
        readers.append(MODEL_IDS["base"])  # a described voice is then cloned by the default Base model
    check_language(data["language"], readers)
    return Book(
        folder=folder,
        title=data["title"],
        author=data["author"],
        language=data["language"],
        source=source,
        cover=cover,
        chapter_heading=chapter_heading,
        voice=voice,
        pauses=_pauses(pauses_table),
        casting=casting,
    )
