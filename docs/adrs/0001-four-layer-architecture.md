# ADR-0001: Four-Layer Software Factory Architecture

- **Status:** Accepted
- **Date:** 2026-12-19

## Context
Ad-hoc coding-agent scripts conflate prompt retrieval, workflow routing, side-effecting tool execution, and governance controls. That makes least-privilege enforcement, replayable audits, and deterministic CI gating impractical.

## Decision
Partition the factory into four explicit layers with narrow interfaces:
1. **Context layer:** Indexes target source, specs, ADRs, and service catalogue; returns role-scoped bundles with line-level citations.
2. **Orchestration layer:** Owns stateful routing, bounded rework loops, and human approval interrupts.
3. **Execution layer:** Performs isolated Git operations, allowlisted writes, deterministic CI scans, and release packaging.
4. **Control layer:** Enforces identity/RBAC, budgets, kill switch, tamper-evident audit logging, and blocking policy gates.

## Consequences
- Positive: Agents cannot self-approve, bypass CI, or write outside role boundaries.
- Positive: Every layer is independently unit-testable with zero external infrastructure.
- Negative: Slightly more boilerplate and explicit schema definitions than a single-loop script.
