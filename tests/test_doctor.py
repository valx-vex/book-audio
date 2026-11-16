"""book-audio doctor: says whether the machine is ready, and never loads or downloads anything."""

import subprocess
import sys
from collections import namedtuple
from pathlib import Path

import pytest

import book_audio.doctor as doctor_mod
from book_audio.cli import main
from book_audio.doctor import hf_cache_dir
from book_audio.settings import MODEL_IDS

Usage = namedtuple("Usage", "total used free")
GB = 1000**3


@pytest.fixture
def healthy(monkeypatch, tmp_path):
    """A machine where everything is in place: both tools, Apple Silicon, plenty of room, an empty model cache."""
    cache = tmp_path / "hf" / "hub"
    cache.mkdir(parents=True)
    for name in ("HF_HOME", "HUGGINGFACE_HUB_CACHE", "XDG_CACHE_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    monkeypatch.setattr(doctor_mod.shutil, "which", lambda exe: f"/opt/tools/bin/{exe}")
    monkeypatch.setattr(doctor_mod.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(doctor_mod.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(doctor_mod.platform, "mac_ver", lambda: ("15.1", ("", "", ""), "arm64"))
    monkeypatch.setattr(doctor_mod.shutil, "disk_usage", lambda path: Usage(500 * GB, 300 * GB, 200 * GB))
    return cache


def test_doctor_all_good_exit_0(healthy, capsys):
    assert main(["doctor"]) == 0
    out = capsys.readouterr()
    assert out.err == ""
    assert "/opt/tools/bin/ffmpeg" in out.out and "/opt/tools/bin/ffprobe" in out.out
    assert "Apple Silicon Mac" in out.out and "macOS 15.1" in out.out
    assert str(healthy) in out.out  # where the Hugging Face cache is
    assert "200.0 GB" in out.out
    assert "WARNING" not in out.out and "PROBLEM" not in out.out and "MISSING" not in out.out
    assert out.out.rstrip().endswith("Ready.")


def test_doctor_names_the_models_of_each_kind_of_voice(healthy, capsys):
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    for model_id in MODEL_IDS.values():
        assert model_id in out
    assert "about 4.5 GB each" in out
    kinds = {kind: models for kind, _, models in doctor_mod.VOICE_KINDS}
    assert kinds == {"customvoice": ("customvoice",), "voicedesign": ("voicedesign", "base"), "base": ("base",)}
    section = out[out.index("voicedesign") : out.index("\n  base")]
    assert "2 models" in section and MODEL_IDS["voicedesign"] in section and MODEL_IDS["base"] in section
    assert out.count("not downloaded yet") == 4 and "found in the cache" not in out


def cached(cache: Path, model_id: str) -> Path:
    """A model folder laid out as huggingface_hub leaves it after a complete download: the files are in blobs/,
    and a snapshot folder links to them."""
    folder = cache / ("models--" + model_id.replace("/", "--"))
    (folder / "blobs").mkdir(parents=True)
    snapshot = folder / "snapshots" / "0123abcd"
    snapshot.mkdir(parents=True)
    for name, blob in (("config.json", "c0ffee"), ("model.safetensors", "beef")):
        (folder / "blobs" / blob).write_bytes(b"{}")
        (snapshot / name).symlink_to(Path("..") / ".." / "blobs" / blob)
    return folder


def model_line(out: str, name: str) -> str:
    return next(line for line in out.splitlines() if name in line)


def test_doctor_sees_a_model_already_in_the_cache(healthy, capsys):
    cached(healthy, MODEL_IDS["base"])
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert out.count("found in the cache") == 2  # base is listed under voicedesign and under base
    assert out.count("not downloaded yet") == 2


def test_doctor_says_incomplete_for_a_download_that_was_interrupted(healthy, capsys):
    """huggingface_hub writes a file as blobs/<hash>.incomplete until it is whole. The folder alone proves nothing."""
    folder = healthy / "models--mlx-community--Qwen3-TTS-12Hz-1.7B-CustomVoice-bf16"
    (folder / "blobs").mkdir(parents=True)
    (folder / "blobs" / "abc.incomplete").write_bytes(b"the first megabytes")
    assert main(["doctor"]) == 0
    out = capsys.readouterr()
    line = model_line(out.out, "CustomVoice")
    assert "incomplete" in line and "run the same command again" in line
    assert "found in the cache" not in out.out and out.out.count("not downloaded yet") == 3
    assert out.err == "" and out.out.rstrip().endswith("Ready.")  # nothing to repair by hand: the download resumes


def test_doctor_says_incomplete_while_one_file_is_still_missing(healthy, capsys):
    folder = cached(healthy, MODEL_IDS["customvoice"])
    (folder / "blobs" / "9999.incomplete").write_bytes(b"another file, half way")
    assert main(["doctor"]) == 0
    assert "incomplete" in model_line(capsys.readouterr().out, "CustomVoice")


@pytest.mark.parametrize("damage", ["empty folder", "no weights", "weights link to nothing"])
def test_doctor_says_incomplete_when_the_weights_are_not_there(healthy, capsys, damage):
    if damage == "empty folder":
        (healthy / "models--mlx-community--Qwen3-TTS-12Hz-1.7B-CustomVoice-bf16").mkdir()
    else:
        folder = cached(healthy, MODEL_IDS["customvoice"])
        if damage == "no weights":
            (folder / "snapshots" / "0123abcd" / "model.safetensors").unlink()
        else:
            (folder / "blobs" / "beef").unlink()
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "incomplete" in model_line(out, "CustomVoice") and "found in the cache" not in out


@pytest.mark.parametrize("missing", ["ffmpeg", "ffprobe"])
def test_doctor_missing_tool_exit_3(healthy, monkeypatch, capsys, missing):
    monkeypatch.setattr(doctor_mod.shutil, "which", lambda exe: None if exe == missing else f"/opt/tools/bin/{exe}")
    assert main(["doctor"]) == 3
    out = capsys.readouterr()
    line = next(l for l in out.out.splitlines() if "MISSING" in l)
    assert missing in line and "brew install ffmpeg" in line
    assert out.err.startswith("book-audio: ") and missing in out.err
    assert "Not ready" in out.out and "Ready." not in out.out


def test_doctor_with_an_empty_path_exit_3(healthy, monkeypatch, tmp_path, capsys):
    monkeypatch.undo()  # the real shutil.which, against a PATH with nothing on it
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("HF_HUB_CACHE", str(healthy))
    assert main(["doctor"]) == 3
    assert capsys.readouterr().out.count("MISSING") == 2


def test_doctor_warns_under_10_gb_free_but_exits_0(healthy, monkeypatch, capsys):
    monkeypatch.setattr(doctor_mod.shutil, "disk_usage", lambda path: Usage(500 * GB, 494 * GB, 6 * GB))
    assert main(["doctor"]) == 0
    out = capsys.readouterr()
    line = next(l for l in out.out.splitlines() if "WARNING" in l)
    assert "6.0 GB" in line and "10 GB" in line
    assert "1 warning" in out.out and out.err == ""


def test_doctor_no_warning_at_exactly_10_gb(healthy, monkeypatch, capsys):
    monkeypatch.setattr(doctor_mod.shutil, "disk_usage", lambda path: Usage(500 * GB, 490 * GB, 10 * GB))
    assert main(["doctor"]) == 0
    assert "WARNING" not in capsys.readouterr().out


@pytest.mark.parametrize("system, machine", [("Darwin", "x86_64"), ("Linux", "x86_64"), ("Linux", "arm64")])
def test_doctor_not_an_apple_silicon_mac_exit_4(healthy, monkeypatch, capsys, system, machine):
    monkeypatch.setattr(doctor_mod.platform, "system", lambda: system)
    monkeypatch.setattr(doctor_mod.platform, "machine", lambda: machine)
    assert main(["doctor"]) == 4
    out = capsys.readouterr()
    line = next(l for l in out.out.splitlines() if "PROBLEM" in l)
    assert "Apple Silicon" in line and machine in line
    assert out.err.startswith("book-audio: ") and "Apple Silicon" in out.err


def test_doctor_missing_ffmpeg_wins_over_the_machine(healthy, monkeypatch, capsys):
    monkeypatch.setattr(doctor_mod.shutil, "which", lambda exe: None)
    monkeypatch.setattr(doctor_mod.platform, "machine", lambda: "x86_64")
    assert main(["doctor"]) == 3
    assert "3 problems" in capsys.readouterr().out


def test_doctor_warns_on_an_old_macos(healthy, monkeypatch, capsys):
    monkeypatch.setattr(doctor_mod.platform, "mac_ver", lambda: ("13.6.1", ("", "", ""), "arm64"))
    assert main(["doctor"]) == 0
    line = next(l for l in capsys.readouterr().out.splitlines() if "WARNING" in l)
    assert "13.6.1" in line and "macOS 14" in line


def test_doctor_creates_nothing_when_the_cache_does_not_exist_yet(healthy, monkeypatch, tmp_path, capsys):
    absent = tmp_path / "not" / "there" / "hub"
    seen = []
    monkeypatch.setenv("HF_HUB_CACHE", str(absent))
    monkeypatch.setattr(doctor_mod.shutil, "disk_usage", lambda path: seen.append(Path(path)) or Usage(500 * GB, 300 * GB, 200 * GB))
    assert main(["doctor"]) == 0
    assert str(absent) in capsys.readouterr().out
    assert not (tmp_path / "not").exists()
    assert seen == [tmp_path]  # free space is measured on the nearest folder that exists


def test_hf_cache_dir_follows_the_hugging_face_rules(tmp_path):
    home = tmp_path / "home"
    assert hf_cache_dir({}, home) == home / ".cache" / "huggingface" / "hub"
    assert hf_cache_dir({"XDG_CACHE_HOME": "/x"}, home) == Path("/x/huggingface/hub")
    assert hf_cache_dir({"XDG_CACHE_HOME": "/x", "HF_HOME": "/h"}, home) == Path("/h/hub")
    assert hf_cache_dir({"HF_HOME": "/h", "HUGGINGFACE_HUB_CACHE": "/legacy"}, home) == Path("/legacy")
    assert hf_cache_dir({"HF_HOME": "/h", "HUGGINGFACE_HUB_CACHE": "/legacy", "HF_HUB_CACHE": "/new"}, home) == Path("/new")
    assert hf_cache_dir({"HF_HOME": "~/hf"}, home) == home / "hf" / "hub"


def test_doctor_loads_no_model_library_and_opens_no_connection(tmp_path):
    """In a fresh interpreter: no mlx, no mlx_audio, no huggingface_hub, and any socket would raise."""
    script = (
        "import socket, sys\n"
        "def refuse(*a, **k):\n"
        "    raise AssertionError('doctor opened a socket')\n"
        "socket.socket = refuse\n"
        "socket.create_connection = refuse\n"
        "from book_audio.cli import main\n"
        "main(['doctor'])\n"
        "loaded = [m for m in ('mlx', 'mlx_audio', 'huggingface_hub') if m in sys.modules]\n"
        "print('LOADED', loaded)\n"
    )
    proc = subprocess.run([sys.executable, "-c", script], text=True, capture_output=True, cwd=tmp_path)
    assert "AssertionError" not in proc.stderr and "Traceback" not in proc.stderr
    assert proc.stdout.rstrip().endswith("LOADED []")
