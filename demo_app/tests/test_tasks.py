"""Baseline tests for the Task API CRUD endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "version" in body


def test_create_and_get_task(client: TestClient) -> None:
    created = client.post("/tasks", json={"title": "Write ADR", "description": "Four-layer design"})
    assert created.status_code == 201
    task = created.json()
    assert task["id"] == 1
    assert task["title"] == "Write ADR"
    assert task["status"] == "open"

    fetched = client.get(f"/tasks/{task['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["title"] == "Write ADR"


def test_list_and_filter_by_status(client: TestClient) -> None:
    client.post("/tasks", json={"title": "One", "status": "open"})
    client.post("/tasks", json={"title": "Two", "status": "done"})

    all_tasks = client.get("/tasks")
    assert all_tasks.status_code == 200
    assert len(all_tasks.json()) == 2

    done_tasks = client.get("/tasks", params={"task_status": "done"})
    assert done_tasks.status_code == 200
    assert [t["title"] for t in done_tasks.json()] == ["Two"]


def test_update_task(client: TestClient) -> None:
    task_id = client.post("/tasks", json={"title": "Draft spec"}).json()["id"]
    updated = client.patch(f"/tasks/{task_id}", json={"status": "in_progress"})
    assert updated.status_code == 200
    assert updated.json()["status"] == "in_progress"
    assert updated.json()["title"] == "Draft spec"


def test_delete_task(client: TestClient) -> None:
    task_id = client.post("/tasks", json={"title": "Temp task"}).json()["id"]
    deleted = client.delete(f"/tasks/{task_id}")
    assert deleted.status_code == 204
    assert client.get(f"/tasks/{task_id}").status_code == 404


def test_missing_task_returns_404(client: TestClient) -> None:
    assert client.get("/tasks/999").status_code == 404
    assert client.patch("/tasks/999", json={"title": "Nope"}).status_code == 404
    assert client.delete("/tasks/999").status_code == 404


def test_invalid_payload_returns_422(client: TestClient) -> None:
    response = client.post("/tasks", json={"title": ""})
    assert response.status_code == 422
