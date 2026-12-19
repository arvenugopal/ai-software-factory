"""Unit tests for the context layer: indexing, caching, citations, and role scoping."""

from __future__ import annotations

from pathlib import Path

from factory.context import ContextService
from factory.control import AuditLogger, PermissionGuard


def test_index_and_incremental_cache(tmp_path: Path, repo_root: Path) -> None:
    cache = tmp_path / "index_cache.json"
    svc = ContextService(repo_root=repo_root, cache_path=cache)

    first = svc.index()
    assert first.total_files > 0
    assert first.total_chunks > 0
    assert first.reindexed_files == first.total_files
    assert first.skipped_files == 0

    second = svc.index()
    assert second.skipped_files == second.total_files
    assert second.reindexed_files == 0


def test_retrieve_returns_valid_citations_and_respects_role_scope(
    tmp_path: Path, repo_root: Path
) -> None:
    audit = AuditLogger(tmp_path / "audit.jsonl", run_id="ctx-1")
    perms = PermissionGuard.from_yaml(repo_root / "policies" / "permissions.yaml", audit=audit)
    svc = ContextService(
        repo_root=repo_root,
        cache_path=tmp_path / "cache.json",
        permissions=perms,
        audit=audit,
    )
    svc.index()

    planner_bundle = svc.retrieve("priority task filter ADR", role="planner", top_k=6)
    assert len(planner_bundle.citations) > 0
    for c in planner_bundle.citations:
        assert c.start_line >= 1
        assert c.end_line >= c.start_line
        assert c.doc_type in {"spec", "adr", "catalogue", "source"}

    release_bundle = svc.retrieve("task-api tier SLA catalogue", role="release_manager", top_k=5)
    assert len(release_bundle.citations) > 0
    assert all(c.doc_type in {"spec", "adr", "catalogue"} for c in release_bundle.citations)

    trimmed = svc.retrieve("task store create list update", role="coder", top_k=8, max_tokens=150)
    assert len(trimmed.chunks) >= 1
    assert trimmed.estimated_tokens <= 400  # First chunk always included, subsequent trimmed

    ok, err = AuditLogger.verify_chain(audit.log_path)
    assert ok, err
