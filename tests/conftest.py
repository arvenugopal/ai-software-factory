"""Shared pytest fixtures for ai-software-factory tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory.config import FactorySettings

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture
def factory_settings(tmp_path: Path, repo_root: Path) -> FactorySettings:
    return FactorySettings.from_env(
        repo_root=repo_root,
        mode="local",
        workspace_root=tmp_path / ".factory",
    )
