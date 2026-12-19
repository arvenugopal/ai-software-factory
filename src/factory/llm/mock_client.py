"""Deterministic local LLM adapter with spec-aware fixtures and fault-injection hooks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from factory.llm.base import LLMRequest, LLMResponse


@dataclass
class FaultInjection:
    """Deterministic failure modes used to verify policy gates and rework loops."""

    inject_secret: bool = False
    drop_coverage: bool = False
    force_lint_error: bool = False
    force_sast_issue: bool = False
    force_review_changes: int = 0
    inflate_tokens: int = 0


def _synthetic_fake_aws_key() -> str:
    # Assembled at runtime so repository source contains no literal key pattern.
    return "".join(["AK", "IA", "0123", "4567", "89AB", "CDEF"])


def _spec_001_code() -> list[dict[str, str]]:
    models = '''"""Pydantic models for the Task API."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

TaskStatus = Literal["open", "in_progress", "done"]
TaskPriority = Literal["low", "medium", "high"]


class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    status: TaskStatus = "open"
    priority: TaskPriority = "medium"


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    status: TaskStatus | None = None
    priority: TaskPriority | None = None


class Task(BaseModel):
    id: int
    title: str
    description: str = ""
    status: TaskStatus = "open"
    priority: TaskPriority = "medium"
    created_at: datetime
'''
    store = '''"""In-memory repository for tasks."""

from __future__ import annotations

from datetime import UTC, datetime

from task_api.models import Task, TaskCreate, TaskPriority, TaskStatus, TaskUpdate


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
            priority=payload.priority,
            created_at=datetime.now(UTC),
        )
        self._tasks[task.id] = task
        self._next_id += 1
        return task

    def list(
        self,
        status: TaskStatus | None = None,
        priority: TaskPriority | None = None,
    ) -> list[Task]:
        items = list(self._tasks.values())
        if status is not None:
            items = [t for t in items if t.status == status]
        if priority is not None:
            items = [t for t in items if t.priority == priority]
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
'''
    main = '''"""FastAPI entry point for the sample Task API service."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Response, status

from task_api import __version__
from task_api.models import Task, TaskCreate, TaskPriority, TaskStatus, TaskUpdate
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
def list_tasks(
    task_status: TaskStatus | None = None,
    priority: TaskPriority | None = None,
) -> list[Task]:
    return store.list(status=task_status, priority=priority)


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
'''
    return [
        {"path": "demo_app/src/task_api/models.py", "content": models, "action": "update"},
        {"path": "demo_app/src/task_api/store.py", "content": store, "action": "update"},
        {"path": "demo_app/src/task_api/main.py", "content": main, "action": "update"},
    ]


def _spec_001_tests() -> list[dict[str, str]]:
    content = '''"""Tests for task priority field and filtering (spec 001)."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_default_priority_is_medium(client: TestClient) -> None:
    resp = client.post("/tasks", json={"title": "Check defaults"})
    assert resp.status_code == 201
    assert resp.json()["priority"] == "medium"


def test_filter_by_priority_and_status(client: TestClient) -> None:
    client.post("/tasks", json={"title": "Low open", "priority": "low", "status": "open"})
    client.post("/tasks", json={"title": "High open", "priority": "high", "status": "open"})
    client.post("/tasks", json={"title": "High done", "priority": "high", "status": "done"})

    high = client.get("/tasks", params={"priority": "high"})
    assert high.status_code == 200
    assert {t["title"] for t in high.json()} == {"High open", "High done"}

    combined = client.get("/tasks", params={"task_status": "open", "priority": "high"})
    assert combined.status_code == 200
    assert [t["title"] for t in combined.json()] == ["High open"]


def test_update_and_invalid_priority(client: TestClient) -> None:
    task_id = client.post("/tasks", json={"title": "Escalate"}).json()["id"]
    updated = client.patch(f"/tasks/{task_id}", json={"priority": "high"})
    assert updated.status_code == 200
    assert updated.json()["priority"] == "high"

    invalid = client.post("/tasks", json={"title": "Bad", "priority": "urgent"})
    assert invalid.status_code == 422
'''
    return [
        {"path": "demo_app/tests/test_priority.py", "content": content, "action": "create"},
    ]


def _spec_002_code() -> list[dict[str, str]]:
    models = '''"""Pydantic models for the Task API."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

TaskStatus = Literal["open", "in_progress", "done"]


class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    status: TaskStatus = "open"


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    status: TaskStatus | None = None


class Task(BaseModel):
    id: int
    title: str
    description: str = ""
    status: TaskStatus = "open"
    created_at: datetime


class CommentCreate(BaseModel):
    author: str = Field(..., min_length=1, max_length=80)
    body: str = Field(..., min_length=1, max_length=500)


class Comment(BaseModel):
    id: int
    task_id: int
    author: str
    body: str
    created_at: datetime
'''
    store = '''"""In-memory repository for tasks and comments."""

from __future__ import annotations

from datetime import UTC, datetime

from task_api.models import Comment, CommentCreate, Task, TaskCreate, TaskStatus, TaskUpdate


class TaskStore:
    """Thread-unsafe in-memory task store suited for the reference demo service."""

    def __init__(self) -> None:
        self._tasks: dict[int, Task] = {}
        self._comments: dict[int, list[Comment]] = {}
        self._next_id: int = 1
        self._next_comment_id: int = 1

    def create(self, payload: TaskCreate) -> Task:
        task = Task(
            id=self._next_id,
            title=payload.title,
            description=payload.description,
            status=payload.status,
            created_at=datetime.now(UTC),
        )
        self._tasks[task.id] = task
        self._comments[task.id] = []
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
        self._comments.pop(task_id, None)
        return self._tasks.pop(task_id, None) is not None

    def add_comment(self, task_id: int, payload: CommentCreate) -> Comment | None:
        if task_id not in self._tasks:
            return None
        comment = Comment(
            id=self._next_comment_id,
            task_id=task_id,
            author=payload.author,
            body=payload.body,
            created_at=datetime.now(UTC),
        )
        self._comments.setdefault(task_id, []).append(comment)
        self._next_comment_id += 1
        return comment

    def list_comments(self, task_id: int) -> list[Comment] | None:
        if task_id not in self._tasks:
            return None
        return sorted(self._comments.get(task_id, []), key=lambda c: c.id)

    def clear(self) -> None:
        self._tasks.clear()
        self._comments.clear()
        self._next_id = 1
        self._next_comment_id = 1
'''
    main = '''"""FastAPI entry point for the sample Task API service."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Response, status

from task_api import __version__
from task_api.models import (
    Comment,
    CommentCreate,
    Task,
    TaskCreate,
    TaskStatus,
    TaskUpdate,
)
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


@app.post(
    "/tasks/{task_id}/comments",
    response_model=Comment,
    status_code=status.HTTP_201_CREATED,
)
def add_comment(task_id: int, payload: CommentCreate) -> Comment:
    comment = store.add_comment(task_id, payload)
    if comment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    return comment


@app.get("/tasks/{task_id}/comments", response_model=list[Comment])
def list_comments(task_id: int) -> list[Comment]:
    comments = store.list_comments(task_id)
    if comments is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    return comments
'''
    return [
        {"path": "demo_app/src/task_api/models.py", "content": models, "action": "update"},
        {"path": "demo_app/src/task_api/store.py", "content": store, "action": "update"},
        {"path": "demo_app/src/task_api/main.py", "content": main, "action": "update"},
    ]


def _spec_002_tests() -> list[dict[str, str]]:
    content = '''"""Tests for task comment endpoints (spec 002)."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_add_and_list_comments(client: TestClient) -> None:
    task_id = client.post("/tasks", json={"title": "Review PR"}).json()["id"]
    first = client.post(
        f"/tasks/{task_id}/comments",
        json={"author": "alice", "body": "LGTM pending tests"},
    )
    assert first.status_code == 201
    comment = first.json()
    assert comment["id"] == 1
    assert comment["task_id"] == task_id
    assert comment["author"] == "alice"

    listed = client.get(f"/tasks/{task_id}/comments")
    assert listed.status_code == 200
    assert len(listed.json()) == 1


def test_comments_missing_task_returns_404(client: TestClient) -> None:
    assert (
        client.post("/tasks/999/comments", json={"author": "a", "body": "b"}).status_code == 404
    )
    assert client.get("/tasks/999/comments").status_code == 404


def test_comment_validation_and_cascade_delete(client: TestClient) -> None:
    task_id = client.post("/tasks", json={"title": "Temp"}).json()["id"]
    bad = client.post(f"/tasks/{task_id}/comments", json={"author": "", "body": ""})
    assert bad.status_code == 422

    client.post(f"/tasks/{task_id}/comments", json={"author": "bob", "body": "noted"})
    assert client.delete(f"/tasks/{task_id}").status_code == 204
    assert client.get(f"/tasks/{task_id}/comments").status_code == 404
'''
    return [
        {"path": "demo_app/tests/test_comments.py", "content": content, "action": "create"},
    ]


def _spec_003_code() -> list[dict[str, str]]:
    models = '''"""Pydantic models for the Task API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, computed_field

TaskStatus = Literal["open", "in_progress", "done"]


class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    status: TaskStatus = "open"
    due_date: date | None = None


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    status: TaskStatus | None = None
    due_date: date | None = None


class Task(BaseModel):
    id: int
    title: str
    description: str = ""
    status: TaskStatus = "open"
    due_date: date | None = None
    created_at: datetime

    @computed_field
    @property
    def is_overdue(self) -> bool:
        if self.due_date is None or self.status == "done":
            return False
        return self.due_date < date.today()
'''
    store = '''"""In-memory repository for tasks."""

from __future__ import annotations

from datetime import UTC, date, datetime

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
            due_date=payload.due_date,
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

    def list_overdue(self, today: date | None = None) -> list[Task]:
        ref = today or date.today()
        overdue = [
            t
            for t in self._tasks.values()
            if t.due_date is not None and t.due_date < ref and t.status != "done"
        ]
        return sorted(overdue, key=lambda t: (t.due_date or ref, t.id))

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
'''
    main = '''"""FastAPI entry point for the sample Task API service."""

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


@app.get("/tasks/overdue", response_model=list[Task])
def list_overdue_tasks() -> list[Task]:
    return store.list_overdue()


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
'''
    return [
        {"path": "demo_app/src/task_api/models.py", "content": models, "action": "update"},
        {"path": "demo_app/src/task_api/store.py", "content": store, "action": "update"},
        {"path": "demo_app/src/task_api/main.py", "content": main, "action": "update"},
    ]


def _spec_003_tests() -> list[dict[str, str]]:
    content = '''"""Tests for due dates and overdue detection (spec 003)."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient


def test_overdue_endpoint_and_flag(client: TestClient) -> None:
    past = (date.today() - timedelta(days=2)).isoformat()
    future = (date.today() + timedelta(days=5)).isoformat()

    t1 = client.post("/tasks", json={"title": "Late", "due_date": past}).json()
    t2 = client.post("/tasks", json={"title": "Done late", "due_date": past, "status": "done"})
    t3 = client.post("/tasks", json={"title": "Upcoming", "due_date": future}).json()
    t4 = client.post("/tasks", json={"title": "No due date"}).json()

    assert t1["is_overdue"] is True
    assert t2.json()["is_overdue"] is False
    assert t3["is_overdue"] is False
    assert t4["is_overdue"] is False

    overdue = client.get("/tasks/overdue")
    assert overdue.status_code == 200
    assert [t["title"] for t in overdue.json()] == ["Late"]


def test_completing_task_clears_overdue(client: TestClient) -> None:
    past = (date.today() - timedelta(days=1)).isoformat()
    task_id = client.post("/tasks", json={"title": "Finish me", "due_date": past}).json()["id"]
    assert len(client.get("/tasks/overdue").json()) == 1

    updated = client.patch(f"/tasks/{task_id}", json={"status": "done"})
    assert updated.status_code == 200
    assert updated.json()["is_overdue"] is False
    assert client.get("/tasks/overdue").json() == []
'''
    return [
        {"path": "demo_app/tests/test_overdue.py", "content": content, "action": "create"},
    ]


def _plan_for_spec(spec_id: str, spec_path: str, revision: int) -> dict[str, Any]:
    if "001" in spec_id:
        return {
            "spec_id": spec_id,
            "spec_path": spec_path,
            "summary": "Add TaskPriority literal field and query filtering on GET /tasks.",
            "tasks": [
                "Extend task_api.models with TaskPriority and priority field defaults.",
                "Update TaskStore.list to filter by status and priority.",
                "Accept optional priority query parameter in GET /tasks.",
                "Add unit tests covering default priority, filtering, updates, and 422 validation.",
            ],
            "target_files": [
                "demo_app/src/task_api/models.py",
                "demo_app/src/task_api/store.py",
                "demo_app/src/task_api/main.py",
            ],
            "test_files": ["demo_app/tests/test_priority.py"],
            "acceptance_criteria": [
                "Default priority is 'medium'.",
                "GET /tasks?priority=high returns only high-priority tasks.",
                "Invalid priority returns HTTP 422.",
            ],
            "risk_notes": ["Backwards-compatible default avoids breaking existing callers."],
            "semver_bump": "minor",
            "revision": revision,
        }
    if "002" in spec_id:
        return {
            "spec_id": spec_id,
            "spec_path": spec_path,
            "summary": "Add CommentCreate/Comment models and task comment endpoints.",
            "tasks": [
                "Add CommentCreate and Comment schemas to task_api.models.",
                "Add add_comment, list_comments, and cascade delete in TaskStore.",
                "Register POST and GET /tasks/{task_id}/comments routes.",
                "Add tests for CRUD, 404 on missing task, 422 validation, and cascade delete.",
            ],
            "target_files": [
                "demo_app/src/task_api/models.py",
                "demo_app/src/task_api/store.py",
                "demo_app/src/task_api/main.py",
            ],
            "test_files": ["demo_app/tests/test_comments.py"],
            "acceptance_criteria": [
                "POST returns 201 with id, task_id, and UTC created_at.",
                "Missing task returns 404 for POST and GET.",
                "Deleting a task clears associated comments.",
            ],
            "risk_notes": ["In-memory comment list grows per task; add bounds if persisted."],
            "semver_bump": "minor",
            "revision": revision,
        }
    if "003" in spec_id:
        return {
            "spec_id": spec_id,
            "spec_path": spec_path,
            "summary": "Add optional due_date, computed is_overdue, and GET /tasks/overdue.",
            "tasks": [
                "Add due_date and computed is_overdue property to Task models.",
                "Implement TaskStore.list_overdue sorted by (due_date, id).",
                "Register GET /tasks/overdue before GET /tasks/{task_id}.",
                "Add tests covering overdue flags, done exclusion, and route ordering.",
            ],
            "target_files": [
                "demo_app/src/task_api/models.py",
                "demo_app/src/task_api/store.py",
                "demo_app/src/task_api/main.py",
            ],
            "test_files": ["demo_app/tests/test_overdue.py"],
            "acceptance_criteria": [
                "Tasks with past due_date and status != done return is_overdue=True.",
                "GET /tasks/overdue is not shadowed by /tasks/{task_id}.",
            ],
            "risk_notes": ["Uses local date.today(); timezone awareness is out of scope."],
            "semver_bump": "minor",
            "revision": revision,
        }
    return {
        "spec_id": spec_id,
        "spec_path": spec_path,
        "summary": f"Implement requested feature spec {spec_id}.",
        "tasks": ["Update service models and route handlers.", "Add regression tests."],
        "target_files": ["demo_app/src/task_api/main.py"],
        "test_files": ["demo_app/tests/test_tasks.py"],
        "acceptance_criteria": ["Existing tests and coverage baseline remain intact."],
        "risk_notes": ["Fallback generic plan generated by MockLLMClient."],
        "semver_bump": "patch",
        "revision": revision,
    }


def _apply_code_faults(edits: list[dict[str, str]], faults: FaultInjection) -> list[dict[str, str]]:
    if not edits:
        return edits
    result = [dict(e) for e in edits]
    if faults.inject_secret:
        key = _synthetic_fake_aws_key()
        result.append(
            {
                "path": "demo_app/src/task_api/debug_cfg.py",
                "content": f'"""Fault-injected file."""\nDEMO_KEY = "{key}"\n',
                "action": "create",
            }
        )
    if faults.force_lint_error:
        result[0]["content"] = "import unused_module_placeholder\n" + result[0]["content"]
    if faults.force_sast_issue:
        result.append(
            {
                "path": "demo_app/src/task_api/unsafe_helper.py",
                "content": (
                    '"""Fault-injected SAST sample."""\n'
                    "import subprocess\n\n"
                    "def run_cmd(cmd: str) -> int:\n"
                    "    return subprocess.call(cmd, shell=True)\n"
                ),
                "action": "create",
            }
        )
    if faults.drop_coverage:
        uncovered_lines = "\n".join(f"    x += {i}" for i in range(1, 30))
        result.append(
            {
                "path": "demo_app/src/task_api/uncovered_branch.py",
                "content": (
                    '"""Fault-injected uncovered module to verify coverage gate."""\n\n'
                    "def never_called() -> int:\n"
                    "    x = 0\n"
                    f"{uncovered_lines}\n"
                    "    return x\n"
                ),
                "action": "create",
            }
        )
    return result


class MockLLMClient:
    """Offline, deterministic LLM client for tests and local reference walkthroughs."""

    def __init__(
        self, faults: FaultInjection | None = None, model: str = "mock-factory-v1"
    ) -> None:
        self.faults = faults or FaultInjection()
        self.model = model
        self._review_calls = 0

    def generate(self, request: LLMRequest) -> LLMResponse:
        extra = self.faults.inflate_tokens
        if request.role == "planner":
            plan = _plan_for_spec(request.spec_id, request.spec_path, request.revision)
            if request.feedback:
                plan["risk_notes"].append(f"Revision feedback incorporated: {request.feedback}")
            return LLMResponse(
                content=plan["summary"],
                structured_data=plan,
                prompt_tokens=600 + extra,
                completion_tokens=300,
                model=self.model,
                provider="mock",
            )

        if request.role == "coder":
            if "001" in request.spec_id:
                edits = _spec_001_code()
            elif "002" in request.spec_id:
                edits = _spec_002_code()
            elif "003" in request.spec_id:
                edits = _spec_003_code()
            else:
                edits = []
            edits = _apply_code_faults(edits, self.faults)
            data = {
                "spec_id": request.spec_id,
                "summary": f"Implemented {request.spec_id} on isolated feature branch.",
                "edits": edits,
                "commit_message": f"feat(task-api): implement {request.spec_id}",
            }
            return LLMResponse(
                content=data["summary"],
                structured_data=data,
                prompt_tokens=900 + extra,
                completion_tokens=650,
                model=self.model,
                provider="mock",
            )

        if request.role == "tester":
            if self.faults.drop_coverage:
                edits: list[dict[str, str]] = []
            elif "001" in request.spec_id:
                edits = _spec_001_tests()
            elif "002" in request.spec_id:
                edits = _spec_002_tests()
            elif "003" in request.spec_id:
                edits = _spec_003_tests()
            else:
                edits = []
            data = {
                "spec_id": request.spec_id,
                "summary": f"Generated {len(edits)} test module(s) for {request.spec_id}.",
                "edits": edits,
                "commit_message": f"test(task-api): add tests for {request.spec_id}",
            }
            return LLMResponse(
                content=data["summary"],
                structured_data=data,
                prompt_tokens=700 + extra,
                completion_tokens=450,
                model=self.model,
                provider="mock",
            )

        if request.role == "reviewer":
            self._review_calls += 1
            policy_passed = bool(request.metadata.get("policy_passed", True))
            blocking_failures = list(request.metadata.get("blocking_failures", []))
            if self._review_calls <= self.faults.force_review_changes:
                data = {
                    "recommendation": "changes_requested",
                    "summary": "Reviewer requested an additional rework pass before PR approval.",
                    "findings": [
                        {
                            "severity": "blocking",
                            "file_path": "demo_app/src/task_api/main.py",
                            "message": "Simulated review finding for rework loop verification.",
                        }
                    ],
                }
            elif not policy_passed:
                findings = [
                    {
                        "severity": "blocking",
                        "file_path": "policy",
                        "message": failure,
                    }
                    for failure in blocking_failures
                ]
                data = {
                    "recommendation": "changes_requested",
                    "summary": "Blocking policy gate(s) failed; PR cannot be approved.",
                    "findings": findings,
                }
            else:
                data = {
                    "recommendation": "approve",
                    "summary": (
                        "Changes match the approved plan, adhere to ADRs, and pass all "
                        "deterministic CI and policy gates."
                    ),
                    "findings": [],
                }
            return LLMResponse(
                content=data["summary"],
                structured_data=data,
                prompt_tokens=500 + extra,
                completion_tokens=200,
                model=self.model,
                provider="mock",
            )

        # release_manager
        spec_summary = str(request.metadata.get("plan_summary", request.spec_id))
        coverage = float(request.metadata.get("coverage_percent", 0.0))
        notes = (
            f"# Release Notes — {request.spec_id}\n\n"
            f"## Summary\n{spec_summary}\n\n"
            f"## Verification\n"
            f"- Unit tests: passed\n"
            f"- Coverage: {coverage:.1f}%\n"
            f"- Policy gates: passed\n"
            f"- Reference build classification: production-grade reference build\n"
        )
        return LLMResponse(
            content=notes,
            structured_data={"notes_markdown": notes},
            prompt_tokens=350 + extra,
            completion_tokens=220,
            model=self.model,
            provider="mock",
        )
