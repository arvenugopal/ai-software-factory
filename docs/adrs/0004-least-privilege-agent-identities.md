# ADR-0004: Least-Privilege Per-Agent Identities

- **Status:** Accepted
- **Date:** 2026-12-19

## Context
A single shared identity across planning, coding, testing, reviewing, and releasing violates separation of duties and expands blast radius if a prompt injection occurs.

## Decision
Assign each role an explicit `AgentIdentity` loaded from `policies/permissions.yaml` with default-deny enforcement:
- `planner` and `reviewer` are strictly read-only.
- `coder` may write only target source files (`demo_app/src/**`, `demo_app/pyproject.toml`).
- `tester` may write only test files (`demo_app/tests/**`).
- `release_manager` may write only `releases/**` and invoke `tag` only after explicit human release approval.
No agent may modify `policies/`, `.github/`, `terraform/`, or `.factory/audit/`.

## Consequences
- Positive: Unauthorized path writes, path-traversal attempts, or forbidden Git operations fail closed and raise a policy violation.
- Positive: Separation between code author (`coder`) and test author (`tester`) reduces self-grading bias.
