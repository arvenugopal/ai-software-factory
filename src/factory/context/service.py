"""Role-scoped context service with permission enforcement, token trimming, and citations."""

from __future__ import annotations

from pathlib import Path

from factory.context.indexer import ContextIndexer
from factory.context.retriever import BM25Retriever, ContextRetriever, make_citation
from factory.control.audit import AuditLogger
from factory.control.identity import PermissionDeniedError, PermissionGuard
from factory.models import AgentRole, Citation, ContextBundle, DocumentChunk, IndexStats

ROLE_DOC_TYPES: dict[AgentRole, set[str]] = {
    "planner": {"spec", "adr", "catalogue", "source"},
    "coder": {"spec", "adr", "source"},
    "tester": {"spec", "source", "test"},
    "reviewer": {"spec", "adr", "source", "test", "catalogue"},
    "release_manager": {"spec", "adr", "catalogue"},
}


def estimate_tokens(text: str) -> int:
    # Conservative ~4 chars/token heuristic for deterministic local budgeting.
    return max(1, (len(text) + 3) // 4)


class ContextService:
    """Indexes target assets and serves cited context bundles scoped by agent role."""

    def __init__(
        self,
        repo_root: Path,
        *,
        cache_path: Path | None = None,
        retriever: ContextRetriever | None = None,
        permissions: PermissionGuard | None = None,
        audit: AuditLogger | None = None,
    ) -> None:
        self.repo_root = repo_root
        self.indexer = ContextIndexer(cache_path=cache_path)
        self.retriever: ContextRetriever = retriever or BM25Retriever()
        self.permissions = permissions
        self.audit = audit
        self._chunks: list[DocumentChunk] = []
        self._stats: IndexStats | None = None

    def index(self, repo_root: Path | None = None) -> IndexStats:
        root = repo_root or self.repo_root
        chunks, stats = self.indexer.index_repo(root)
        self._chunks = chunks
        self._stats = stats
        self.retriever.load(chunks)
        if self.audit is not None:
            self.audit.record(
                event_type="context_index",
                actor="context-layer",
                action="index",
                decision="info",
                details=stats.model_dump(),
            )
        return stats

    def retrieve(
        self,
        query: str,
        *,
        role: AgentRole,
        doc_types: set[str] | None = None,
        top_k: int = 8,
        max_tokens: int = 4000,
    ) -> ContextBundle:
        if not self._chunks:
            self.index()
        if self.permissions is not None:
            self.permissions.authorize_tool(role, "context.retrieve")

        allowed_types = ROLE_DOC_TYPES[role]
        effective_types = allowed_types if doc_types is None else (doc_types & allowed_types)
        candidates = self.retriever.search(query, doc_types=effective_types, top_k=top_k * 2)

        selected_chunks: list[DocumentChunk] = []
        citations: list[Citation] = []
        total_tokens = 0

        for chunk, score in candidates:
            if len(selected_chunks) >= top_k:
                break
            if self.permissions is not None:
                try:
                    self.permissions.authorize_read(role, chunk.source_path)
                except PermissionDeniedError:
                    continue
            chunk_tokens = estimate_tokens(chunk.content)
            if selected_chunks and total_tokens + chunk_tokens > max_tokens:
                continue
            selected_chunks.append(chunk)
            citations.append(make_citation(chunk, score))
            total_tokens += chunk_tokens

        bundle = ContextBundle(
            role=role,
            query=query,
            chunks=selected_chunks,
            citations=citations,
            estimated_tokens=total_tokens,
        )
        if self.audit is not None:
            self.audit.record(
                event_type="context_retrieve",
                actor=f"svc-factory-{role}",
                role=role,
                action="context.retrieve",
                decision="allow",
                details={
                    "query": query,
                    "returned_chunks": len(selected_chunks),
                    "estimated_tokens": total_tokens,
                },
                citations=citations,
            )
        return bundle
