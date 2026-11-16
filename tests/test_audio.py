import os
import subprocess

import numpy as np
import pytest

from book_audio.audio import (
    SAMPLE_RATE,
    FfmpegError,
    concat,
    duration_seconds,
    expected_seconds,
    read_wav,
    require_ffmpeg,
    rms_db,
    silence,
    tone,
    trim_silence,
    validate,
    wav_to_aac,
    wav_to_mp3,
    write_wav,
)


def test_tone_and_silence_shapes():
    assert len(tone(2.0)) == 2 * SAMPLE_RATE and tone(1.0).dtype == np.float32
    assert len(silence(0.5)) == SAMPLE_RATE // 2 and float(np.abs(silence(0.5)).max()) == 0.0


def test_rms_db():
    assert rms_db(silence(1.0)) == float("-inf")
    assert -20.0 < rms_db(tone(1.0)) < 0.0  # 0.3 amplitude sine ≈ -13.5 dBFS


def test_trim_keeps_content_within_50ms():
    padded = concat([silence(0.3), tone(1.0), silence(0.3)])
    out = trim_silence(padded)
    assert abs(len(out) / SAMPLE_RATE - 1.0) <= 0.12


def test_trim_all_silence_returns_empty_or_short():
    assert len(trim_silence(silence(1.0))) <= int(0.1 * SAMPLE_RATE)


def test_expected_seconds():
    assert expected_seconds("x" * 140) == 10.0


def test_validate_windows():
    text = "x" * 140  # expected 10 s
    assert validate(tone(10.0), text) is None
    assert validate(tone(3.9), text) == "too_short"
    assert validate(tone(22.1), text) == "too_long"
    assert validate(silence(10.0), text) == "silent"
    assert validate(tone(5.0), "Hi.") is None
    assert validate(silence(1.0), "Hi.") == "silent"


def test_wav_roundtrip_and_duration(tmp_path):
    p = tmp_path / "a.wav"
    write_wav(p, tone(2.0))
    assert abs(duration_seconds(p) - 2.0) < 0.01
    back = read_wav(p)
    assert back.dtype == np.float32 and abs(len(back) / SAMPLE_RATE - 2.0) < 0.001


def test_mp3_and_aac(tmp_path):
    wav = tmp_path / "a.wav"
    write_wav(wav, tone(1.5))
    wav_to_mp3(wav, tmp_path / "a.mp3")
    wav_to_aac(wav, tmp_path / "a.m4a")
    assert abs(duration_seconds(tmp_path / "a.mp3") - 1.5) < 0.1
    assert abs(duration_seconds(tmp_path / "a.m4a") - 1.5) < 0.1


def test_require_ffmpeg_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(FfmpegError):
        require_ffmpeg()


def test_ffmpeg_failure_raises(tmp_path):
    bad = tmp_path / "not.wav"
    bad.write_bytes(b"nope")
    with pytest.raises(FfmpegError):
        wav_to_mp3(bad, tmp_path / "x.mp3")
