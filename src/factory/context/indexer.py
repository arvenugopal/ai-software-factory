"""AST-, heading-, and YAML-aware indexer with incremental SHA-256 caching."""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path

from factory.models import DocType, DocumentChunk, IndexStats


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _chunk_id(source_path: str, start_line: int, end_line: int, symbol: str) -> str:
    raw = f"{source_path}:{start_line}-{end_line}:{symbol}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _classify_file(rel_path: str) -> DocType | None:
    posix = rel_path.replace("\\", "/")
    if posix.startswith("specs/") and posix.endswith(".md"):
        return "spec"
    if posix.startswith("docs/adrs/") and posix.endswith(".md"):
        return "adr"
    if posix.startswith("catalogue/") and posix.endswith((".yaml", ".yml")):
        return "catalogue"
    if posix.startswith("demo_app/tests/") and posix.endswith(".py"):
        return "test"
    if posix.startswith("demo_app/src/") and posix.endswith(".py"):
        return "source"
    if posix == "demo_app/pyproject.toml":
        return "source"
    return None


def _chunk_python(
    rel_path: str, doc_type: DocType, text: str, file_hash: str
) -> list[DocumentChunk]:
    lines = text.splitlines()
    if not lines:
        return []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [
            DocumentChunk(
                chunk_id=_chunk_id(rel_path, 1, len(lines), "module"),
                doc_type=doc_type,
                source_path=rel_path,
                symbol_or_heading="module",
                start_line=1,
                end_line=len(lines),
                content=text,
                content_hash=file_hash,
            )
        ]

    chunks: list[DocumentChunk] = []
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            start = node.lineno
            end = getattr(node, "end_lineno", None) or start
            snippet = "\n".join(lines[start - 1 : end])
            chunks.append(
                DocumentChunk(
                    chunk_id=_chunk_id(rel_path, start, end, node.name),
                    doc_type=doc_type,
                    source_path=rel_path,
                    symbol_or_heading=node.name,
                    start_line=start,
                    end_line=end,
                    content=snippet,
                    content_hash=file_hash,
                )
            )
    if not chunks:
        chunks.append(
            DocumentChunk(
                chunk_id=_chunk_id(rel_path, 1, len(lines), "module"),
                doc_type=doc_type,
                source_path=rel_path,
                symbol_or_heading="module",
                start_line=1,
                end_line=len(lines),
                content=text,
                content_hash=file_hash,
            )
        )
    else:
        # Include module header (imports/constants) if before first symbol
        first_line = min(c.start_line for c in chunks)
        if first_line > 1:
            header = "\n".join(lines[: first_line - 1]).strip()
            if header:
                chunks.insert(
                    0,
                    DocumentChunk(
                        chunk_id=_chunk_id(rel_path, 1, first_line - 1, "module_header"),
                        doc_type=doc_type,
                        source_path=rel_path,
                        symbol_or_heading="module_header",
                        start_line=1,
                        end_line=first_line - 1,
                        content="\n".join(lines[: first_line - 1]),
                        content_hash=file_hash,
                    ),
                )
    return chunks


def _chunk_markdown(
    rel_path: str, doc_type: DocType, text: str, file_hash: str
) -> list[DocumentChunk]:
    lines = text.splitlines()
    if not lines:
        return []
    headings: list[tuple[int, str]] = []
    for idx, line in enumerate(lines, start=1):
        stripped = line.lstrip()
        if stripped.startswith("#"):
            title = stripped.lstrip("#").strip() or "section"
            headings.append((idx, title))
    if not headings:
        return [
            DocumentChunk(
                chunk_id=_chunk_id(rel_path, 1, len(lines), "document"),
                doc_type=doc_type,
                source_path=rel_path,
                symbol_or_heading="document",
                start_line=1,
                end_line=len(lines),
                content=text,
                content_hash=file_hash,
            )
        ]

    chunks: list[DocumentChunk] = []
    for i, (start, title) in enumerate(headings):
        end = headings[i + 1][0] - 1 if i + 1 < len(headings) else len(lines)
        content = "\n".join(lines[start - 1 : end]).rstrip()
        if not content:
            continue
        chunks.append(
            DocumentChunk(
                chunk_id=_chunk_id(rel_path, start, end, title),
                doc_type=doc_type,
                source_path=rel_path,
                symbol_or_heading=title,
                start_line=start,
                end_line=end,
                content=content,
                content_hash=file_hash,
            )
        )
    return chunks


def _chunk_catalogue_yaml(rel_path: str, text: str, file_hash: str) -> list[DocumentChunk]:
    lines = text.splitlines()
    if not lines:
        return []
    entry_starts: list[tuple[int, str]] = []
    for idx, line in enumerate(lines, start=1):
        stripped = line.lstrip()
        if stripped.startswith("- id:"):
            svc_id = stripped.split(":", 1)[1].strip()
            entry_starts.append((idx, f"service:{svc_id}"))
    if not entry_starts:
        return [
            DocumentChunk(
                chunk_id=_chunk_id(rel_path, 1, len(lines), "catalogue"),
                doc_type="catalogue",
                source_path=rel_path,
                symbol_or_heading="catalogue",
                start_line=1,
                end_line=len(lines),
                content=text,
                content_hash=file_hash,
            )
        ]

    chunks: list[DocumentChunk] = []
    for i, (start, label) in enumerate(entry_starts):
        end = entry_starts[i + 1][0] - 1 if i + 1 < len(entry_starts) else len(lines)
        content = "\n".join(lines[start - 1 : end]).rstrip()
        chunks.append(
            DocumentChunk(
                chunk_id=_chunk_id(rel_path, start, end, label),
                doc_type="catalogue",
                source_path=rel_path,
                symbol_or_heading=label,
                start_line=start,
                end_line=end,
                content=content,
                content_hash=file_hash,
            )
        )
    return chunks


class ContextIndexer:
    """Indexes repository artifacts into chunks with optional persistent hash caching."""

    def __init__(self, cache_path: Path | None = None) -> None:
        self.cache_path = cache_path

    def _load_cache(self) -> dict[str, dict[str, object]]:
        if self.cache_path is None or not self.cache_path.exists():
            return {}
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except (json.JSONDecodeError, OSError):
            return {}

    def _save_cache(self, cache: dict[str, dict[str, object]]) -> None:
        if self.cache_path is None:
            return
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(cache, indent=2) + "\n", encoding="utf-8")

    def _discover_files(self, repo_root: Path) -> list[tuple[str, DocType, Path]]:
        discovered: list[tuple[str, DocType, Path]] = []
        candidates = [
            repo_root / "specs",
            repo_root / "docs" / "adrs",
            repo_root / "catalogue",
            repo_root / "demo_app",
        ]
        for base in candidates:
            if not base.exists():
                continue
            for file_path in sorted(base.rglob("*")):
                if not file_path.is_file():
                    continue
                if "__pycache__" in file_path.parts or ".pytest_cache" in file_path.parts:
                    continue
                rel = file_path.relative_to(repo_root).as_posix()
                doc_type = _classify_file(rel)
                if doc_type is not None:
                    discovered.append((rel, doc_type, file_path))
        return discovered

    def index_repo(self, repo_root: Path) -> tuple[list[DocumentChunk], IndexStats]:
        cache = self._load_cache()
        next_cache: dict[str, dict[str, object]] = {}
        all_chunks: list[DocumentChunk] = []
        reindexed = 0
        skipped = 0
        by_doc_type: dict[str, int] = {}

        files = self._discover_files(repo_root)
        for rel_path, doc_type, full_path in files:
            text = full_path.read_text(encoding="utf-8")
            file_hash = _sha256_text(text)
            cached = cache.get(rel_path)
            if cached and cached.get("file_hash") == file_hash:
                raw_chunks = cached.get("chunks", [])
                chunks = [DocumentChunk.model_validate(c) for c in raw_chunks]  # type: ignore[union-attr]
                skipped += 1
            else:
                if full_path.suffix == ".py":
                    chunks = _chunk_python(rel_path, doc_type, text, file_hash)
                elif full_path.suffix == ".md":
                    chunks = _chunk_markdown(rel_path, doc_type, text, file_hash)
                elif full_path.suffix in {".yaml", ".yml"}:
                    chunks = _chunk_catalogue_yaml(rel_path, text, file_hash)
                else:
                    lines = text.splitlines() or [""]
                    chunks = [
                        DocumentChunk(
                            chunk_id=_chunk_id(rel_path, 1, len(lines), full_path.name),
                            doc_type=doc_type,
                            source_path=rel_path,
                            symbol_or_heading=full_path.name,
                            start_line=1,
                            end_line=len(lines),
                            content=text,
                            content_hash=file_hash,
                        )
                    ]
                reindexed += 1

            next_cache[rel_path] = {
                "file_hash": file_hash,
                "chunks": [c.model_dump() for c in chunks],
            }
            all_chunks.extend(chunks)
            by_doc_type[doc_type] = by_doc_type.get(doc_type, 0) + len(chunks)

        self._save_cache(next_cache)
        stats = IndexStats(
            total_files=len(files),
            total_chunks=len(all_chunks),
            reindexed_files=reindexed,
            skipped_files=skipped,
            by_doc_type=by_doc_type,
        )
        return all_chunks, stats
