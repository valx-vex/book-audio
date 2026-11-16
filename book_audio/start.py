"""The entry point of the book-audio command. It imports nothing heavy itself, so that a Ctrl-C is caught from its
first line: the command line imports numpy, soundfile and the rest before it runs, and an interruption in that
moment used to come out as a Python traceback."""

from __future__ import annotations

import sys


def interrupted(command: str | None) -> int:
    """One line on stderr, and the exit code a shell expects from a program stopped by Ctrl-C."""
    if command in ("render", "all"):
        message = "interrupted. Run the same command again to continue: the sentences already rendered are kept."
    else:
        message = "interrupted."
    print(f"book-audio: {message}", file=sys.stderr)
    return 130


def main() -> int:
    command = next((argument for argument in sys.argv[1:] if not argument.startswith("-")), None)
    try:
        from book_audio.cli import main as run

        return run()
    except KeyboardInterrupt:  # during the imports, or anywhere the command line itself does not catch it
        return interrupted(command)
