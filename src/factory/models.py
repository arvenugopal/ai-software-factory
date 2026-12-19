"""Shared Pydantic schemas across all four factory layers."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

AgentRole = Literal["planner", "coder", "tester", "reviewer", "release_manager"]
DocType = Literal["source", "test", "spec", "adr", "catalogue"]
DecisionOutcome = Literal["allow", "deny", "pass", "fail", "halt", "info"]
CheckpointName = Literal["plan", "pr", "release"]
HumanDecisionKind = Literal["approve", "reject", "revise"]
PolicySeverity = Literal["BLOCK", "WARN"]


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class DocumentChunk(BaseModel):
    chunk_id: str
    doc_type: DocType
    source_path: str
    symbol_or_heading: str
    start_line: int
    end_line: int
    content: str
    content_hash: str


class Citation(BaseModel):
    chunk_id: str
    source_path: str
    doc_type: DocType
    start_line: int
    end_line: int
    score: float
    snippet: str


class ContextBundle(BaseModel):
    role: AgentRole
    query: str
    chunks: list[DocumentChunk]
    citations: list[Citation]
    estimated_tokens: int


class IndexStats(BaseModel):
    total_files: int
    total_chunks: int
    reindexed_files: int
    skipped_files: int
    by_doc_type: dict[str, int]


class FileEdit(BaseModel):
    path: str
    content: str
    action: Literal["create", "update"] = "update"


class PlanArtifact(BaseModel):
    spec_id: str
    spec_path: str
    summary: str
    tasks: list[str]
    target_files: list[str]
    test_files: list[str]
    acceptance_criteria: list[str]
    risk_notes: list[str] = Field(default_factory=list)
    semver_bump: Literal["patch", "minor", "major"] = "minor"
    citations: list[Citation] = Field(default_factory=list)
    revision: int = 1


class CodeChangeSet(BaseModel):
    spec_id: str
    summary: str
    edits: list[FileEdit]
    commit_message: str
    citations: list[Citation] = Field(default_factory=list)


class TestChangeSet(BaseModel):
    spec_id: str
    summary: str
    edits: list[FileEdit]
    commit_message: str
    citations: list[Citation] = Field(default_factory=list)


class SecretFinding(BaseModel):
    file_path: str
    line_number: int
    rule_id: str
    severity: Literal["HIGH", "CRITICAL"] = "CRITICAL"
    redacted_preview: str


class CheckResult(BaseModel):
    name: str
    status: Literal["pass", "fail", "skipped_offline", "skipped_unavailable"]
    summary: str
    high_or_critical_count: int = 0
    details: dict[str, Any] = Field(default_factory=dict)


class CIReport(BaseModel):
    passed: bool
    baseline_coverage: float
    coverage_percent: float
    coverage_delta: float
    lint: CheckResult
    unit_tests: CheckResult
    sast: CheckResult
    dependency_scan: CheckResult
    secret_scan: CheckResult
    secret_findings: list[SecretFinding] = Field(default_factory=list)


class ReviewFinding(BaseModel):
    severity: Literal["info", "warn", "blocking"]
    file_path: str
    message: str


class ReviewReport(BaseModel):
    recommendation: Literal["approve", "changes_requested", "reject"]
    summary: str
    findings: list[ReviewFinding] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)


class PolicyRuleResult(BaseModel):
    rule_id: str
    description: str
    severity: PolicySeverity
    passed: bool
    message: str


class PolicyEvaluation(BaseModel):
    passed: bool
    blocking_failures: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    results: list[PolicyRuleResult] = Field(default_factory=list)


class HumanDecision(BaseModel):
    checkpoint: CheckpointName
    decision: HumanDecisionKind
    actor: str
    comment: str = ""
    timestamp: str = Field(default_factory=utc_now_iso)


class ReleaseArtifact(BaseModel):
    version: str
    tag: str
    image_ref: str
    build_mode: Literal["docker", "dry_run_manifest"]
    manifest_digest: str
    release_notes_path: str
    notes_markdown: str
    citations: list[Citation] = Field(default_factory=list)


class AuditEntry(BaseModel):
    seq: int
    timestamp: str
    run_id: str
    event_type: str
    actor: str
    role: AgentRole | None = None
    action: str
    decision: DecisionOutcome
    details: dict[str, Any] = Field(default_factory=dict)
    citations: list[Citation] = Field(default_factory=list)
    prev_hash: str
    entry_hash: str


class BudgetSnapshot(BaseModel):
    run_total_tokens: int
    run_total_cost_usd: float
    run_max_tokens: int
    run_max_cost_usd: float
    by_role_tokens: dict[str, int]
    by_role_cost_usd: dict[str, float]
