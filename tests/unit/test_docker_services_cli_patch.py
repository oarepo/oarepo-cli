# SPDX-FileCopyrightText: 2026 CESNET z.s.p.o.
# SPDX-License-Identifier: MIT

"""Tests for the docker-services-cli git-build bootstrap switch."""

from __future__ import annotations

from typing import TYPE_CHECKING

from oarepo_cli import _docker_services_cli_patch as patch

if TYPE_CHECKING:
    import pytest
    from pytest_mock import MockerFixture


def test_bootstrap_when_git_build_disabled_does_nothing(mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that bootstrap leaves the environment alone while USE_GIT_BUILD is off."""
    monkeypatch.setattr(patch, "USE_GIT_BUILD", False)
    monkeypatch.setattr(patch, "_bootstrapped", False)
    needs_patch = mocker.patch.object(patch, "_needs_patch", return_value=True)
    install = mocker.patch.object(patch, "_patch")

    patch.bootstrap()

    needs_patch.assert_not_called()
    install.assert_not_called()


def test_bootstrap_when_git_build_enabled_installs_missing_build(
    mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Test that bootstrap repairs the environment while USE_GIT_BUILD is on."""
    monkeypatch.setattr(patch, "USE_GIT_BUILD", True)
    monkeypatch.setattr(patch, "_bootstrapped", False)
    monkeypatch.delenv(patch.SKIP_ENV_VAR, raising=False)
    monkeypatch.delenv(patch._RECURSION_GUARD_ENV_VAR, raising=False)
    mocker.patch.object(patch, "_running_under_pip", return_value=False)
    mocker.patch.object(patch, "_needs_patch", return_value=True)
    mocker.patch.object(patch, "_state_dir", return_value=tmp_path)
    install = mocker.patch.object(patch, "_patch")

    patch.bootstrap()

    install.assert_called_once_with(tmp_path)
