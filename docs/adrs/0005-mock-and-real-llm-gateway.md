# ADR-0005: Dual-Mode LLM Gateway (Mock Local vs Real Provider)

- **Status:** Accepted
- **Date:** 2026-12-19

## Context
CI pipelines, security tests, and reviewer walkthroughs must run reproducibly without live API keys or external network flakiness, while teams evaluating real models need an environment-configured provider adapter.

## Decision
Expose a single `LLMClient` protocol with two implementations:
- `MockLLMClient` (`FACTORY_MODE=local`): deterministic spec-aware fixtures for the three sample specs, reproducible token/cost telemetry, and fault-injection flags for negative policy testing.
- `RealLLMClient` (`FACTORY_MODE=real`): HTTP adapter configured via `FACTORY_LLM_PROVIDER`, `FACTORY_LLM_MODEL`, and provider API key environment variables (`ANTHROPIC_API_KEY` or `OPENAI_API_KEY`).

## Consequences
- Positive: Full unit, integration, and E2E suites pass offline with zero API spend.
- Positive: Both modes pass through identical kill-switch, budget, and audit instrumentation.
