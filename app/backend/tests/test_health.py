"""Tests of the health endpoints over the HTTP interface."""

import pytest
from fastapi.testclient import TestClient

from todo_backend.main import app

client = TestClient(app)


@pytest.mark.parametrize("path", ["/livez", "/readyz"])
def test_health_check_passes(path: str) -> None:
    """Both health checks answer with status 200."""
    response = client.get(path)

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_status_shows_build_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    """The status endpoint shows the commit set at build time."""
    monkeypatch.setenv("BUILD_COMMIT", "abc123")

    assert client.get("/status").json() == {"commit": "abc123"}


def test_status_without_build_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    """A local run without a build commit says so."""
    monkeypatch.delenv("BUILD_COMMIT", raising=False)

    assert client.get("/status").json() == {"commit": "unknown"}
