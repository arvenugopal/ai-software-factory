# Spec 003: Due Dates and Overdue Task Detection

- **Service:** `task-api`
- **Type:** feature
- **Version Bump:** minor
- **Owner:** platform-core

## Summary
Add optional ISO-8601 due dates to tasks and expose overdue detection so downstream schedulers can flag late work.

## Requirements
1. `TaskCreate`, `TaskUpdate`, and `Task` accept optional `due_date: date | None = None`.
2. Add computed/serialized boolean field `is_overdue` on `Task` (`True` only when `due_date` is set, `due_date < date.today()`, and `status != "done"`).
3. Extend `TaskStore.list_overdue(today: date | None = None) -> list[Task]` returning overdue tasks ordered by `(due_date, id)`.
4. Add route `GET /tasks/overdue` registered before `/tasks/{task_id}` to avoid path-parameter shadowing.

## Acceptance Criteria
- Tasks without `due_date` or with `status == "done"` report `is_overdue: false`.
- Tasks with a past `due_date` and `status != "done"` report `is_overdue: true` and appear in `GET /tasks/overdue`.
- Updating `due_date` to a future date or marking a task `"done"` clears overdue status.
- Coverage remains at or above baseline (>= 90%).

## Out of Scope
- Timezone-aware user calendars or recurring tasks.
