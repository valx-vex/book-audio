"""Audio helpers: tones, trimming, validation, WAV I/O and ffmpeg conversions. 24 kHz mono float32."""

from __future__ import annotations

import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

SAMPLE_RATE = 24000
CHARS_PER_SECOND = 14.0
MIN_RATIO, MAX_RATIO = 0.4, 2.2
SHORT_TEXT = 12
SILENCE_FLOOR_DB = -50.0
TRIM_THRESHOLD_DB = -45.0
TRIM_KEEP_MS = 50
TRIM_FRAME_MS = 10


class FfmpegError(RuntimeError):
    """ffmpeg/ffprobe missing or failed."""


def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(round(seconds * SAMPLE_RATE)), dtype=np.float32)


def tone(seconds: float, hz: float = 220.0) -> np.ndarray:
    t = np.arange(int(round(seconds * SAMPLE_RATE)), dtype=np.float32) / SAMPLE_RATE
    return (0.3 * np.sin(2 * math.pi * hz * t)).astype(np.float32)


def rms_db(audio: np.ndarray) -> float:
    if audio.size == 0:
        return float("-inf")
    rms = float(np.sqrt(np.mean(np.square(audio.astype(np.float64)))))
    return 20 * math.log10(rms) if rms > 0 else float("-inf")


def trim_silence(audio: np.ndarray, threshold_db: float = TRIM_THRESHOLD_DB, keep_ms: int = TRIM_KEEP_MS) -> np.ndarray:
    frame = SAMPLE_RATE * TRIM_FRAME_MS // 1000
    n_frames = len(audio) // frame
    if n_frames == 0:
        return audio if rms_db(audio) > threshold_db else audio[:0]
    frames = audio[: n_frames * frame].reshape(n_frames, frame)
    loud = [rms_db(f) > threshold_db for f in frames]
    if not any(loud):
        return audio[:0]
    first = loud.index(True)
    last = n_frames - 1 - loud[::-1].index(True)
    keep = SAMPLE_RATE * keep_ms // 1000
    start = max(0, first * frame - keep)
    end = min(len(audio), (last + 1) * frame + keep)
    return audio[start:end]


def expected_seconds(text: str) -> float:
    return len(text) / CHARS_PER_SECOND


def validate(audio: np.ndarray, text: str) -> str | None:
    if rms_db(audio) <= SILENCE_FLOOR_DB:
        return "silent"
    if len(text) < SHORT_TEXT:
        return None
    seconds = len(audio) / SAMPLE_RATE
    expected = expected_seconds(text)
    if seconds < MIN_RATIO * expected:
        return "too_short"
    if seconds > MAX_RATIO * expected:
        return "too_long"
    return None


def concat(parts: list[np.ndarray]) -> np.ndarray:
    if not parts:
        return silence(0)
    return np.concatenate([p.astype(np.float32) for p in parts])


def write_wav(path: Path, audio: np.ndarray) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.clip(audio, -1.0, 1.0), SAMPLE_RATE, subtype="PCM_16")


def read_wav(path: Path) -> np.ndarray:
    data, rate = sf.read(str(path), dtype="float32", always_2d=False)
    if data.ndim > 1:
        data = data.mean(axis=1).astype(np.float32)
    if rate != SAMPLE_RATE:
        raise FfmpegError(f"{path}: expected {SAMPLE_RATE} Hz, got {rate}")
    return data


def whole_path(path: Path | str) -> str:
    """A path as ffmpeg and ffprobe must be given it: whole. Relative, `my:book/...` or `take:1.wav` is read as a
    protocol, and `-book/...` (what `./-book/...` becomes) or `-take.wav` as an option."""
    return str(Path(path).absolute())


def require_ffmpeg() -> None:
    for exe in ("ffmpeg", "ffprobe"):
        if shutil.which(exe) is None:
            raise FfmpegError(f"{exe} not found on PATH (brew install ffmpeg)")


def run_ffmpeg(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Run ffmpeg with these arguments, in the folder `cwd` when one is given."""
    require_ffmpeg()
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", *args]
    proc = subprocess.run(cmd, text=True, capture_output=True, cwd=cwd)
    if proc.returncode != 0:
        last = (proc.stderr.strip().splitlines() or ["ffmpeg failed"])[-1]
        raise FfmpegError(last)
    return proc


def wav_to_mp3(wav: Path, mp3: Path) -> None:
    Path(mp3).parent.mkdir(parents=True, exist_ok=True)
    run_ffmpeg(["-i", whole_path(wav), "-vn", "-c:a", "libmp3lame", "-b:a", "96k", "-ac", "1", whole_path(mp3)])


def wav_to_aac(wav: Path, m4a: Path) -> None:
    Path(m4a).parent.mkdir(parents=True, exist_ok=True)
    run_ffmpeg(["-i", whole_path(wav), "-vn", "-c:a", "aac", "-b:a", "96k", "-ar", str(SAMPLE_RATE), "-ac", "1", "-movflags", "+faststart", whole_path(m4a)])


def duration_seconds(path: Path) -> float:
    require_ffmpeg()
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", whole_path(path)],
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise FfmpegError(f"ffprobe failed on {path}")
    return float(proc.stdout.strip())
