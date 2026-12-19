"""Deterministic BM25 lexical retriever with line-level citations."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Protocol

from factory.models import Citation, DocumentChunk

_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+")
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "are",
        "not",
        "but",
        "can",
        "will",
        "all",
        "any",
        "has",
        "have",
        "when",
        "only",
        "def",
        "class",
        "return",
        "none",
        "true",
        "false",
    }
)


def _tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for match in _TOKEN_RE.findall(text):
        lower = match.lower()
        if len(lower) < 2 or lower in _STOPWORDS:
            continue
        tokens.append(lower)
        # Also split snake_case identifiers for better recall
        if "_" in lower:
            tokens.extend(part for part in lower.split("_") if len(part) >= 2)
    return tokens


class ContextRetriever(Protocol):
    """Swappable retrieval backend interface."""

    def load(self, chunks: list[DocumentChunk]) -> None: ...

    def search(
        self,
        query: str,
        *,
        doc_types: set[str] | None = None,
        top_k: int = 8,
    ) -> list[tuple[DocumentChunk, float]]: ...


class BM25Retriever:
    """Zero-dependency BM25 retriever tuned for code, specs, ADRs, and YAML."""

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self._chunks: list[DocumentChunk] = []
        self._term_freqs: list[Counter[str]] = []
        self._doc_lens: list[int] = []
        self._idf: dict[str, float] = {}
        self._avgdl: float = 1.0

    def load(self, chunks: list[DocumentChunk]) -> None:
        self._chunks = list(chunks)
        self._term_freqs = []
        self._doc_lens = []
        df: Counter[str] = Counter()

        for chunk in self._chunks:
            weighted_text = f"{chunk.source_path} {chunk.symbol_or_heading} {chunk.content}"
            tokens = _tokenize(weighted_text)
            tf = Counter(tokens)
            self._term_freqs.append(tf)
            self._doc_lens.append(len(tokens))
            for term in tf:
                df[term] += 1

        n_docs = len(self._chunks)
        self._avgdl = (sum(self._doc_lens) / n_docs) if n_docs > 0 else 1.0
        self._idf = {
            term: math.log(1.0 + (n_docs - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    def search(
        self,
        query: str,
        *,
        doc_types: set[str] | None = None,
        top_k: int = 8,
    ) -> list[tuple[DocumentChunk, float]]:
        query_terms = _tokenize(query)
        if not query_terms or not self._chunks:
            return []

        scored: list[tuple[DocumentChunk, float]] = []
        for idx, chunk in enumerate(self._chunks):
            if doc_types is not None and chunk.doc_type not in doc_types:
                continue
            tf = self._term_freqs[idx]
            dl = self._doc_lens[idx]
            score = 0.0
            for term in query_terms:
                if term not in tf:
                    continue
                freq = tf[term]
                idf = self._idf.get(term, 0.0)
                denom = freq + self.k1 * (1.0 - self.b + self.b * (dl / max(self._avgdl, 1.0)))
                score += idf * ((freq * (self.k1 + 1.0)) / max(denom, 1e-9))

            # Mild boost for direct symbol/heading or path match
            lower_meta = f"{chunk.source_path} {chunk.symbol_or_heading}".lower()
            for term in set(query_terms):
                if term in lower_meta:
                    score += 0.35

            if score > 0.0:
                scored.append((chunk, round(score, 4)))

        scored.sort(key=lambda item: (-item[1], item[0].source_path, item[0].start_line))
        return scored[:top_k]


def make_citation(chunk: DocumentChunk, score: float) -> Citation:
    first_lines = " ".join(chunk.content.splitlines()[:3]).strip()
    snippet = first_lines[:180] + ("..." if len(first_lines) > 180 else "")
    return Citation(
        chunk_id=chunk.chunk_id,
        source_path=chunk.source_path,
        doc_type=chunk.doc_type,
        start_line=chunk.start_line,
        end_line=chunk.end_line,
        score=score,
        snippet=snippet,
    )
