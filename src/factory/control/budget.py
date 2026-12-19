"""Per-agent and per-run token and USD cost budget enforcement."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from factory.control.audit import AuditLogger
from factory.models import AgentRole, BudgetSnapshot


class BudgetExceededError(RuntimeError):
    """Raised when an LLM call would breach per-agent or per-run caps."""


class BudgetTracker:
    """Tracks prompt/completion tokens and cost with hard-cap enforcement."""

    def __init__(
        self,
        *,
        run_max_tokens: int,
        run_max_cost_usd: float,
        agent_limits: dict[str, dict[str, float | int]],
        model_pricing_per_1k: dict[str, dict[str, float]],
        audit: AuditLogger | None = None,
    ) -> None:
        self.run_max_tokens = run_max_tokens
        self.run_max_cost_usd = run_max_cost_usd
        self.agent_limits = agent_limits
        self.model_pricing_per_1k = model_pricing_per_1k
        self._audit = audit
        self.run_total_tokens = 0
        self.run_total_cost_usd = 0.0
        self.by_role_tokens: dict[str, int] = {}
        self.by_role_cost_usd: dict[str, float] = {}
        self.exceeded = False

    @classmethod
    def from_yaml(
        cls,
        path: Path,
        audit: AuditLogger | None = None,
        *,
        run_max_tokens_override: int | None = None,
        run_max_cost_override: float | None = None,
    ) -> BudgetTracker:
        raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        run_limits = raw.get("run_limits", {})
        return cls(
            run_max_tokens=int(
                run_max_tokens_override
                if run_max_tokens_override is not None
                else run_limits.get("max_tokens", 40000)
            ),
            run_max_cost_usd=float(
                run_max_cost_override
                if run_max_cost_override is not None
                else run_limits.get("max_cost_usd", 1.50)
            ),
            agent_limits=raw.get("agent_limits", {}),
            model_pricing_per_1k=raw.get("model_pricing_per_1k", {}),
            audit=audit,
        )

    def estimate_cost(self, model: str, prompt_tokens: int, completion_tokens: int) -> float:
        pricing = self.model_pricing_per_1k.get(model) or self.model_pricing_per_1k.get(
            "default", {"prompt": 0.003, "completion": 0.015}
        )
        cost = (prompt_tokens / 1000.0) * float(pricing["prompt"]) + (
            completion_tokens / 1000.0
        ) * float(pricing["completion"])
        return round(cost, 6)

    def snapshot(self) -> BudgetSnapshot:
        return BudgetSnapshot(
            run_total_tokens=self.run_total_tokens,
            run_total_cost_usd=round(self.run_total_cost_usd, 6),
            run_max_tokens=self.run_max_tokens,
            run_max_cost_usd=self.run_max_cost_usd,
            by_role_tokens=dict(self.by_role_tokens),
            by_role_cost_usd={k: round(v, 6) for k, v in self.by_role_cost_usd.items()},
        )

    def check_and_record(
        self,
        role: AgentRole,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
    ) -> BudgetSnapshot:
        delta_tokens = prompt_tokens + completion_tokens
        delta_cost = self.estimate_cost(model, prompt_tokens, completion_tokens)

        role_tokens_after = self.by_role_tokens.get(role, 0) + delta_tokens
        role_cost_after = round(self.by_role_cost_usd.get(role, 0.0) + delta_cost, 6)
        run_tokens_after = self.run_total_tokens + delta_tokens
        run_cost_after = round(self.run_total_cost_usd + delta_cost, 6)

        role_cap = self.agent_limits.get(role, {})
        role_max_tokens = int(role_cap.get("max_tokens", self.run_max_tokens))
        role_max_cost = float(role_cap.get("max_cost_usd", self.run_max_cost_usd))

        breach_reason: str | None = None
        if role_tokens_after > role_max_tokens:
            breach_reason = f"{role} token cap exceeded ({role_tokens_after} > {role_max_tokens})"
        elif role_cost_after > role_max_cost:
            breach_reason = (
                f"{role} cost cap exceeded (${role_cost_after:.4f} > ${role_max_cost:.4f})"
            )
        elif run_tokens_after > self.run_max_tokens:
            breach_reason = f"run token cap exceeded ({run_tokens_after} > {self.run_max_tokens})"
        elif run_cost_after > self.run_max_cost_usd:
            breach_reason = (
                f"run cost cap exceeded (${run_cost_after:.4f} > ${self.run_max_cost_usd:.4f})"
            )

        if breach_reason is not None:
            self.exceeded = True
            if self._audit is not None:
                self._audit.record(
                    event_type="budget_check",
                    actor=f"svc-factory-{role}",
                    role=role,
                    action="llm.budget",
                    decision="halt",
                    details={
                        "reason": breach_reason,
                        "model": model,
                        "delta_tokens": delta_tokens,
                        "delta_cost_usd": delta_cost,
                    },
                )
            raise BudgetExceededError(breach_reason)

        self.by_role_tokens[role] = role_tokens_after
        self.by_role_cost_usd[role] = role_cost_after
        self.run_total_tokens = run_tokens_after
        self.run_total_cost_usd = run_cost_after

        if self._audit is not None:
            self._audit.record(
                event_type="budget_check",
                actor=f"svc-factory-{role}",
                role=role,
                action="llm.budget",
                decision="allow",
                details={
                    "model": model,
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "delta_cost_usd": delta_cost,
                    "run_total_tokens": self.run_total_tokens,
                    "run_total_cost_usd": self.run_total_cost_usd,
                },
            )
        return self.snapshot()
