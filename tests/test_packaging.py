"""What a stranger gets with the package: a license, and metadata that says so."""

import tomllib
from importlib import metadata
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


def test_license_file_is_mit_with_the_copyright_line():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert text.startswith("MIT License")
    assert "Copyright (c) 2026 Valentin Passera and the valx table" in text


def test_package_metadata_declares_mit():
    assert metadata.metadata("book-audio")["License-Expression"] == "MIT"


def test_third_party_names_what_is_not_ours():
    text = (ROOT / "THIRD_PARTY.md").read_text(encoding="utf-8")
    for needle in ("mlx-audio", "Qwen3-TTS", "Apache-2.0", "ffmpeg", "not redistributed"):
        assert needle in text


def _dependencies() -> list[str]:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]


# What book-audio imports itself. Everything else comes with these three.
IMPORTED = {"mlx-audio", "soundfile", "numpy"}
# The packages that load the model, read its files, and turn text into tokens: the least that must be pinned.
TOUCH_THE_MODEL = {"mlx-audio", "mlx", "transformers", "huggingface-hub", "tokenizers", "safetensors", "numpy", "soundfile"}
# The machines the lock is read for, whatever machine runs the tests. book-audio runs on the first one. The others
# are where its tests can run too (a Linux machine of a continuous integration, for one): there the lock installs
# the same packages except the part of MLX that drives the Apple GPU. A pin that only some machines install
# carries the condition the lock gives it, so that the others can still resolve the rest.
PYTHON = {
    "os_name": "posix",
    "implementation_name": "cpython",
    "platform_python_implementation": "CPython",
    "python_version": "3.12",
    "python_full_version": "3.12.0",
}
PLATFORMS = {
    "macOS arm64": {**PYTHON, "sys_platform": "darwin", "platform_system": "Darwin", "platform_machine": "arm64"},
    "Linux x86_64": {**PYTHON, "sys_platform": "linux", "platform_system": "Linux", "platform_machine": "x86_64"},
    "Linux aarch64": {**PYTHON, "sys_platform": "linux", "platform_system": "Linux", "platform_machine": "aarch64"},
}
TARGET = PLATFORMS["macOS arm64"]


def _pinned_for(environment: dict[str, str]) -> dict[str, str]:
    """The lines of pyproject.toml that apply on that machine, as {name: specifier}."""
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name

    pinned: dict[str, str] = {}
    for line in _dependencies():
        requirement = Requirement(line)
        if requirement.marker is None or requirement.marker.evaluate(environment):
            pinned[canonicalize_name(requirement.name)] = str(requirement.specifier)
    return pinned


def _locked_for(environment: dict[str, str]) -> dict[str, str]:
    """{name: version} of every package the lock installs with book-audio on that machine, development tools
    left out: the three packages book-audio imports, and all they bring with them."""
    from packaging.markers import Marker

    packages = {package["name"]: package for package in tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))["package"]}
    found: dict[str, str] = {}
    waiting = [(name, ()) for name in sorted(IMPORTED)]
    while waiting:
        name, extras = waiting.pop()
        package = packages[name]
        edges = list(package.get("dependencies", []))
        for extra in extras:
            edges += package.get("optional-dependencies", {}).get(extra, [])
        if name in found and not extras:
            continue
        found[name] = package["version"]
        for edge in edges:
            if "marker" in edge and not Marker(edge["marker"]).evaluate(environment):
                continue
            waiting.append((edge["name"], tuple(edge.get("extra", ()))))
    return found


def _locked_for_the_target() -> dict[str, str]:
    return _locked_for(TARGET)


@pytest.mark.parametrize("machine", list(PLATFORMS))
def test_every_package_that_gets_installed_is_pinned_to_the_version_of_the_lock(machine):
    """`uv tool install` resolves afresh and does not read uv.lock: a newcomer gets whatever pyproject.toml allows.
    So pyproject.toml pins every package of the install, to the version the lock holds: the set this repository
    is developed and tested with. What someone installs is what was tried. The lines are compared machine by
    machine, so a pin also carries the condition under which the lock installs it."""
    environment = PLATFORMS[machine]
    required, locked = _pinned_for(environment), _locked_for(environment)
    assert TOUCH_THE_MODEL <= set(locked)
    not_pinned = sorted(set(locked) - set(required))
    assert not not_pinned, f"{machine}: installed with book-audio but not pinned in pyproject.toml: {not_pinned}"
    not_installed = sorted(set(required) - set(locked))
    assert not not_installed, f"{machine}: pinned in pyproject.toml but not installed by the lock on this machine: {not_installed}"
    different = {name: (required[name], locked[name]) for name in locked if required[name] != f"=={locked[name]}"}
    assert not different, f"{machine}: pyproject.toml and uv.lock disagree (name: pin, locked): {different}"


def test_the_installed_package_carries_the_pins_and_their_conditions():
    """What an installer reads is the metadata of the package, not pyproject.toml."""
    from packaging.requirements import Requirement

    declared = {str(Requirement(line)) for line in metadata.requires("book-audio")}
    wanted = {str(Requirement(line)) for line in _dependencies()}
    assert len(wanted) >= len(TOUCH_THE_MODEL) and wanted <= declared


def test_third_party_gives_the_versions_that_are_pinned():
    text = (ROOT / "THIRD_PARTY.md").read_text(encoding="utf-8")
    locked = _locked_for_the_target()
    for name in sorted(IMPORTED):
        assert f"| {name} | {locked[name]} |" in text, name
    assert f"pins every one of them, {len(locked)} packages in all" in text
