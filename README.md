# book-audio

<kbd>beta</kbd> &nbsp;It is young. If it breaks on your machine, open an issue and tell us what you saw.

Turn a Markdown book into an audiobook, on your own Mac, with a narrator voice you choose. You get one **M4B** file with chapters (it opens in Apple Books and remembers where you stopped) and one **MP3 per chapter**.

The narrator is the open speech model **Qwen3-TTS 1.7B**, run locally through [mlx-audio](https://github.com/Blaizzy/mlx-audio). There is no account to create and no cloud service: the book is read on your Mac, and book-audio never sends your text anywhere. The only thing fetched from the internet is the speech model itself.

Prefer a window to a terminal? [Narrateur](https://github.com/valx-vex/narrateur) is a small Mac app built on this engine.

## What you need

- A Mac with Apple Silicon (M1 or later). The speech model does not run on Intel Macs.
- macOS 14 or later.
- About 10 GB of free disk space for the speech models. Each one is about 4.5 GB, and one kind of voice needs two of them.
- Room for the book itself, in its own folder. We have one measurement: a book of 2 hours 27 minutes of audio took 1.1 GB. So count about half a gigabyte for each hour of audio, on top of the models.
- [Homebrew](https://brew.sh).

## Install

```bash
brew install ffmpeg uv
uv tool install --python 3.12 git+https://github.com/valx-vex/book-audio
```

The second line installs the Python packages the tool needs (about half a gigabyte), with Python 3.12 itself if you do not have it, and gives you the `book-audio` command. The version of each package is fixed by the project: you get the ones book-audio was tested with, not whatever is newest that day. Then check the machine:

```bash
book-audio doctor
```

`doctor` only looks. It tells you whether ffmpeg is there, whether the Mac is the right kind, how much disk space is free, and which speech models each kind of voice will download. It downloads nothing itself.

At the end of the install, uv may warn that `~/.local/bin` is not on your PATH and suggest `uv tool update-shell`. If you use book-audio only through the Narrateur app, you can ignore that warning: the app finds the engine in `~/.local/bin` by itself. `uv tool update-shell` is only needed to type `book-audio` in a terminal: if the shell answers `command not found: book-audio`, run it and open a new terminal window.

To update it later, run `uv tool upgrade book-audio`: it takes the latest version of this repository, with the package versions that version fixes.

## Your first audiobook

The repository has a small example: two short fables, read by a preset voice.

```bash
git clone https://github.com/valx-vex/book-audio
book-audio all book-audio/examples/two-fables/book.toml
```

The first run downloads one speech model (about 4.5 GB) from Hugging Face. No account is needed. The speech library prints its own progress lines while it downloads and loads; that is normal. If the download is interrupted, run the same command again: the files already downloaded are kept.

When it finishes, the last line printed is the path of the audiobook: `book-audio/examples/two-fables/audio/Two Fables.m4b`, about a minute and a half of audio. Open it with Apple Books. The chapters are also there as MP3 files, in `audio/chapters/`.

To make your own book, copy the `two-fables` folder, replace `fables.md` with your text, and edit `book.toml`.

## Voices

There are three kinds of voice. You choose one in the `[voice]` section of `book.toml`.

**A preset voice** (`model = "customvoice"`). Nine voices come with the model: `serena`, `vivian`, `uncle_fu`, `ryan`, `aiden`, `ono_anna`, `sohee`, `eric`, `dylan`. You can add an `instruct` line to set the style. Downloads one model.

```toml
[voice]
model = "customvoice"
voice = "ryan"
instruct = "A calm storyteller reading aloud, warm and unhurried."
```

**A voice described in words** (`model = "voicedesign"`). You write what the narrator sounds like, and the model invents the voice. Downloads two models (about 9 GB): one to invent the voice, one to read the book with it.

```toml
[voice]
model = "voicedesign"
instruct = "A woman in her forties, low and warm, reading slowly, as if to one person."
```

A described voice would come out a little different at every sentence. So the first time, book-audio records one paragraph with it into `voice/narrator.wav` (next to `voice/reference.txt`) and then reads the whole book by cloning that recording. Delete the two files to get a new voice.

**A voice cloned from a recording** (`model = "base"`). You give a short, clean recording and the exact words spoken in it. book-audio's own references are one paragraph of up to 250 characters, about fifteen seconds; a recording of that length is a good start. Downloads one model. Only clone a voice you have the right to use: your own, or one whose owner agreed.

```toml
[voice]
model = "base"
ref_audio = "voice/me.wav"
ref_text  = "The exact words spoken in me.wav."
```

**Choosing by ear.** Add several `[[casting]]` entries to `book.toml`, put a paragraph in a text file, and run `book-audio casting book.toml --text paragraph.txt`. You get one WAV per entry in `casting/`, and an `INDEX.md` that lists them. Each `name` becomes the name of its WAV file, so it cannot be `.` or hold `/`, `\`, `..` or a line break.

```toml
[[casting]]
name = "ryan_calm"
model = "customvoice"
voice = "ryan"
instruct = "Calm and unhurried."

[[casting]]
name = "designed_low"
model = "voicedesign"
instruct = "A woman in her forties, low and warm, reading slowly."
```

## How long it takes

We have one measurement so far. On 4 November 2026, on a MacBook, with a preset voice: four sentences, 16.0 seconds of audio, rendered in 18.5 seconds, after about 30 seconds spent loading the model. So the rendering ran a little slower than the audio plays, and every run loads the model first. It is one short sample on one machine, not a benchmark.

If a render is interrupted, or if you stop it with Ctrl-C, run the same command again: every sentence already rendered is kept, and only the missing ones are computed. For a long book, `caffeinate -i book-audio all book.toml` keeps the Mac awake until it is done.

## Commands

```
book-audio doctor                                         # is this machine ready? (downloads nothing)
book-audio all      <book.toml> [--force]                 # render, then assemble
book-audio render   <book.toml> [--chapter N] [--force]   # audio/chapters/NN_<slug>.{wav,mp3,md}
book-audio assemble <book.toml>                           # audio/<Title>.m4b + audio/REPORT.md
book-audio casting  <book.toml> --text FILE [--out DIR]   # one WAV per [[casting]] voice + INDEX.md
book-audio --version
```

Exit codes: `0` success (warnings are written in the reports); `2` a mistake in the command or in `book.toml` (bad TOML, unknown key, a value of the wrong kind, unknown model or preset voice, a file that is missing or cannot be read, a missing chapter); `3` ffmpeg or ffprobe is missing or failed; `4` the speech model could not be loaded or failed, or `doctor` found that the machine is not an Apple Silicon Mac; `130` you stopped it with Ctrl-C. An error is one line on stderr that starts with `book-audio: `.

## book.toml

Paths are relative to the folder of the file. A key the tool does not know is an error.

```toml
title    = "Two Fables"
author   = "After Aesop"
language = "English"            # one of the ten languages listed below
source   = "fables.md"
cover    = "cover.png"          # optional: a PNG or JPEG image, the cover art of the M4B
chapter_heading = "# Chapter "  # a line starting with this begins a chapter

[voice]                         # the narrator: see "Voices" above
model = "customvoice"           # customvoice | voicedesign | base
voice = "ryan"
# model_id = "mlx-community/..." replaces the default model

[pauses]                        # seconds of silence
sentence  = 0.15
paragraph = 0.45
section   = 1.0                 # a `---` line inside a chapter
```

The default models are `mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-bf16`, `…-VoiceDesign-bf16` and `…-Base-bf16`.

`language` is the language of the book. The default models read Chinese, English, French, German, Italian, Japanese, Korean, Portuguese, Russian and Spanish. Write the name in English, in any case; `auto` lets the model guess. Any other word is refused when `book.toml` is read. With a `model_id` of your own, the word is passed to that model as it is.

## How a book is read

A chapter starts at a heading such as `# Chapter 1 — The North Wind and the Sun`: the heading text set in `chapter_heading`, then a number, then, if the chapter has a title, a dash, a colon or a full stop and the title. `# Chapter 1 - Title`, `# Chapter 1: Title`, `# Chapter 1. Title` and a bare `# Chapter 11` are all read. A full stop only counts when a space follows it. Each chapter needs its own number. The heading is spoken as "Chapter 1. The North Wind and the Sun."

Everything before the first chapter heading is the title page and is not read. Images, the caption line under an image, an italic byline right after a heading, HTML comments and lines made only of emoji are dropped. A `---` line inside a chapter is a longer pause. Fenced code blocks are read line by line. Inline Markdown is removed, and `« »` become `"`. A line that is exactly `END` is spoken as "The end." Paragraphs are split into sentences, and a sentence longer than 400 characters is split again.

The reader was written for books in English: the spoken chapter title and "The end." are English words whatever the `language`.

## How it renders

The model reads one sentence at a time, never a whole chapter, because long passages are where speech models drift. Each clip is trimmed of silence at both ends and checked: its expected length is one second for 14 characters, and it is accepted between 0.4 and 2.2 times that; a silent clip is rejected. A sentence gets up to three attempts. If none passes, the closest one is kept and a `WARNING` line is written in the chapter report.

Clips are kept in `.book-audio/cache/`, one file per sentence, keyed by the text, the language and the voice. A second run only renders what changed. `--force` renders everything again.

## What is written in the book folder

```
audio/<Title>.m4b                   the audiobook
audio/REPORT.md                     durations and warnings
audio/chapters/NN_<slug>.wav|mp3|md one chapter: audio and its report
voice/narrator.wav, reference.txt   the recorded reference of a described voice
casting/<name>.wav, INDEX.md        the casting
.book-audio/cache/<sha256>.wav      one clip per sentence
.book-audio/aac/                    scratch files of the assembly
```

In the measurement above, about half of the room was the `.book-audio` folder. Once the audiobook is finished, the `.book-audio` folder can be deleted. It is only there so that a second run does not render every sentence again.

## When something goes wrong

- **`command not found: book-audio`**: run `uv tool update-shell`, then open a new terminal window.
- **`… is a folder`**: the command takes the `book.toml` file itself, not the folder it is in: `book-audio all my-book/book.toml`.
- **`ffmpeg not found on PATH`**: run `brew install ffmpeg`, then `book-audio doctor`.
- **The download stops, or the disk fills up**: `book-audio doctor` shows the free space and where the models are stored, and says `incomplete` next to a model whose download was interrupted. Free some space if needed and run the same command again: the download goes on from where it stopped.
- **`'voice' names a preset voice`**: the `voice = "…"` line only goes with `model = "customvoice"`. With `voicedesign` or `base`, delete that line.
- **`ref_audio not found`**: the recording named after `ref_audio =` is not where `book.toml` says. The path is read from the folder of `book.toml`; check the name and the extension.
- **`ref_audio cannot be read`, `ref_audio is empty`, `ref_audio is not a sound recording`**: the file named after `ref_audio =` is there, but it cannot be opened, it holds nothing, or it is not a recording (WAV, MP3, M4A, FLAC and the other formats ffmpeg reads). Record it again, or export it again from the app that made it.
- **`the cover must be a PNG or JPEG image`**: the M4B takes the cover as it is, and only these two formats were tried. A photo from an iPhone is often HEIC: open it in Preview and use File > Export… to save a JPEG.
- **`unknown language`**: the word after `language =` is not a language of the speech model. The message lists the ten it reads; write the name in English, for example `language = "French"`.
- **`unknown preset speaker`**: the name after `voice =` is not one of the nine preset voices. The message lists them. With the default model the name is checked as soon as `book.toml` is read, before anything is downloaded. If you set a `model_id` of your own, its voices are only known once that model is loaded.
- **`no chapter heading '# Chapter ' found`**: the book has no line that starts with `# Chapter `. Add headings like `# Chapter 1 — Title`, or change `chapter_heading` in `book.toml`.
- **`cannot read chapter heading`**: after `# Chapter ` the heading needs a number written in digits, then a dash, a colon or a full stop before the title: `# Chapter 3 — Title`, not `# Chapter Three`, not `# Chapter 3 Title` and not `# Chapter 3.5 Title`.
- **`chapter N appears twice`**: two headings carry the same number. Give each chapter its own number.
- **`chapter N not rendered`**: `assemble` was run before `render`. Run `book-audio all book.toml`.
- **A `WARNING` in a report**: one sentence came out too short, too long or silent three times, and the closest attempt was kept. Listen to that place. To try again: `book-audio render book.toml --chapter N --force`, then `book-audio assemble book.toml`.
- **You need the disk space back**: the models are the folders named `models--mlx-community--Qwen3-TTS-…` in the cache folder that `book-audio doctor` shows. They can be deleted; they are downloaded again when a voice needs them. `uv tool uninstall book-audio` removes the tool itself.

## For developers

```bash
git clone https://github.com/valx-vex/book-audio
cd book-audio
uv sync
uv run pytest -q
```

The tests never load a speech model: `tests/conftest.py` sets `BOOK_AUDIO_BACKEND=fake`, which replaces the narrator with a tone whose length follows the text. They do need ffmpeg.

Every package of the install is pinned in `pyproject.toml` to the version in `uv.lock`, because `uv tool install` does not read the lock. To move a version, change it in `pyproject.toml`, run `uv lock`, then the tests: one of them compares the two files.

## License and credits

MIT, see [LICENSE](LICENSE). Copyright (c) 2026 Valentin Passera and the valx table.

book-audio does not include the speech models, mlx-audio or ffmpeg; each comes with its own license, listed in [THIRD_PARTY.md](THIRD_PARTY.md). The Qwen3-TTS models are under Apache-2.0 and are downloaded from Hugging Face on first use.

book-audio was first built in November 2026, to give a novella its voice.
