"""The README is what a newcomer follows: what it shows must be accepted by the tool."""

import re
import tomllib
from pathlib import Path

from book_audio import settings
from book_audio.audio import tone, write_wav
from book_audio.cli import _parser

ROOT = Path(__file__).parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
TOML_BLOCKS = re.findall(r"```toml\n(.*?)```", README, flags=re.DOTALL)


def test_every_toml_snippet_is_valid_for_the_tool(tmp_path):
    assert len(TOML_BLOCKS) >= 5
    write_wav(tmp_path / "voice" / "me.wav", tone(0.5))  # the recording the cloned-voice snippet names
    voices = 0
    for block in TOML_BLOCKS:
        data = tomllib.loads(block)
        assert set(data) <= settings._TOP_KEYS
        if "voice" in data:
            settings._voice(data["voice"], tmp_path)  # raises SettingsError on an unknown key or a missing one
            voices += 1
        settings._casting(data.get("casting", []), tmp_path)
        assert set(data.get("pauses", {})) <= settings._PAUSE_KEYS
    assert voices >= 4  # the three kinds of voice, and the full book.toml


def test_readme_shows_each_kind_of_voice_and_each_model():
    shown = {tomllib.loads(b)["voice"]["model"] for b in TOML_BLOCKS if "voice" in tomllib.loads(b)}
    assert shown == set(settings.MODEL_IDS)
    assert settings.MODEL_IDS["customvoice"] in README
    for name in ("VoiceDesign-bf16", "Base-bf16"):
        assert name in README


def test_readme_names_every_command():
    subcommands = next(a for a in _parser()._actions if a.dest == "command").choices
    for name in subcommands:
        assert f"book-audio {name}" in README
    assert "book-audio --version" in README


def test_readme_points_at_an_example_that_exists():
    assert "book-audio all book-audio/examples/two-fables/book.toml" in README
    assert (ROOT / "examples" / "two-fables" / "book.toml").is_file()
    for line in ("brew install ffmpeg uv", "uv tool install --python 3.12 git+https://github.com/valx-vex/book-audio"):
        assert line in README


def test_readme_says_how_to_update_the_tool():
    """Tried on a git repository made from the export: after a new commit, and after a commit that moves a pin,
    `uv tool upgrade book-audio` installed the new code and the new version of the package."""
    install = README.index("## Install")
    first_book = README.index("## Your first audiobook")
    assert "uv tool upgrade book-audio" in README[install:first_book]


def test_readme_and_example_name_the_nine_preset_voices():
    example = (ROOT / "examples" / "two-fables" / "book.toml").read_text(encoding="utf-8")
    assert len(settings.PRESET_SPEAKERS) == 9
    for name in settings.PRESET_SPEAKERS:
        assert f"`{name}`" in README
        assert name in example


def test_the_speed_in_the_readme_is_the_one_measurement_we_have():
    section = README[README.index("## How long it takes") : README.index("## Commands")]
    assert "half real-time" not in README
    for needle in ("4 November 2026", "16.0 seconds", "18.5 seconds", "30 seconds"):
        assert needle in section


def test_every_heading_form_the_readme_shows_is_read(tmp_path):
    from book_audio.reader import read_book

    section = README[README.index("## How a book is read") : README.index("## How it renders")]
    shown = re.findall(r"`(# Chapter \d[^`]*)`", section)
    assert len(shown) >= 5  # a dash, a hyphen, a colon, a full stop, and a number alone
    for heading in shown:
        book = tmp_path / "book.md"
        book.write_text(f"{heading}\n\nHello world.\n", encoding="utf-8")
        assert len(read_book(book, "# Chapter ")) == 1, heading
    assert "**`chapter N appears twice`**" in README
    # the help names the message the reader really gives, shows one heading that is read and some that are not
    help_line = next(line for line in README.splitlines() if line.startswith("- **`cannot read chapter heading`**"))
    good, *bad = re.findall(r"`(# Chapter [^`]+)`", help_line)
    assert len(bad) >= 3
    book = tmp_path / "book.md"
    book.write_text(f"{good}\n\nHello world.\n", encoding="utf-8")
    assert len(read_book(book, "# Chapter ")) == 1
    for heading in bad:
        book.write_text(f"{heading}\n\nHello world.\n", encoding="utf-8")
        try:
            read_book(book, "# Chapter ")
        except ValueError as error:
            assert str(error).startswith("cannot read chapter heading")
        else:
            raise AssertionError(f"the README says {heading!r} is not read, and it is")


def test_readme_names_the_languages_the_tool_accepts():
    section = README[README.index("## book.toml") : README.index("## How a book is read")]
    for name in settings.LANGUAGES:
        assert name.capitalize() in section
    assert "**`unknown language`**" in README


def test_readme_says_the_versions_are_fixed():
    install = README[README.index("## Install") : README.index("## Your first audiobook")]
    assert "The version of each package is fixed by the project" in install


def test_readme_says_how_much_room_a_book_takes_as_a_measurement():
    """Ten gigabytes were for the models only. The folder of the book grows with the audio, and nothing said so."""
    needs = README[README.index("## What you need") : README.index("## Install")]
    for needle in ("1.1 GB", "2 hours 27 minutes", "half a gigabyte for each hour", "one measurement"):
        assert needle in needs, needle
    written = README[README.index("## What is written in the book folder") : README.index("## When something goes wrong")]
    assert "`.book-audio` folder can be deleted" in written


def test_readme_says_the_path_warning_of_uv_can_be_ignored_for_the_app():
    """On a new Mac, `uv tool install` ends with a warning: ~/.local/bin is not on the PATH, run
    `uv tool update-shell`. The Narrateur app finds the engine in ~/.local/bin all the same, so somebody who
    installs the engine only for the app can ignore it; the command is only needed to type `book-audio`."""
    install = README[README.index("## Install") : README.index("## Your first audiobook")]
    paragraph = next((p for p in install.split("\n\n") if "not on your PATH" in p), "")
    for needle in ("`~/.local/bin`", "ignore that warning", "Narrateur", "`uv tool update-shell`", "only needed to type `book-audio`"):
        assert needle in paragraph, needle
    # what to do when the shell does not find the command is still said in the same place
    assert "command not found: book-audio" in paragraph
