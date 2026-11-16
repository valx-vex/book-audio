import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from book_audio.audio import tone, write_wav
from book_audio.cli import main


def test_render_one_chapter_prints_paths(book_folder, capsys):
    assert main(["render", str(book_folder / "book.toml"), "--chapter", "1"]) == 0
    out = capsys.readouterr()
    assert "01_the-quiet-year-at-harrow-mill.wav" in out.out and "WARNING" not in out.out and out.err == ""


def test_render_all_chapters(book_folder, capsys):
    assert main(["render", str(book_folder / "book.toml")]) == 0
    out = capsys.readouterr().out
    assert "01_the-quiet-year-at-harrow-mill.wav" in out and "11_chapter-11.wav" in out


def test_render_unknown_chapter_exit_2(book_folder, capsys):
    assert main(["render", str(book_folder / "book.toml"), "--chapter", "7"]) == 2
    assert capsys.readouterr().err.startswith("book-audio: ")


def test_bad_toml_exit_2(book_folder, capsys):
    p = book_folder / "book.toml"
    p.write_text(p.read_text().replace("[voice]", '[voice]\ncolour = "red"'))
    assert main(["render", str(p)]) == 2
    assert "colour" in capsys.readouterr().err


def test_missing_settings_exit_2(tmp_path, capsys):
    assert main(["render", str(tmp_path / "nope.toml")]) == 2


def test_missing_ffmpeg_exit_3(book_folder, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert main(["render", str(book_folder / "book.toml")]) == 3
    assert "ffmpeg" in capsys.readouterr().err


def test_backend_crash_exit_4(book_folder, capsys, monkeypatch):
    import book_audio.cli as cli_mod
    from book_audio.backend import BackendError

    class CrashBackend:
        def generate(self, text):
            raise BackendError("fake backend crash")

    # the reader strips [[...]] as wiki-links, so the crash is injected through the backend factory
    monkeypatch.setattr(cli_mod, "make_backend", lambda voice, language: CrashBackend())
    assert main(["render", str(book_folder / "book.toml")]) == 4
    assert capsys.readouterr().err.startswith("book-audio: ")


def test_casting_writes_index(book_folder, tmp_path, capsys):
    (tmp_path / "p.txt").write_text("A paragraph for the casting. Another one.")
    assert main(["casting", str(book_folder / "book.toml"), "--text", str(tmp_path / "p.txt"), "--out", str(tmp_path / "cast")]) == 0
    assert (tmp_path / "cast" / "ryan.wav").exists()
    index = (tmp_path / "cast" / "INDEX.md").read_text()
    assert "ryan" in index and "customvoice" in index


def test_a_casting_paragraph_saved_with_a_byte_order_mark_is_read_without_it(book_folder, monkeypatch, capsys):
    import book_audio.cli as cli_mod
    from book_audio.backend import FakeBackend

    heard: list[str] = []

    class Listening(FakeBackend):
        def generate(self, text):
            heard.append(text)
            return super().generate(text)

    monkeypatch.setattr(cli_mod, "make_backend", lambda voice, language: Listening())
    paragraph = book_folder / "p.txt"
    paragraph.write_bytes("\ufeffA paragraph for the casting. Another one.".encode("utf-8"))
    assert main(["casting", str(book_folder / "book.toml"), "--text", str(paragraph)]) == 0
    assert heard and not any("\ufeff" in text for text in heard)


def test_assemble_without_render_exit_2(book_folder, capsys):
    assert main(["assemble", str(book_folder / "book.toml")]) == 2


def test_all_renders_and_assembles(book_folder, capsys):
    assert main(["all", str(book_folder / "book.toml")]) == 0
    out = capsys.readouterr().out
    assert "01_the-quiet-year-at-harrow-mill.wav" in out and out.strip().endswith(".m4b")
    assert (book_folder / "audio" / "Mini Book.m4b").exists()


def test_unparsable_heading_exit_2(book_folder, capsys):
    (book_folder / "mini_book.md").write_text("# Chapter Three\n\nText.\n", encoding="utf-8")
    assert main(["render", str(book_folder / "book.toml")]) == 2
    err = capsys.readouterr().err
    assert err.startswith("book-audio: cannot read chapter heading '# Chapter Three': ") and err.count("\n") == 1


@pytest.mark.parametrize("heading", ["# Chapter 1: The Beginning", "# Chapter 1. The Beginning"])
def test_a_colon_or_a_full_stop_after_the_number_is_a_heading_too(book_folder, capsys, heading):
    (book_folder / "mini_book.md").write_text(f"{heading}\n\nText of the chapter.\n", encoding="utf-8")
    assert main(["render", str(book_folder / "book.toml")]) == 0
    out = capsys.readouterr()
    assert out.err == "" and out.out.strip().endswith("01_the-beginning.wav")


@pytest.mark.parametrize("command", ["all", "render", "assemble"])
def test_duplicate_chapter_number_exit_2_and_nothing_is_rendered(book_folder, capsys, command):
    (book_folder / "mini_book.md").write_text("# Chapter 1\n\nThe first chapter has a long first paragraph.\n\n# Chapter 1\n\nShort.\n", encoding="utf-8")
    assert main([command, str(book_folder / "book.toml")]) == 2
    out = capsys.readouterr()
    assert out.out == ""
    assert out.err == "book-audio: chapter 1 appears twice in mini_book.md: each chapter needs its own number\n"
    assert not (book_folder / "audio").exists() and not (book_folder / ".book-audio").exists()


def test_version_flag_prints_the_package_version(capsys):
    import tomllib
    from importlib import metadata

    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    out = capsys.readouterr().out
    assert out == "book-audio 1.0.0\n"
    declared = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    assert out == f"book-audio {metadata.version('book-audio')}\n" == f"book-audio {declared}\n"


def test_all_with_a_relative_path_to_book_toml(book_folder, monkeypatch, capsys):
    monkeypatch.chdir(book_folder.parent)
    assert main(["all", f"{book_folder.name}/book.toml"]) == 0
    assert capsys.readouterr().err == ""
    assert (book_folder / "audio" / "Mini Book.m4b").exists()


@pytest.mark.parametrize("folder", ["my:book", "-book"])
def test_all_with_a_relative_path_whose_folder_ffmpeg_could_misread(tmp_path, monkeypatch, capsys, folder):
    """Given by a relative path, `my:book/...` was read by ffmpeg as the protocol `my:`, and `./-book/...` (which
    becomes `-book/...`) as an option: exit 3 after the render, or before it. The book has a cover, which goes to
    ffmpeg too."""
    shelf = tmp_path / "shelf"
    moved = shelf / folder
    shutil.copytree(Path(__file__).parent / "fixtures", moved)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=navy:s=64x64:d=1", "-frames:v", "1", str(moved / "cover.png")], check=True)
    path = moved / "book.toml"
    path.write_text(path.read_text().replace('source = "mini_book.md"', 'source = "mini_book.md"\ncover = "cover.png"'))
    monkeypatch.chdir(shelf)
    assert main(["all", f"./{folder}/book.toml"]) == 0
    assert capsys.readouterr().err == ""
    m4b = moved / "audio" / "Mini Book.m4b"
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(m4b)], capture_output=True, text=True)
    video = [s for s in json.loads(probe.stdout)["streams"] if s["codec_type"] == "video"]
    assert len(video) == 1 and video[0]["disposition"]["attached_pic"] == 1  # the cover is in


def test_misspelled_preset_voice_exit_2_before_anything_else(book_folder, monkeypatch, tmp_path, capsys):
    p = book_folder / "book.toml"
    p.write_text(p.read_text().replace('voice = "Ryan"', 'voice = "Rian"', 1))
    monkeypatch.setenv("PATH", str(tmp_path))  # not even ffmpeg is looked for
    assert main(["all", str(p)]) == 2
    err = capsys.readouterr().err
    assert err == "book-audio: [voice]: unknown preset speaker 'Rian'; supported: aiden, dylan, eric, ono_anna, ryan, serena, sohee, uncle_fu, vivian\n"


@pytest.mark.parametrize("model, lines", [("voicedesign", 'instruct = "A calm storyteller."'), ("base", 'ref_audio = "me.wav"\nref_text = "The exact words."')])
def test_a_preset_voice_line_left_with_another_kind_of_voice_exit_2_before_any_load(book_folder, narrator, model_loads, capsys, model, lines):
    (book_folder / "me.wav").write_bytes(b"RIFF")
    assert main(["all", str(narrator(f'model = "{model}"\nvoice = "ryan"\n{lines}'))]) == 2
    assert model_loads == []  # nothing was loaded, so nothing would have been downloaded
    assert capsys.readouterr().err == (
        f"book-audio: [voice]: 'voice' names a preset voice and only goes with model 'customvoice'; with model '{model}', remove the 'voice' line\n"
    )


def test_a_missing_reference_recording_exit_2_before_any_load(book_folder, narrator, model_loads, capsys):
    path = narrator('model = "base"\nref_audio = "voice/me.wav"\nref_text = "The exact words."')
    assert main(["all", str(path)]) == 2
    assert model_loads == []
    assert capsys.readouterr().err == f"book-audio: [voice]: ref_audio not found: {book_folder / 'voice' / 'me.wav'}\n"


def _unreadable(path):
    path.write_bytes(b"RIFF")
    path.chmod(0)


@pytest.mark.parametrize(
    "make, said",
    [
        (_unreadable, "ref_audio cannot be read"),
        (lambda path: path.write_bytes(b""), "ref_audio is empty"),
        (lambda path: path.write_bytes(b"RIFF"), "ref_audio is not a sound recording (WAV, MP3, M4A, FLAC...)"),  # a header and nothing else
        (lambda path: path.write_text("The exact words spoken in me.wav.\n"), "ref_audio is not a sound recording (WAV, MP3, M4A, FLAC...)"),
        (lambda path: path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64), "ref_audio is not a sound recording (WAV, MP3, M4A, FLAC...)"),
        (lambda path: write_wav(path, tone(0)), "ref_audio is not a sound recording (WAV, MP3, M4A, FLAC...)"),  # a WAV of no length
    ],
    ids=["unreadable", "empty", "wav-header-only", "text", "png", "wav-of-no-length"],
)
def test_a_reference_recording_that_cannot_be_used_exit_2_before_any_load(book_folder, narrator, model_loads, capsys, make, said):
    """Without this check the model is downloaded (4.5 GB the first time) and loaded, then fails on the recording."""
    recording = book_folder / "voice" / "me.wav"
    recording.parent.mkdir()
    make(recording)
    try:
        assert main(["all", str(narrator('model = "base"\nref_audio = "voice/me.wav"\nref_text = "The exact words."'))]) == 2
    finally:
        recording.chmod(0o644)
    assert model_loads == []
    err = capsys.readouterr().err
    assert one_line(err) and err.startswith(f"book-audio: [voice]: {said}: ") and err.rstrip().endswith(str(recording))
    assert not (book_folder / "audio").exists()


def test_without_ffprobe_a_recording_is_not_judged_and_the_run_stops_on_ffmpeg_before_any_load(book_folder, narrator, model_loads, monkeypatch, tmp_path, capsys):
    recording = book_folder / "voice" / "me.wav"
    recording.parent.mkdir()
    recording.write_bytes(b"RIFF")
    monkeypatch.setenv("PATH", str(tmp_path / "nothing-here"))
    assert main(["all", str(narrator('model = "base"\nref_audio = "voice/me.wav"\nref_text = "The exact words."'))]) == 3
    assert model_loads == []
    assert capsys.readouterr().err == "book-audio: ffmpeg not found on PATH (brew install ffmpeg)\n"


def one_line(err: str) -> bool:
    """What the README promises for every error: one line on stderr that starts with `book-audio: `."""
    return err.startswith("book-audio: ") and err.count("\n") == 1 and "Traceback" not in err


@pytest.mark.parametrize("name", ["../escape", "a/b", "sub\\name", "..", "two..dots", "line\nbreak", "line\rbreak", "zero\u0000byte", "."])
def test_a_casting_name_that_would_leave_its_folder_or_break_a_line_exit_2_before_any_load(book_folder, model_loads, capsys, name):
    """The name of a [[casting]] entry becomes a file name in casting/: "../escape" wrote escape.wav next to book.toml."""
    path = book_folder / "book.toml"
    path.write_text(path.read_text().replace('name = "ryan"', "name = " + json.dumps(name)))
    text = book_folder / "p.txt"
    text.write_text("A paragraph for the casting.")
    for command in (["casting", str(path), "--text", str(text)], ["all", str(path)]):
        assert main(command) == 2
        err = capsys.readouterr().err
        assert one_line(err) and err.startswith("book-audio: [[casting]] #1: 'name' becomes a file name in casting/")
    assert model_loads == []
    assert sorted(p.name for p in book_folder.iterdir()) == ["book.toml", "mini_book.md", "p.txt"]  # nothing written


def test_a_folder_given_instead_of_book_toml_exit_2(book_folder, capsys):
    """She completes the path with Tab and stops at the folder."""
    assert main(["all", str(book_folder)]) == 2
    err = capsys.readouterr().err
    assert one_line(err) and "is a folder" in err and str(book_folder / "book.toml") in err


def test_an_unreadable_book_toml_exit_2(book_folder, capsys):
    path = book_folder / "book.toml"
    path.chmod(0)
    try:
        assert main(["all", str(path)]) == 2
    finally:
        path.chmod(0o644)
    assert capsys.readouterr().err == f"book-audio: cannot read {path}: Permission denied\n"


@pytest.mark.parametrize("line", ['title = 2026', 'author = 5', 'source = 5', 'language = 5'])
def test_a_value_of_the_wrong_type_exit_2(book_folder, capsys, line):
    path = book_folder / "book.toml"
    key = line.split(" = ")[0]
    text = "\n".join(line if row.startswith(f"{key} = ") else row for row in path.read_text().splitlines())
    path.write_text(text + "\n")
    assert main(["all", str(path)]) == 2
    err = capsys.readouterr().err
    assert one_line(err) and f"'{key}' must be text in quotes" in err
    assert not (book_folder / "audio").exists()  # said before anything is rendered


@pytest.mark.parametrize("top", ["voice = 5", "pauses = 5"])
def test_a_plain_value_where_a_section_is_expected_exit_2(book_folder, capsys, top):
    key = top.split(" = ")[0]
    voice = "" if key == "voice" else '\n[voice]\nmodel = "customvoice"\nvoice = "ryan"\n'
    (book_folder / "book.toml").write_text(f'title = "T"\nauthor = "A"\nlanguage = "English"\nsource = "mini_book.md"\n{top}\n{voice}')
    assert main(["all", str(book_folder / "book.toml")]) == 2
    assert capsys.readouterr().err == f"book-audio: book.toml: '{key}' must be a [{key}] section, got 5\n"


def test_an_unreadable_book_exit_2(book_folder, capsys):
    source = book_folder / "mini_book.md"
    source.chmod(0)
    try:
        assert main(["render", str(book_folder / "book.toml")]) == 2
    finally:
        source.chmod(0o644)
    assert capsys.readouterr().err == f"book-audio: Permission denied: {source}\n"


def test_a_book_that_is_not_utf_8_text_exit_2(book_folder, capsys):
    (book_folder / "mini_book.md").write_bytes("# Chapter 1 - Été\n\nUn été.\n".encode("latin-1"))
    assert main(["render", str(book_folder / "book.toml")]) == 2
    assert capsys.readouterr().err == "book-audio: mini_book.md is not text in UTF-8: save it again as UTF-8\n"


def test_a_misspelled_language_exit_2_before_any_load(book_folder, model_loads, capsys):
    path = book_folder / "book.toml"
    path.write_text(path.read_text().replace('language = "English"', 'language = "Français"'))
    assert main(["all", str(path)]) == 2
    assert model_loads == []
    err = capsys.readouterr().err
    assert one_line(err) and "unknown language 'Français'" in err and "French" in err


def test_a_heic_cover_exit_2_before_anything_is_rendered(book_folder, capsys):
    (book_folder / "cover.heic").write_bytes(b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic")
    path = book_folder / "book.toml"
    path.write_text(path.read_text().replace('source = "mini_book.md"', 'source = "mini_book.md"\ncover = "cover.heic"'))
    assert main(["all", str(path)]) == 2
    err = capsys.readouterr().err
    assert err == "book-audio: book.toml: the cover must be a PNG or JPEG image (.png, .jpg or .jpeg), got 'cover.heic'\n"
    assert not (book_folder / "audio").exists() and not (book_folder / ".book-audio").exists()


INTERRUPTED = "book-audio: interrupted. Run the same command again to continue: the sentences already rendered are kept.\n"


def test_ctrl_c_during_a_render_is_one_line_and_exit_130(book_folder, capsys, monkeypatch):
    import book_audio.cli as cli_mod

    class Interrupted:
        def generate(self, text):
            raise KeyboardInterrupt

    monkeypatch.setattr(cli_mod, "make_backend", lambda voice, language: Interrupted())
    try:
        code = main(["all", str(book_folder / "book.toml")])
    except KeyboardInterrupt:
        pytest.fail("Ctrl-C left the program as a Python traceback")
    assert code == 130
    assert capsys.readouterr().err == INTERRUPTED


def test_ctrl_c_in_a_real_process(book_folder):
    """As the shell sees it: the exit code of a program stopped by Ctrl-C, and no traceback on the screen."""
    script = (
        "import sys\n"
        "import book_audio.cli as cli\n"
        "class Interrupted:\n"
        "    def generate(self, text):\n"
        "        raise KeyboardInterrupt\n"
        "cli.make_backend = lambda voice, language: Interrupted()\n"
        "sys.exit(cli.main(['render', sys.argv[1]]))\n"
    )
    proc = subprocess.run([sys.executable, "-c", script, str(book_folder / "book.toml")], text=True, capture_output=True)
    assert proc.returncode == 130
    assert proc.stderr == INTERRUPTED


def _entry_point() -> str:
    """The function an installer's wrapper calls, as pyproject.toml names it."""
    target = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text(encoding="utf-8"))["project"]["scripts"]["book-audio"]
    module, function = target.split(":")
    return f"import sys\nfrom {module} import {function} as main\nsys.exit(main())\n"


@pytest.mark.parametrize(
    "args, said",
    [(["--version"], "book-audio: interrupted.\n"), (["render", "book.toml"], INTERRUPTED), (["doctor"], "book-audio: interrupted.\n")],
)
def test_ctrl_c_while_the_command_is_still_starting_is_one_line_and_exit_130(tmp_path, args, said):
    """The command line imports numpy, soundfile and the rest before it runs: a Ctrl-C in that moment came out as a
    Python traceback. Here the import of soundfile raises the KeyboardInterrupt that Ctrl-C would raise there."""
    shadow = tmp_path / "shadow"
    shadow.mkdir()
    (shadow / "soundfile.py").write_text("raise KeyboardInterrupt\n")
    env = {**os.environ, "PYTHONPATH": str(shadow)}
    proc = subprocess.run([sys.executable, "-c", _entry_point(), *args], text=True, capture_output=True, env=env, cwd=tmp_path)
    assert proc.returncode == 130, proc.stderr
    assert proc.stderr == said


def test_ctrl_c_outside_a_render_is_one_line_too(monkeypatch, capsys):
    import book_audio.cli as cli_mod

    def interrupted():
        raise KeyboardInterrupt

    monkeypatch.setattr(cli_mod, "cmd_doctor", interrupted)
    assert main(["doctor"]) == 130
    assert capsys.readouterr().err == "book-audio: interrupted.\n"


def test_a_broken_install_is_not_reported_as_a_mistake_of_the_user(book_folder, monkeypatch):
    """A module that cannot be imported is a broken install: it must surface as it is, not as exit 2 "not implemented"."""
    import book_audio.cli as cli_mod

    def broken(book):
        raise ImportError("No module named 'something'")

    monkeypatch.setattr(cli_mod, "cmd_assemble", broken)
    with pytest.raises(ImportError):
        main(["assemble", str(book_folder / "book.toml")])
