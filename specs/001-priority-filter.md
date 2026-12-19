# Spec 001: Task Priority Field and Filtering

- **Service:** `task-api`
- **Type:** feature
- **Version Bump:** minor
- **Owner:** platform-core

## Summary
Add a `priority` attribute to tasks so callers can classify urgency and filter task listings by priority.

## Requirements
1. Define `TaskPriority = Literal["low", "medium", "high"]`.
2. `TaskCreate` accepts optional `priority: TaskPriority = "medium"`.
3. `TaskUpdate` accepts optional `priority: TaskPriority | None = None`.
4. `Task` exposes `priority: TaskPriority = "medium"`.
5. `TaskStore.list(status=None, priority=None)` filters by `priority` when provided (combinable with `status`).
6. `GET /tasks` accepts optional query parameter `priority: TaskPriority | None = None`.

## Acceptance Criteria
- Creating a task without `priority` defaults to `"medium"`.
- Creating or updating a task with an invalid priority returns HTTP `422`.
- `GET /tasks?priority=high` returns only high-priority tasks.
- Combined `GET /tasks?task_status=open&priority=high` filters on both fields.
- Existing CRUD behavior and coverage baseline (>= 90%) remain intact.

## Out of Scope
- Priority-based sorting or SLA escalation notifications.
