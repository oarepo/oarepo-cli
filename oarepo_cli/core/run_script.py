# SPDX-FileCopyrightText: 2026 CESNET z.s.p.o.
# SPDX-License-Identifier: MIT

"""Keep the ``run.sh`` wrapper's oarepo-cli pin in line with the project.

oarepo-cli's major version equals the OARepo RDM major version. On every
start, ``sync_run_script``:

* pins an old, unpinned ``run.sh`` (those copies live in many projects nobody
  will edit by hand): any script with our ``exec`` line is replaced by the
  current template pinned to the project's OARepo major (``LEGACY_PIN`` if
  the project can't be resolved -- every unpinned project predates 15).
  Local edits to it are lost; git shows them;
* when this oarepo-cli's major isn't the project's OARepo major, fixes the
  pin and re-runs ``run.sh``, which installs the matching oarepo-cli and
  continues with the same command. Only if that is impossible (pin overridden
  from the environment, no ``run.sh``) it stops with an error.

Keep this module and ``LEGACY_PIN`` in every future major.
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

from packaging.requirements import InvalidRequirement, Requirement
from packaging.version import InvalidVersion, Version

from oarepo_cli import __version__
from oarepo_cli.services.pyproject_reader import PyProjectReader

if TYPE_CHECKING:
    from oarepo_cli.core.context import ProjectContext

# Every project that has an unpinned run.sh was created for oarepo-cli 14.
LEGACY_MAJOR = 14
LEGACY_PIN = f">={LEGACY_MAJOR},<{LEGACY_MAJOR + 1}"

# Set while re-running run.sh, so a run.sh that can't fix things never loops.
_REEXEC_GUARD = "_OAREPO_CLI_RUN_SH_REEXEC"

# The last line of every run.sh we ever shipped; names the template to use.
_EXEC_LINE = re.compile(rb'^exec "\$\{OAREPO_CLI\}" (library|repository) "\$@"$', re.MULTILINE)

_TEMPLATE_URLS = (
    "library: https://github.com/oarepo/oarepo/blob/main/library/run.sh, "
    "repository: https://github.com/oarepo/nrp-app-copier/blob/rdm-14/template/run.sh"
)

_SAFE_PIN = re.compile(r"[0-9A-Za-z.<>=!~,]+")

_PIN_LINE = re.compile(r'^OAREPO_CLI_VERSION="\$\{OAREPO_CLI_VERSION:-.*\}"$', re.MULTILINE)


def sync_run_script(context: ProjectContext | None, prefix: Path | None = None) -> None:
    """Pin ``run.sh`` and make sure this oarepo-cli's major is the project's OARepo major.

    Args:
        context: The project, or None if it can't be resolved (then only an
            unpinned ``run.sh`` is pinned, to ``LEGACY_PIN``).
        prefix: Python prefix we run from (``sys.prefix``; for tests).

    """
    re_run = os.environ.pop(_REEXEC_GUARD, None)  # don't leak it into the processes we spawn
    script = _run_script(prefix)
    # --cd may point elsewhere: never rewrite the run.sh of another project
    if script is not None and context is not None and script.parent.resolve() != context.root_directory.resolve():
        script = None
    _reject_runner_sh(context.root_directory if context else script.parent if script else Path.cwd())
    expected = context.oarepo_version if context else None
    pin = _pin_for(context, expected) if context and expected else LEGACY_PIN

    if script is not None and _pin_unpinned(script, pin) and expected is None:
        expected = LEGACY_MAJOR  # just pinned to LEGACY_PIN, so hold us to it
    if expected is None or Version(__version__).major == expected:
        return

    problem = f"oarepo-cli {__version__} does not match this project's OARepo {expected}."
    if "OAREPO_CLI_VERSION" in os.environ:
        _fail(problem, f'Set OAREPO_CLI_VERSION="{pin}" (it is now "{os.environ["OAREPO_CLI_VERSION"]}") and re-run.')
    if script is None or not _PIN_LINE.search(text := script.read_text()) or re_run:
        _fail(problem, f'Install "oarepo-cli{pin}" and re-run.')

    _replace(script, _PIN_LINE.sub(lambda _: _pin_line(pin), text))
    (script.parent / ".tools" / "venv" / ".oarepo-cli-version").unlink(missing_ok=True)  # force reinstall
    print(f"{problem}\nSwitching {script} to oarepo-cli{pin} (please commit run.sh).", file=sys.stderr)  # noqa: T201
    os.environ[_REEXEC_GUARD] = "1"
    # run.sh adds the "library"/"repository" group itself, so don't pass it twice
    args = sys.argv[2:] if sys.argv[1:2] in (["library"], ["repository"]) else sys.argv[1:]
    os.execvp("bash", ["bash", str(script), *args])  # noqa: S606, S607 - list argv, no shell


def _reject_runner_sh(root: Path) -> None:
    """Fail on the deprecated ``.runner.sh`` stub ``run.sh``; warn about a leftover ``.runner.sh``."""
    run_sh = root / "run.sh"
    try:
        stub = b".runner.sh" in run_sh.read_bytes()
    except OSError:
        stub = False
    if stub:
        _fail(
            f"{run_sh} is the deprecated .runner.sh stub, which must not be used with oarepo-cli.",
            f"Replace it with the current run.sh ({_TEMPLATE_URLS}) and delete .runner.sh.",
        )
    if (root / ".runner.sh").exists():
        print(  # noqa: T201
            f"Warning: {root / '.runner.sh'} is a leftover of the deprecated runner and is not used; delete it.",
            file=sys.stderr,
        )


def _pin_unpinned(script: Path, pin: str) -> bool:
    """Replace an unpinned, released ``run.sh`` by the template pinned to ``pin``.

    Returns True if the script was rewritten. A ``run.sh`` without our
    ``exec`` line is not ours: it is only warned about.
    """
    try:
        content = script.read_bytes()
    except OSError:
        return False
    if b"OAREPO_CLI_VERSION=" in content:
        return False

    match = _EXEC_LINE.search(content)
    if match is None:
        print(  # noqa: T201
            f"Warning: {script} does not pin the oarepo-cli version, so a future incompatible "
            "oarepo-cli may break it. Replace it with the current run.sh template or pin the "
            f'install line yourself: "oarepo-cli{pin}".',
            file=sys.stderr,
        )
        return False
    template = f"{match.group(1).decode()}_run.sh"

    text = resources.files("oarepo_cli.scripts").joinpath(template).read_text()
    _replace(script, _PIN_LINE.sub(lambda _: _pin_line(pin), text))
    print(f"Pinned {script} to oarepo-cli{pin}; please commit it.", file=sys.stderr)  # noqa: T201
    return True


def _fail(problem: str, fix: str) -> NoReturn:
    print(f"Error: {problem}\n{fix}", file=sys.stderr)  # noqa: T201
    sys.exit(1)


def _pin_for(context: ProjectContext, major: int) -> str:
    """Pin for oarepo-cli ``major``; allows pre-releases while OARepo itself is one."""
    data = PyProjectReader().read(context.pyproject_path)
    deps = [*data.dependencies, *(d for extra in data.optional_dependencies.values() for d in extra)]
    for dep in deps:
        try:
            req = Requirement(dep)
        except InvalidRequirement:
            continue
        if (
            req.name == "oarepo"
            and req.specifier.prereleases
            and any(_major(s.version) == major for s in req.specifier)
        ):
            return f">={major}.0.0.dev0,<{major + 1}"
    return f">={major},<{major + 1}"


def _major(version: str) -> int | None:
    try:
        return Version(version).major
    except InvalidVersion:
        return None


def _run_script(prefix: Path | None) -> Path | None:
    """``run.sh`` of the project whose ``.tools/venv`` runs us, else None."""
    venv = Path(sys.prefix if prefix is None else prefix)
    if venv.name != "venv" or venv.parent.name != ".tools":
        return None
    return venv.parent.parent / "run.sh"


def _pin_line(pin: str) -> str:
    """Build the ``run.sh`` pin line; ``pin`` lands in bash code, so only plain specifiers pass."""
    if not _SAFE_PIN.fullmatch(pin):
        msg = f"Refusing to write unsafe oarepo-cli pin {pin!r} into run.sh"
        raise ValueError(msg)
    return f'OAREPO_CLI_VERSION="${{OAREPO_CLI_VERSION:-{pin}}}"'


def _replace(script: Path, text: str) -> None:
    """Atomically replace ``script``: a fresh inode, never a half-written script."""
    with tempfile.NamedTemporaryFile("w", dir=script.parent, delete=False) as tmp:
        tmp.write(text)
    try:
        Path(tmp.name).chmod(script.stat().st_mode & 0o777)
        Path(tmp.name).replace(script)
    except BaseException:
        Path(tmp.name).unlink(missing_ok=True)
        raise
