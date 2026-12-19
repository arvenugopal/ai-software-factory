# Spec 002: Task Comments Endpoints

- **Service:** `task-api`
- **Type:** feature
- **Version Bump:** minor
- **Owner:** platform-core

## Summary
Enable users to append and retrieve lightweight discussion comments on existing tasks.

## Requirements
1. Add Pydantic models `CommentCreate(author: str, body: str)` and `Comment(id: int, task_id: int, author: str, body: str, created_at: datetime)`.
   - `author`: min length 1, max length 80.
   - `body`: min length 1, max length 500.
2. Extend `TaskStore` with:
   - `add_comment(task_id: int, payload: CommentCreate) -> Comment | None`
   - `list_comments(task_id: int) -> list[Comment] | None`
   - Deleting a task removes its associated comments.
3. Add routes:
   - `POST /tasks/{task_id}/comments` returning `201 Created` (`404` if task does not exist).
   - `GET /tasks/{task_id}/comments` returning `200 OK` ordered by `id` (`404` if task does not exist).

## Acceptance Criteria
- Posting a valid comment returns `201` with generated `id`, `task_id`, and UTC `created_at`.
- Posting or listing comments for a non-existent task returns `404`.
- Empty `author` or `body` returns `422`.
- Deleting a task cleans up its comments so recreating or inspecting yields no orphaned records.
- Coverage stays at or above baseline (>= 90%).

## Out of Scope
- Comment editing, deletion, threading, or user authentication integration.
