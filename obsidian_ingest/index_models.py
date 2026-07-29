from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, TypedDict


@dataclass(frozen=True, slots=True)
class IndexedNote:
    note_path: str
    mtime_ns: int
    size_bytes: int
    content_hash: str
    title: str
    domain: str
    category: str
    resource_type: str
    project_id: str
    related_projects: str
    source_repository: str
    ownership: str
    keywords: str
    use_when: str
    status: str
    source_verification: str
    aliases: str
    summary: str
    search_card: str
    headings: str
    body: str
    urls: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class IndexSyncResult:
    scanned_count: int
    read_count: int
    indexed_count: int
    removed_count: int
    error_count: int
    last_synced_at: str


@dataclass(frozen=True, slots=True)
class IndexState:
    last_successful_sync_at: str | None
    last_error: str | None


@dataclass(frozen=True, slots=True)
class SearchCard:
    note_id: int
    title: str
    note_path: str
    domain: str
    status: str
    source_verification: str
    summary: str
    search_card: str
    score: float
    chars_used: int


@dataclass(frozen=True, slots=True)
class SearchResult:
    cards: tuple[SearchCard, ...]
    candidate_count: int
    chars_used: int
    max_chars: int
    index_last_synced_at: str | None
    index_stale: bool
    fallback_used: bool
    fallback_reason: str | None


@dataclass(frozen=True, slots=True)
class SearchExcerpt:
    note_id: int
    title: str
    note_path: str
    heading: str
    text: str
    chars_used: int


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    excerpts: tuple[SearchExcerpt, ...]
    excerpt_chars: int
    total_chars: int
    max_chars: int
    insufficient_context: bool


@dataclass(frozen=True, slots=True)
class IndexCheckResult:
    note_count: int
    fts_count: int
    url_count: int
    missing_path_count: int
    quick_check: str


type KnowledgeHealthStatus = Literal["ok", "index-stale", "index-unavailable"]


@dataclass(frozen=True, slots=True)
class KnowledgeCandidate:
    severity: int
    kind: str
    path: str
    related_paths: tuple[str, ...]
    detail: str


@dataclass(frozen=True, slots=True)
class KnowledgeHealthResult:
    status: KnowledgeHealthStatus
    model_calls: Literal[0]
    filesystem_reads: Literal[0]
    candidate_count: int
    returned_count: int
    truncated: bool
    candidates: tuple[KnowledgeCandidate, ...]


class KnowledgeCandidatePayload(TypedDict):
    severity: int
    kind: str
    path: str
    related_paths: list[str]
    detail: str


class KnowledgeHealthPayload(TypedDict):
    status: KnowledgeHealthStatus
    model_calls: Literal[0]
    filesystem_reads: Literal[0]
    candidate_count: int
    returned_count: int
    truncated: bool
    candidates: list[KnowledgeCandidatePayload]
