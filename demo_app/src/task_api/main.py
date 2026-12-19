"""FastAPI entry point for the sample Task API service."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Response, status

from task_api import __version__
from task_api.models import Task, TaskCreate, TaskStatus, TaskUpdate
from task_api.store import TaskStore

app = FastAPI(title="Task API", version=__version__)
store = TaskStore()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.post("/tasks", response_model=Task, status_code=status.HTTP_201_CREATED)
def create_task(payload: TaskCreate) -> Task:
    return store.create(payload)


@app.get("/tasks", response_model=list[Task])
def list_tasks(task_status: TaskStatus | None = None) -> list[Task]:
    return store.list(status=task_status)


@app.get("/tasks/{task_id}", response_model=Task)
def get_task(task_id: int) -> Task:
    task = store.get(task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    return task


@app.patch("/tasks/{task_id}", response_model=Task)
def update_task(task_id: int, payload: TaskUpdate) -> Task:
    task = store.update(task_id, payload)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    return task


@app.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(task_id: int) -> Response:
    if not store.delete(task_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
