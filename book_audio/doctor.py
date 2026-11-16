"""book-audio doctor: is this machine ready? It only looks: no model is loaded, nothing is downloaded, nothing is written."""

from __future__ import annotations

import os
import platform
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from book_audio.settings import MODEL_IDS

# Approximate size of one model repository, as read on Hugging Face on 2026-11-15.
# Written here on purpose: doctor must work offline and must not ask the network anything.
MODEL_SIZE_GB = 4.5
LOW_DISK_GB = 10.0
OLDEST_MACOS = 14
GB = 1000**3

# What each kind of voice downloads the first time it is used: (book.toml model, what it is, keys of MODEL_IDS).
# A described voice is designed once with the VoiceDesign model, then the book is read by the Base model cloning it.
VOICE_KINDS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("customvoice", "a preset voice, chosen by name", ("customvoice",)),
    ("voicedesign", "a voice described in words", ("voicedesign", "base")),
    ("base", "a voice cloned from a recording", ("base",)),
)


@dataclass
class Report:
    lines: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    warnings: int = 0
    exit_code: int = 0

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


def _expand(value: str, home: Path) -> Path:
    value = os.path.expandvars(value)
    if value == "~" or value.startswith("~/"):
        return home / value[2:]
    return Path(value)


def hf_cache_dir(env: Mapping[str, str] | None = None, home: Path | None = None) -> Path:
    """Where huggingface_hub keeps downloaded models, by its own rules, without importing it."""
    env = os.environ if env is None else env
    home = Path.home() if home is None else home
    for name in ("HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE"):
        if env.get(name):
            return _expand(env[name], home)
    if env.get("HF_HOME"):
        return _expand(env["HF_HOME"], home) / "hub"
    if env.get("XDG_CACHE_HOME"):
        return _expand(env["XDG_CACHE_HOME"], home) / "huggingface" / "hub"
    return home / ".cache" / "huggingface" / "hub"


def model_state(cache: Path, model_id: str) -> str:
    """"absent", "incomplete" or "complete", from the names of the files in the cache: nothing is opened.
    huggingface_hub writes each file as blobs/<hash>.incomplete and renames it once it is whole; a snapshot
    folder then links to the blobs. So the folder of a model proves nothing by itself: an interrupted download
    leaves one too. A model is complete here when no .incomplete file is left and a snapshot holds its
    configuration and its weights (config.json and a .safetensors file that is really there)."""
    folder = cache / ("models--" + model_id.replace("/", "--"))
    if not folder.is_dir():
        return "absent"
    try:
        if any((folder / "blobs").glob("*.incomplete")):
            return "incomplete"
        for snapshot in (folder / "snapshots").glob("*"):
            if (snapshot / "config.json").is_file() and any(weights.is_file() for weights in snapshot.glob("*.safetensors")):
                return "complete"
    except OSError:
        pass
    return "incomplete"


MODEL_STATES = {
    "absent": "not downloaded yet",
    "incomplete": "incomplete: the download was interrupted, run the same command again to finish it",
    "complete": "found in the cache",
}


def _nearest_existing(path: Path) -> Path:
    for candidate in (path, *path.parents):
        if candidate.exists():
            return candidate
    return Path("/")


def _free_gb(path: Path) -> float | None:
    try:
        return shutil.disk_usage(_nearest_existing(path)).free / GB
    except OSError:
        return None


def _tools(report: Report) -> None:
    report.lines += ["Tools"]
    for exe in ("ffmpeg", "ffprobe"):
        found = shutil.which(exe)
        if found:
            report.lines.append(f"  ok       {exe:<8} {found}")
        else:
            report.lines.append(f"  MISSING  {exe:<8} not found on PATH. Install it with: brew install ffmpeg")
            report.problems.append(f"{exe} not found on PATH (brew install ffmpeg)")
            report.exit_code = 3


def _machine(report: Report) -> None:
    report.lines += ["", "Machine"]
    system, machine = platform.system(), platform.machine()
    if system == "Darwin" and machine == "arm64":
        version = platform.mac_ver()[0]
        report.lines.append(f"  ok       Apple Silicon Mac ({machine})" + (f", macOS {version}" if version else ""))
        major = version.split(".")[0]
        if major.isdigit() and int(major) < OLDEST_MACOS:
            report.lines.append(f"  WARNING  macOS {version} is older than macOS {OLDEST_MACOS}, the oldest version book-audio supports.")
            report.warnings += 1
        return
    report.lines.append(f"  PROBLEM  This machine is {system} {machine}. book-audio needs a Mac with Apple Silicon (M1 or later).")
    report.problems.append(f"not an Apple Silicon Mac ({system} {machine})")
    if report.exit_code == 0:
        report.exit_code = 4


def _models(report: Report) -> None:
    cache = hf_cache_dir()
    report.lines += [
        "",
        "Models",
        f"  Downloaded from Hugging Face the first time a voice needs them, about {MODEL_SIZE_GB:g} GB each.",
        f"  Stored in: {cache}",
    ]
    free = _free_gb(cache)
    if free is None:
        report.lines.append("  Free space there: could not be measured")
    else:
        report.lines.append(f"  Free space there: {free:.1f} GB")
        if free < LOW_DISK_GB:
            report.lines.append(
                f"  WARNING  Only {free:.1f} GB free, under {LOW_DISK_GB:g} GB. One model is about {MODEL_SIZE_GB:g} GB and a described voice needs two."
            )
            report.warnings += 1
    width = max(len(model_id) for model_id in MODEL_IDS.values())
    for kind, what, keys in VOICE_KINDS:
        count = "1 model" if len(keys) == 1 else f"{len(keys)} models"
        report.lines += ["", f"  {kind}: {what} ({count})"]
        for key in keys:
            model_id = MODEL_IDS[key]
            report.lines.append(f"      {model_id:<{width}}   {MODEL_STATES[model_state(cache, model_id)]}")


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def examine(version: str) -> Report:
    """Look at the machine and write the report. Exit code: 0 ready, 3 ffmpeg or ffprobe missing, 4 not an Apple Silicon Mac."""
    report = Report(lines=[f"book-audio {version} doctor", ""])
    _tools(report)
    _machine(report)
    _models(report)
    report.lines.append("")
    if report.problems:
        report.lines.append(f"Not ready: {_plural(len(report.problems), 'problem')} above.")
    elif report.warnings:
        report.lines.append(f"Ready, with {_plural(report.warnings, 'warning')} above.")
    else:
        report.lines.append("Ready.")
    return report
