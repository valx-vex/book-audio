import shutil
from pathlib import Path

import pytest
from book_audio import settings
from book_audio.audio import tone, wav_to_aac, wav_to_mp3, write_wav
from book_audio.settings import MODEL_IDS, PRESET_SPEAKERS, check_preset_speaker, load_book, Pauses, SettingsError


def test_a_book_toml_saved_with_a_byte_order_mark_is_read(book_folder):
    """It used to be "bad TOML … Invalid statement (at line 1, column 1)", for a mark nobody sees."""
    path = book_folder / "book.toml"
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    assert load_book(path).title == "Mini Book"


def test_load_book_resolves_paths_and_defaults(book_folder):
    book = load_book(book_folder / "book.toml")
    assert book.source == book_folder / "mini_book.md"
    assert book.voice.model_id == "mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-bf16"
    assert book.pauses == Pauses(0.15, 0.45, 1.0)
    assert book.casting[0].name == "ryan"


def test_unknown_key_is_error(book_folder):
    p = book_folder / "book.toml"
    text = p.read_text()
    p.write_text(text.replace("[voice]", "[voice]\ncolour = \"red\""))
    with pytest.raises(SettingsError, match="colour"):
        load_book(p)


def test_customvoice_requires_voice(book_folder):
    p = book_folder / "book.toml"
    text = p.read_text()
    p.write_text(text.replace('voice = "Ryan"', "# voice removed"))
    with pytest.raises(SettingsError):
        load_book(p)


def test_base_requires_reference(book_folder):
    p = book_folder / "book.toml"
    text = p.read_text()
    p.write_text(text.replace('model = "customvoice"', 'model = "base"', 1))
    with pytest.raises(SettingsError):
        load_book(p)


def test_model_id_override(book_folder):
    p = book_folder / "book.toml"
    text = p.read_text()
    p.write_text(text.replace("[voice]", '[voice]\nmodel_id = "x/y"'))
    book = load_book(p)
    assert book.voice.model_id == "x/y"


def test_missing_source_is_error(book_folder):
    p = book_folder / "book.toml"
    text = p.read_text()
    p.write_text(text.replace('source = "mini_book.md"', 'source = "nope.md"'))
    with pytest.raises(SettingsError):
        load_book(p)


NINE = "aiden, dylan, eric, ono_anna, ryan, serena, sohee, uncle_fu, vivian"


def test_the_nine_preset_voices_of_the_default_model():
    assert sorted(PRESET_SPEAKERS) == NINE.split(", ")


def test_misspelled_preset_voice_is_caught_when_the_book_is_loaded(book_folder):
    p = book_folder / "book.toml"
    p.write_text(p.read_text().replace('voice = "Ryan"', 'voice = "Rian"', 1))  # the first one is in [voice]
    with pytest.raises(SettingsError) as error:
        load_book(p)
    assert str(error.value) == f"[voice]: unknown preset speaker 'Rian'; supported: {NINE}"


def test_misspelled_preset_voice_in_a_casting_entry(book_folder):
    p = book_folder / "book.toml"
    head, _, tail = p.read_text().rpartition('voice = "Ryan"')
    p.write_text(head + 'voice = "Serenna"' + tail)
    with pytest.raises(SettingsError) as error:
        load_book(p)
    assert str(error.value) == f"[[casting]] #1: unknown preset speaker 'Serenna'; supported: {NINE}"


@pytest.mark.parametrize("name", ["ryan", "RYAN", "Uncle_Fu", "ono_anna"])
def test_preset_voice_is_accepted_whatever_the_case(book_folder, name):
    p = book_folder / "book.toml"
    p.write_text(p.read_text().replace('voice = "Ryan"', f'voice = "{name}"'))
    book = load_book(p)
    assert book.voice.voice == name and book.casting[0].voice == name


def test_a_model_id_of_your_own_is_not_checked(book_folder):
    """Another model has voices this tool cannot know: nothing is refused before that model is loaded."""
    p = book_folder / "book.toml"
    p.write_text(p.read_text().replace('voice = "Ryan"', 'model_id = "someone/other-voices"\nvoice = "Zed"'))
    book = load_book(p)
    assert book.voice.voice == "Zed" and book.voice.model_id == "someone/other-voices"
    assert book.casting[0].voice == "Zed"


def test_check_preset_speaker_alone():
    check_preset_speaker(MODEL_IDS["customvoice"], None)
    check_preset_speaker(MODEL_IDS["customvoice"], "Dylan")
    check_preset_speaker(MODEL_IDS["base"], "anything")
    check_preset_speaker("someone/other-voices", "anything")
    with pytest.raises(SettingsError, match="unknown preset speaker 'anything'"):
        check_preset_speaker(MODEL_IDS["customvoice"], "anything")


OTHER_KINDS = [("voicedesign", 'instruct = "A calm storyteller."'), ("base", 'ref_audio = "me.wav"\nref_text = "The exact words."')]


@pytest.mark.parametrize("model, lines", OTHER_KINDS)
def test_a_preset_voice_line_left_with_another_kind_of_voice_is_refused(book_folder, narrator, model, lines):
    """Someone copies the example, changes the model, and leaves voice = "ryan" behind."""
    (book_folder / "me.wav").write_bytes(b"RIFF")
    with pytest.raises(SettingsError) as error:
        load_book(narrator(f'model = "{model}"\nvoice = "ryan"\n{lines}'))
    assert str(error.value) == f"[voice]: 'voice' names a preset voice and only goes with model 'customvoice'; with model '{model}', remove the 'voice' line"


def test_a_preset_voice_line_in_a_casting_entry_of_another_kind_is_refused(book_folder):
    p = book_folder / "book.toml"
    head, _, tail = p.read_text().rpartition('model = "customvoice"')
    p.write_text(head + 'model = "voicedesign"' + tail)  # the last one is in [[casting]], which keeps voice = "Ryan"
    with pytest.raises(SettingsError) as error:
        load_book(p)
    assert str(error.value) == "[[casting]] #1: 'voice' names a preset voice and only goes with model 'customvoice'; with model 'voicedesign', remove the 'voice' line"


@pytest.mark.parametrize("model, lines", OTHER_KINDS)
def test_the_other_kinds_of_voice_load_without_a_voice_line(book_folder, narrator, model, lines):
    write_wav(book_folder / "me.wav", tone(0.5))
    book = load_book(narrator(f'model = "{model}"\n{lines}'))
    assert book.voice.model == model and book.voice.voice is None


CLONED = 'model = "base"\nref_audio = "voice/me.wav"\nref_text = "The exact words spoken in me.wav."'


def test_a_reference_recording_that_is_not_there_is_refused(book_folder, narrator):
    """The file is called me.m4a, or was never copied: said when book.toml is read, not after the model is loaded."""
    with pytest.raises(SettingsError) as error:
        load_book(narrator(CLONED))
    assert str(error.value) == f"[voice]: ref_audio not found: {book_folder / 'voice' / 'me.wav'}"


def test_a_folder_is_not_a_reference_recording(book_folder, narrator):
    (book_folder / "voice" / "me.wav").mkdir(parents=True)
    with pytest.raises(SettingsError, match="ref_audio not found"):
        load_book(narrator(CLONED))


def test_a_reference_recording_that_is_there_is_accepted(book_folder, narrator):
    write_wav(book_folder / "voice" / "me.wav", tone(0.5))
    book = load_book(narrator(CLONED))
    assert book.voice.ref_audio == book_folder / "voice" / "me.wav"


@pytest.mark.parametrize("suffix", [".m4a", ".mp3"])
def test_a_reference_recording_in_another_format_the_speech_library_reads_is_accepted(book_folder, narrator, suffix):
    """A voice memo of an iPhone is an M4A file: the speech library reads it with ffmpeg."""
    write_wav(book_folder / "voice" / "take.wav", tone(0.5))
    convert = wav_to_aac if suffix == ".m4a" else wav_to_mp3
    convert(book_folder / "voice" / "take.wav", book_folder / "voice" / f"me{suffix}")
    book = load_book(narrator(CLONED.replace("me.wav", f"me{suffix}")))
    assert book.voice.ref_audio == book_folder / "voice" / f"me{suffix}"


@pytest.mark.parametrize(
    "folder, name",
    [("", "-take.wav"), ("", "take:1.wav"), ("my:book", "me.wav"), ("-book", "me.wav")],
    ids=["leading-dash", "colon-in-the-name", "colon-in-the-folder", "leading-dash-folder"],
)
def test_a_reference_recording_is_judged_by_its_whole_path_when_the_book_is_given_by_a_relative_one(tmp_path, monkeypatch, folder, name):
    """ffprobe reads a path that starts with '-' as an option, and `take:` or `my:` at its start as a protocol. Run from
    the book's folder (`book-audio render book.toml`), the recording's path is relative: a real sound was refused."""
    shelf = tmp_path / "shelf"
    book_folder = shelf / (folder or "book")
    shutil.copytree(Path(__file__).parent / "fixtures", book_folder)
    write_wav(book_folder / name, tone(0.5))
    settings_path = book_folder / "book.toml"
    text = settings_path.read_text(encoding="utf-8")
    preset = 'model = "customvoice"\nvoice = "Ryan"\ninstruct = "warm"'  # the [voice] lines of the fixture
    assert preset in text
    settings_path.write_text(text.replace(preset, f'model = "base"\nref_audio = "{name}"\nref_text = "The exact words."', 1), encoding="utf-8")
    if folder:
        monkeypatch.chdir(shelf)
        given = Path(f"./{folder}/book.toml")
    else:
        monkeypatch.chdir(book_folder)
        given = Path("book.toml")
    book = load_book(given)
    assert not book.voice.ref_audio.is_absolute() and book.voice.ref_audio.name == name


TOP = 'title = "T"\nauthor = "A"\nlanguage = "English"\nsource = "mini_book.md"\n'
VOICE = '\n[voice]\nmodel = "customvoice"\nvoice = "ryan"\n'

WRONG_TYPES = [
    (TOP.replace('title = "T"', "title = 2026") + VOICE, "book.toml: 'title' must be text in quotes, got 2026"),
    (TOP.replace('source = "mini_book.md"', "source = 5") + VOICE, "book.toml: 'source' must be text in quotes, got 5"),
    (TOP.replace('language = "English"', "language = true") + VOICE, "book.toml: 'language' must be text in quotes, got true"),
    (TOP + "cover = 7\n" + VOICE, "book.toml: 'cover' must be text in quotes, got 7"),
    (TOP + 'chapter_heading = ""\n' + VOICE, "book.toml: 'chapter_heading' cannot be empty"),
    (TOP + "voice = 5\n", "book.toml: 'voice' must be a [voice] section, got 5"),
    (TOP + 'voice = "ryan"\n', "book.toml: 'voice' must be a [voice] section, got 'ryan'"),
    (TOP + "pauses = 5\n" + VOICE, "book.toml: 'pauses' must be a [pauses] section, got 5"),
    (TOP + 'casting = "ryan"\n' + VOICE, "book.toml: 'casting' must be a list of [[casting]] sections, got 'ryan'"),
    (TOP + "casting = [1]\n" + VOICE, "[[casting]] #1: must be a [[casting]] section, got 1"),
    (TOP + VOICE + "instruct = 3\n", "[voice]: 'instruct' must be text in quotes, got 3"),
    (TOP + VOICE.replace('voice = "ryan"', "voice = 5"), "[voice]: 'voice' must be text in quotes, got 5"),
    (TOP + VOICE.replace('model = "customvoice"', 'model = ["customvoice"]'), "[voice]: 'model' must be text in quotes, got a list"),
    (TOP + VOICE + '\n[pauses]\nsentence = "long"\n', "[pauses]: 'sentence' must be a number of seconds, zero or more, got 'long'"),
    (TOP + VOICE + "\n[pauses]\nparagraph = true\n", "[pauses]: 'paragraph' must be a number of seconds, zero or more, got true"),
    (TOP + VOICE + "\n[pauses]\nsection = -1\n", "[pauses]: 'section' must be a number of seconds, zero or more, got -1"),
    (TOP + VOICE + "\n[pauses]\nsection = inf\n", "[pauses]: 'section' must be a number of seconds, zero or more, got inf"),
    (TOP + VOICE + '\n[[casting]]\nname = 5\nmodel = "customvoice"\nvoice = "ryan"\n', "[[casting]] #1: 'name' must be text in quotes, got 5"),
]


@pytest.mark.parametrize("text, message", WRONG_TYPES, ids=[message for _, message in WRONG_TYPES])
def test_a_value_of_the_wrong_type_is_a_settings_error(book_folder, text, message):
    """Each of these used to end in a Python TypeError, one of them only after the whole book was rendered."""
    (book_folder / "book.toml").write_text(text, encoding="utf-8")
    with pytest.raises(SettingsError) as error:
        load_book(book_folder / "book.toml")
    assert str(error.value) == message


def test_whole_numbers_are_fine_for_pauses(book_folder):
    (book_folder / "book.toml").write_text(TOP + VOICE + "\n[pauses]\nsentence = 0\nsection = 2\n", encoding="utf-8")
    assert load_book(book_folder / "book.toml").pauses == Pauses(0.0, 0.45, 2.0)


def test_a_folder_given_instead_of_book_toml(book_folder, tmp_path):
    with pytest.raises(SettingsError) as error:
        load_book(book_folder)
    assert str(error.value) == f"{book_folder} is a folder: give the book.toml inside it, {book_folder / 'book.toml'}"
    (tmp_path / "empty").mkdir()
    with pytest.raises(SettingsError) as error:
        load_book(tmp_path / "empty")
    assert str(error.value) == f"{tmp_path / 'empty'} is a folder: give the path of a book.toml file"


def test_a_book_toml_that_cannot_be_read(book_folder):
    path = book_folder / "book.toml"
    path.chmod(0)
    try:
        with pytest.raises(SettingsError) as error:
            load_book(path)
    finally:
        path.chmod(0o644)
    assert str(error.value) == f"cannot read {path}: Permission denied"


def test_a_book_toml_that_is_not_utf_8_text(book_folder):
    path = book_folder / "book.toml"
    path.write_bytes(path.read_bytes().replace(b"Fixture Author", "Fixture Autrice é".encode("latin-1")))
    with pytest.raises(SettingsError) as error:
        load_book(path)
    assert str(error.value) == f"{path} is not text in UTF-8: save it again as UTF-8"


TEN = "Chinese, English, French, German, Italian, Japanese, Korean, Portuguese, Russian and Spanish"


def with_language(book_folder, language: str):
    path = book_folder / "book.toml"
    path.write_text(path.read_text().replace('language = "English"', f'language = "{language}"'))
    return path


def test_the_ten_languages_of_the_default_models():
    assert sorted(settings.LANGUAGES) == ["chinese", "english", "french", "german", "italian", "japanese", "korean", "portuguese", "russian", "spanish"]


@pytest.mark.parametrize("language", ["Français", "fr", "en", "Englsh", " English", "Slovak"])
def test_a_language_the_model_does_not_know_is_refused(book_folder, language):
    """The speech library takes an unknown word in silence and lets the model guess the language."""
    with pytest.raises(SettingsError) as error:
        load_book(with_language(book_folder, language))
    assert str(error.value) == f"book.toml: unknown language {language!r}; the speech model reads {TEN} (or \"auto\" to let it guess)"


@pytest.mark.parametrize("language", ["English", "english", "FRENCH", "Portuguese", "auto", "Auto"])
def test_a_language_of_the_model_is_accepted_whatever_the_case(book_folder, language):
    assert load_book(with_language(book_folder, language)).language == language


def test_with_models_of_your_own_the_language_is_not_checked(book_folder):
    """Another model reads languages this tool cannot know."""
    (book_folder / "book.toml").write_text(
        'title = "T"\nauthor = "A"\nlanguage = "Slovak"\nsource = "mini_book.md"\n'
        '\n[voice]\nmodel = "customvoice"\nmodel_id = "someone/other-voices"\nvoice = "Zed"\n'
        '\n[[casting]]\nname = "zed"\nmodel = "customvoice"\nmodel_id = "someone/other-voices"\nvoice = "Zed"\n'
    )
    assert load_book(book_folder / "book.toml").language == "Slovak"


def test_one_default_model_is_enough_for_the_language_to_be_checked(book_folder):
    text = (
        'title = "T"\nauthor = "A"\nlanguage = "Slovak"\nsource = "mini_book.md"\n'
        '\n[voice]\nmodel = "customvoice"\nmodel_id = "someone/other-voices"\nvoice = "Zed"\n'
    )
    (book_folder / "book.toml").write_text(text + '\n[[casting]]\nname = "ryan"\nmodel = "customvoice"\nvoice = "ryan"\n')
    with pytest.raises(SettingsError, match="unknown language 'Slovak'"):
        load_book(book_folder / "book.toml")
    # a described voice of your own is still cloned by the default Base model, which reads the language
    (book_folder / "book.toml").write_text(text.replace('model = "customvoice"', 'model = "voicedesign"').replace('voice = "Zed"', 'instruct = "low and warm"'))
    with pytest.raises(SettingsError, match="unknown language 'Slovak'"):
        load_book(book_folder / "book.toml")


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 16
HEIC = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic"  # what an iPhone photo starts with


def with_cover(book_folder, name: str, data: bytes | None):
    if data is not None:
        (book_folder / name).write_bytes(data)
    path = book_folder / "book.toml"
    path.write_text(path.read_text().replace('source = "mini_book.md"', f'source = "mini_book.md"\ncover = "{name}"'))
    return path


@pytest.mark.parametrize("name", ["cover.heic", "IMG_0042.HEIC", "cover.webp", "cover.tiff", "cover.pdf", "cover"])
def test_a_cover_that_is_not_png_or_jpeg_is_refused_by_its_name(book_folder, name):
    """An iPhone photo (HEIC) used to break the assembly with an ffmpeg message, after the whole book was rendered."""
    with pytest.raises(SettingsError) as error:
        load_book(with_cover(book_folder, name, HEIC))
    assert str(error.value) == f"book.toml: the cover must be a PNG or JPEG image (.png, .jpg or .jpeg), got {name!r}"


def test_a_cover_that_is_not_png_or_jpeg_inside_is_refused_whatever_its_name(book_folder):
    with pytest.raises(SettingsError) as error:
        load_book(with_cover(book_folder, "cover.jpg", HEIC))
    assert str(error.value) == "book.toml: the cover 'cover.jpg' is not a PNG or JPEG image, whatever its name says"


@pytest.mark.parametrize("name, data", [("cover.png", PNG), ("Cover.PNG", PNG), ("cover.jpg", JPEG), ("cover.jpeg", JPEG), ("COVER.JPG", JPEG)])
def test_png_and_jpeg_covers_are_accepted(book_folder, name, data):
    assert load_book(with_cover(book_folder, name, data)).cover == book_folder / name


def test_a_cover_that_is_not_there_yet_is_left_to_the_assembly(book_folder):
    """A missing cover is a warning in the report, not an error: the audiobook is built without it."""
    assert load_book(with_cover(book_folder, "plates/none.png", None)).cover == book_folder / "plates" / "none.png"
