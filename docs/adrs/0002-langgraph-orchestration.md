# ADR-0002: LangGraph Over Temporal for Reference Build

- **Status:** Accepted
- **Date:** 2026-12-19

## Context
The orchestration layer requires conditional routing, bounded retry/rework edges, and durable pause/resume across three human approval checkpoints. The two primary candidates are LangGraph and Temporal.

## Decision
Use **LangGraph** with `langgraph-checkpoint-sqlite` for this reference build.

## Alternatives Considered
- **Temporal:** Superior for multi-day enterprise SLAs, polyglot workers, and distributed failure recovery, but requires running a Temporal server cluster even for local evaluation and adds significant operational weight for a reference build.

## Consequences
- Positive: Single-process local execution with SQLite checkpoint persistence across CLI invocations.
- Positive: First-class `interrupt()` and `Command(resume=...)` primitives map directly to human checkpoints.
- Trade-off: At high concurrency or multi-region scale, swap the orchestration engine to Temporal while reusing the Context, Execution, and Control layers unchanged.
