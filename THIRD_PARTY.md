# Third-party software and models

book-audio is released under the MIT license (see `LICENSE`). It ships none of the things below: each one is installed or downloaded on your machine, under its own license.

## Python packages

Installed as dependencies when you install book-audio. Licenses as declared in the metadata of the installed packages.

| package | version | license | source |
|---|---|---|---|
| mlx-audio | 0.6.4 | MIT, Copyright (c) 2024 Prince Canuma | https://github.com/Blaizzy/mlx-audio |
| soundfile | 0.14.0 | BSD 3-Clause; its wheel bundles libsndfile and codec libraries under LGPL and BSD licenses, listed in the package's own `licensing/license_notes.md` | https://github.com/bastibe/python-soundfile |
| numpy | 2.5.4 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | https://numpy.org |

These are the three packages book-audio imports itself, at the versions fixed on 2026-11-15. They bring their own dependencies (MLX, transformers, huggingface_hub and others), each under its own license: `pyproject.toml` pins every one of them, 39 packages in all, to the version recorded in `uv.lock`.

## Speech models

The narrator is Qwen3-TTS 1.7B, converted for MLX by the mlx-community organisation on Hugging Face:

- `mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-bf16`
- `mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-bf16`
- `mlx-community/Qwen3-TTS-12Hz-1.7B-Base-bf16`

License: Apache-2.0, as stated on their Hugging Face pages on 2026-11-15. The models are not part of this repository and are not redistributed by it. The first time a voice needs one, it is downloaded from Hugging Face into your local Hugging Face cache (about 4.5 GB each).

## ffmpeg

book-audio calls the `ffmpeg` and `ffprobe` programs that you install yourself (for example with `brew install ffmpeg`). They are external tools, not included here. FFmpeg is licensed under the LGPL or the GPL depending on how your copy was built: see https://ffmpeg.org/legal.html.
