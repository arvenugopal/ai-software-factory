"""Serializable LangGraph state schema for the AI software factory."""

from __future__ import annotations

from typing import Any, TypedDict


class FactoryState(TypedDict, total=False):
    run_id: str
    spec_id: str
    spec_path: str
    spec_text: str
    branch_name: str
    status: str
    max_iterations: int
    iteration: int
    plan_revision: int
    human_feedback: str
    index_stats: dict[str, Any]
    plan: dict[str, Any]
    code_changes: dict[str, Any]
    test_changes: dict[str, Any]
    ci_report: dict[str, Any]
    policy_evaluation: dict[str, Any]
    review_report: dict[str, Any]
    pr_artifact: dict[str, Any]
    release_notes_draft: str
    release_citations: list[dict[str, Any]]
    release_artifact: dict[str, Any]
    human_decisions: list[dict[str, Any]]
    approved_checkpoints: list[str]
    budget_snapshot: dict[str, Any]
    error: str
