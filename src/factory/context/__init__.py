"""Context layer: indexing, BM25 retrieval with citations, and role-scoped bundles."""

from factory.context.indexer import ContextIndexer
from factory.context.retriever import BM25Retriever, ContextRetriever
from factory.context.service import ROLE_DOC_TYPES, ContextService

__all__ = [
    "BM25Retriever",
    "ContextIndexer",
    "ContextRetriever",
    "ContextService",
    "ROLE_DOC_TYPES",
]
