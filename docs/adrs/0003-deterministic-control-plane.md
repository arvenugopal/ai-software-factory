# ADR-0003: Deterministic Control Plane and Hash-Chained Audit Log

- **Status:** Accepted
- **Date:** 2026-12-19

## Context
LLM outputs are probabilistic and cannot be trusted as the sole gatekeeper for security, coverage, or release compliance.

## Decision
All policy evaluation, secret scanning, coverage comparisons, budget caps, and permission checks execute in deterministic Python code outside model control. Every decision, citation, tool call, budget charge, and human approval is appended to a SHA-256 hash-chained JSONL audit log (`prev_hash` -> `entry_hash`).

## Consequences
- Positive: Tampering with or deleting historical audit lines is deterministically detectable via `AuditLogger.verify_chain`.
- Positive: Blocking rules (coverage drop, secret finding, high/critical SAST) cannot be overridden by persuasive model commentary.
- Trade-off: Local JSONL files are not WORM storage; enterprise deployments should replicate entries to S3 Object Lock or a SIEM.
