# SPDX-FileCopyrightText: 2026 CESNET z.s.p.o.
# SPDX-License-Identifier: MIT

"""Translation management for OARepo library and repository projects."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from oarepo_cli.core.context import ProjectContext

from oarepo_cli.services import process
from oarepo_cli.services.process import ProcessOutputMode


def _tool_path(name: str) -> str:
    """Resolve a tool binary installed alongside oarepo-cli.

    Args:
        name: Console script name (e.g. "make-translations")

    Returns:
        Absolute path to the binary if found next to the current
        interpreter, otherwise the bare name (resolved via PATH by the
        subprocess call).

    """
    candidate = Path(sys.executable).parent / name
    return str(candidate) if candidate.exists() else name


def run_translations(
    context: ProjectContext, *, extra_args: list[str] | None = None, quiet: bool = False
) -> process.ProcessResult:
    """Extract and compile translations using oarepo-tools make-translations.

    Mirrors ``library_runner.sh``'s ``translations`` command: calls
    ``make-translations`` from oarepo-tools with any extra arguments.

    Args:
        context: Project context with paths and configuration
        extra_args: Additional arguments passed to make-translations
        quiet: If True, suppress real-time subprocess output

    Returns:
        ProcessResult from the make-translations command

    """
    extra_args = extra_args or []
    make_translations = _tool_path("make-translations")

    return process.run(
        [make_translations, *extra_args],
        cwd=context.root_directory,
        check=False,
        output_mode=ProcessOutputMode.INTERACTIVE if not quiet else ProcessOutputMode.CAPTURE,
    )


def _overlay_copy(src: str | Path, dst: str | Path) -> str | Path:
    """Copy a single overlay file, safe against hardlinked installs.

    uv may install files as hardlinks into its cache, so files with identical
    content in the overlay and the target package can share one inode. Skip
    those (``shutil.copy2`` would raise ``SameFileError``) and unlink any other
    existing destination first, so the copy never writes through a hardlink
    into uv's cache or other virtualenvs.
    """
    dst_path = Path(dst)
    if dst_path.exists() and dst_path.samefile(src):
        return dst
    dst_path.unlink(missing_ok=True)
    return shutil.copy2(src, dst)


def copy_translations(
    context: ProjectContext,
    *,
    collected_translations_dir: str | None = None,
    quiet: bool = False,
) -> None:
    """Copy translation overlay from oarepo collected_translations to site-packages.

    Mirrors ``repository_runner.sh``'s ``copy_translations`` function: overlays
    collected translations onto the site-packages directory to customize
    Invenio translations for OARepo repositories.

    Args:
        context: Project context with paths and configuration
        collected_translations_dir: Optional override for COLLECTED_TRANSLATIONS_DIR env var
        quiet: If True, suppress status messages

    Raises:
        ProcessExecutionError: If site-packages detection or copy fails

    """
    # Get site-packages directory from the venv Python
    result = process.run(
        ["uv", "run", "--no-sync", "python", "-c", "import site; print(site.getsitepackages()[0])"],
        cwd=context.root_directory,
        check=True,
    )
    site_packages = Path(result.stdout.strip())

    # Determine source directory
    if collected_translations_dir is None:
        # Default is the "oarepo/collected_translations" in site-packages
        src = site_packages / "oarepo" / "collected_translations"
    else:
        src = Path(collected_translations_dir)

    # Check if source exists
    if not src.exists():
        if not quiet:
            pass

        return

    if not quiet:
        pass

    # Recursively copy and merge src into site_packages (equivalent to cp -R src/. site_packages)
    for item in src.iterdir():
        dest = site_packages / item.name
        if item.is_dir():
            shutil.copytree(item, dest, dirs_exist_ok=True, copy_function=_overlay_copy)
        else:
            _overlay_copy(item, dest)

    if not quiet:
        pass
