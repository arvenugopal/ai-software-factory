"""Pytest fixtures for the Task API demo app."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from task_api.main import app, store


@pytest.fixture(autouse=True)
def reset_store() -> None:
    store.clear()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)
