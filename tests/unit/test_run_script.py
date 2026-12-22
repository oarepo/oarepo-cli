# SPDX-FileCopyrightText: 2026 CESNET z.s.p.o.
# SPDX-License-Identifier: MIT

"""Tests for keeping ``run.sh``'s oarepo-cli pin in line with the project (``core.run_script``)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from oarepo_cli.core import run_script

_TEMPLATES = Path(run_script.__file__).parents[1] / "scripts"
# Unpinned run.sh scripts as released (oarepo-cli 14.7.x), as found in projects.
_OLD = Path(__file__).parent / "run_script_data"


@pytest.fixture
def execs(monkeypatch: pytest.MonkeyPatch) -> list[tuple[object, ...]]:
    """Record ``os.execvp`` calls instead of replacing the test process."""
    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(run_script.os, "execvp", lambda *a: calls.append(a))
    monkeypatch.setattr(run_script.sys, "argv", ["oarepo-cli", "library", "test"])
    monkeypatch.delenv("OAREPO_CLI_VERSION", raising=False)
    monkeypatch.delenv(run_script._REEXEC_GUARD, raising=False)
    monkeypatch.setattr(run_script, "__version__", "14.7.3")
    return calls


def _project(tmp_path: Path, script: bytes, oarepo_dep: str | None = None) -> tuple[Path, SimpleNamespace | None]:
    """Create ``run.sh`` + ``.tools/venv`` (+ pyproject); return (venv, context)."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "run.sh").write_bytes(script)
    (tmp_path / "run.sh").chmod(0o755)
    venv = tmp_path / ".tools" / "venv"
    venv.mkdir(parents=True)
    if oarepo_dep is None:
        return venv, None
    (tmp_path / "pyproject.toml").write_text(f'[project]\nname = "x"\ndependencies = ["{oarepo_dep}"]\n')
    major = int(oarepo_dep.split(">=")[1].split(".")[0])
    return venv, SimpleNamespace(
        oarepo_version=major, pyproject_path=tmp_path / "pyproject.toml", root_directory=tmp_path
    )


def _pin(tmp_path: Path) -> str:
    return next(
        line for line in (tmp_path / "run.sh").read_text().splitlines() if line.startswith("OAREPO_CLI_VERSION=")
    )


@pytest.mark.parametrize("template", ["library_run.sh", "repository_run.sh"])
def test_unpinned_script_of_14_project_is_pinned_and_continues(
    tmp_path: Path, execs: list[tuple[object, ...]], template: str
) -> None:
    venv, ctx = _project(tmp_path, (_OLD / template).read_bytes(), "oarepo>=14.2.1,<15")

    run_script.sync_run_script(ctx, venv)  # type: ignore[arg-type]

    assert _pin(tmp_path) == 'OAREPO_CLI_VERSION="${OAREPO_CLI_VERSION:->=14,<15}"'
    assert (tmp_path / "run.sh").stat().st_mode & 0o111
    assert execs == []  # 14.7.3 is right for OARepo 14: just continue


def test_unpinned_script_of_15_beta_project_is_pinned_to_15_and_re_run(
    tmp_path: Path, execs: list[tuple[object, ...]]
) -> None:
    """The oarepo-ui case: OARepo 15 beta, old run.sh, oarepo-cli 14 installed."""
    venv, ctx = _project(tmp_path, (_OLD / "library_run.sh").read_bytes(), "oarepo>=15.0.0b10.dev0,<16")
    (venv / ".oarepo-cli-version").write_text(">=14,<15\n")

    run_script.sync_run_script(ctx, venv)  # type: ignore[arg-type]

    assert _pin(tmp_path) == 'OAREPO_CLI_VERSION="${OAREPO_CLI_VERSION:->=15.0.0.dev0,<16}"'
    assert not (venv / ".oarepo-cli-version").exists()  # forces the reinstall
    # run.sh adds "library" itself
    assert execs == [("bash", ["bash", str(tmp_path / "run.sh"), "test"])]
    assert run_script._REEXEC_GUARD in run_script.os.environ  # only for the re-run


def test_pinned_script_with_wrong_major_is_repinned_and_re_run(tmp_path: Path, execs: list[tuple[object, ...]]) -> None:
    venv, ctx = _project(tmp_path, (_TEMPLATES / "library_run.sh").read_bytes(), "oarepo>=15.0.0,<16")

    run_script.sync_run_script(ctx, venv)  # type: ignore[arg-type]

    assert _pin(tmp_path) == 'OAREPO_CLI_VERSION="${OAREPO_CLI_VERSION:->=15,<16}"'
    assert len(execs) == 1


def test_unresolvable_project_pins_legacy_and_re_runs_newer_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, execs: list[tuple[object, ...]]
) -> None:
    venv, _ = _project(tmp_path, (_OLD / "library_run.sh").read_bytes())
    monkeypatch.setattr(run_script, "__version__", "15.0.0")

    run_script.sync_run_script(None, venv)

    assert _pin(tmp_path) == f'OAREPO_CLI_VERSION="${{OAREPO_CLI_VERSION:-{run_script.LEGACY_PIN}}}"'
    assert len(execs) == 1


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"OAREPO_CLI_VERSION": ">=14,<15"}, 'Set OAREPO_CLI_VERSION=">=15,<16"'),
        ({run_script._REEXEC_GUARD: "1"}, 'Install "oarepo-cli>=15,<16"'),  # re-run didn't help: no loop
    ],
)
def test_mismatch_that_run_sh_cannot_fix_exits(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    execs: list[tuple[object, ...]],
    env: dict[str, str],
    message: str,
) -> None:
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    venv, ctx = _project(tmp_path, (_TEMPLATES / "library_run.sh").read_bytes(), "oarepo>=15.0.0,<16")

    with pytest.raises(SystemExit):
        run_script.sync_run_script(ctx, venv)  # type: ignore[arg-type]

    assert execs == []
    assert message in capsys.readouterr().err


def test_foreign_unpinned_script_is_left_alone(tmp_path: Path, execs: list[tuple[object, ...]]) -> None:
    content = b'#!/bin/bash\nexec oarepo-cli library "$@"\n'  # not our exec line
    venv, ctx = _project(tmp_path, content, "oarepo>=14.0.0,<15")

    run_script.sync_run_script(ctx, venv)  # type: ignore[arg-type]

    assert (tmp_path / "run.sh").read_bytes() == content


def test_not_run_from_tools_venv_only_checks(tmp_path: Path, execs: list[tuple[object, ...]]) -> None:
    content = (_OLD / "library_run.sh").read_bytes()
    _, ctx = _project(tmp_path, content, "oarepo>=15.0.0,<16")

    with pytest.raises(SystemExit):
        run_script.sync_run_script(ctx, tmp_path / ".venv")  # type: ignore[arg-type]

    assert (tmp_path / "run.sh").read_bytes() == content


def test_runner_sh_stub_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], execs: list[tuple[object, ...]]
) -> None:
    stub = (_OLD / "runner_stub_run.sh").read_bytes()  # the old .runner.sh stub run.sh
    _, ctx = _project(tmp_path, stub, "oarepo>=14.0.0,<15")

    with pytest.raises(SystemExit):
        run_script.sync_run_script(ctx, tmp_path / ".venv")  # type: ignore[arg-type]

    assert "deprecated .runner.sh stub" in capsys.readouterr().err
    assert (tmp_path / "run.sh").read_bytes() == stub


def test_leftover_runner_sh_only_warns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], execs: list[tuple[object, ...]]
) -> None:
    venv, ctx = _project(tmp_path, (_TEMPLATES / "library_run.sh").read_bytes(), "oarepo>=14.0.0,<15")
    (tmp_path / ".runner.sh").write_text("old\n")

    run_script.sync_run_script(ctx, venv)  # type: ignore[arg-type]

    assert "leftover of the deprecated runner" in capsys.readouterr().err
    assert execs == []


def test_guard_does_not_leak_into_spawned_processes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, execs: list[tuple[object, ...]]
) -> None:
    monkeypatch.setenv(run_script._REEXEC_GUARD, "1")
    venv, ctx = _project(tmp_path, (_TEMPLATES / "library_run.sh").read_bytes(), "oarepo>=14.0.0,<15")

    run_script.sync_run_script(ctx, venv)  # type: ignore[arg-type]

    assert run_script._REEXEC_GUARD not in run_script.os.environ


def test_run_sh_of_another_project_is_never_rewritten(tmp_path: Path, execs: list[tuple[object, ...]]) -> None:
    """``.tools/venv/bin/oarepo-cli --cd other ...``: the check fails, our run.sh stays."""
    content = (_TEMPLATES / "library_run.sh").read_bytes()
    venv, _ = _project(tmp_path / "ours", content)
    _, other = _project(tmp_path / "other", content, "oarepo>=15.0.0,<16")

    with pytest.raises(SystemExit):
        run_script.sync_run_script(other, venv)  # type: ignore[arg-type]

    assert (tmp_path / "ours" / "run.sh").read_bytes() == content
    assert execs == []


@pytest.mark.parametrize("pin", ['>=14"; rm -rf ~; "', ">=14,<15$(id)", ">=14\n", ""])
def test_unsafe_pin_is_never_written(pin: str) -> None:
    with pytest.raises(ValueError, match="unsafe"):
        run_script._pin_line(pin)


def test_wildcard_oarepo_specifier_does_not_crash(tmp_path: Path) -> None:
    _, ctx = _project(tmp_path, b"", "oarepo>=15.0.0b1,==15.*")

    assert run_script._pin_for(ctx, 15) == ">=15.0.0.dev0,<16"  # type: ignore[arg-type]


def test_shipped_templates_are_pinned_and_recognisable() -> None:
    for template in ("library_run.sh", "repository_run.sh"):
        text = (_TEMPLATES / template).read_text()
        assert run_script._PIN_LINE.search(text)
        assert run_script._EXEC_LINE.search(text.encode())


@pytest.mark.parametrize("template", ["library_run.sh", "repository_run.sh"])
@pytest.mark.parametrize("args", [["venv"], ["self-update", "venv"]])
def test_reinstall_keeps_the_rest_of_tools_dir(tmp_path: Path, template: str, args: list[str]) -> None:
    """CI keeps its own ``uv`` in ``.tools/``; reinstalling oarepo-cli must not delete it."""
    script = tmp_path / "run.sh"
    script.write_text((_TEMPLATES / template).read_text())
    stale = tmp_path / ".tools" / "venv" / "bin" / "oarepo-cli"  # left by an old run.sh: no version stamp
    stale.parent.mkdir(parents=True)
    stale.write_text("stale")
    uv = tmp_path / ".tools" / "bin" / "uv"
    uv.parent.mkdir()
    # stands in for "uv venv" and "uv pip install": leaves a runnable oarepo-cli
    uv.write_text(f'#!/bin/sh\nmkdir -p "{stale.parent}" && printf "#!/bin/sh\\n" > "{stale}" && chmod +x "{stale}"\n')
    uv.chmod(0o755)

    # PATH without the real uv, so a regression fails instead of installing from the network
    env = {"PATH": f"{uv.parent}:/usr/bin:/bin"}
    subprocess.run(["/bin/bash", str(script), *args], check=True, env=env)  # noqa: S603 - our own template

    assert uv.exists()
    assert stale.read_text() != "stale"
    assert (stale.parents[1] / ".oarepo-cli-version").read_text().strip()
