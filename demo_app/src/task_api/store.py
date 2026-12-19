"""In-memory repository for tasks."""

from __future__ import annotations

from datetime import UTC, datetime

from task_api.models import Task, TaskCreate, TaskStatus, TaskUpdate


class TaskStore:
    """Thread-unsafe in-memory task store suited for the reference demo service."""

    def __init__(self) -> None:
        self._tasks: dict[int, Task] = {}
        self._next_id: int = 1

    def create(self, payload: TaskCreate) -> Task:
        task = Task(
            id=self._next_id,
            title=payload.title,
            description=payload.description,
            status=payload.status,
            created_at=datetime.now(UTC),
        )
        self._tasks[task.id] = task
        self._next_id += 1
        return task

    def list(self, status: TaskStatus | None = None) -> list[Task]:
        items = list(self._tasks.values())
        if status is not None:
            items = [t for t in items if t.status == status]
        return sorted(items, key=lambda t: t.id)

    def get(self, task_id: int) -> Task | None:
        return self._tasks.get(task_id)

    def update(self, task_id: int, payload: TaskUpdate) -> Task | None:
        existing = self._tasks.get(task_id)
        if existing is None:
            return None
        updates = payload.model_dump(exclude_unset=True)
        updated = existing.model_copy(update=updates)
        self._tasks[task_id] = updated
        return updated

    def delete(self, task_id: int) -> bool:
        return self._tasks.pop(task_id, None) is not None

    def clear(self) -> None:
        self._tasks.clear()
        self._next_id = 1
