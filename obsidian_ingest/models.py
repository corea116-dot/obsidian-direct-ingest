from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from .routing import RoutingContext


class Confidence(StrEnum):
    """Classification confidence levels returned by the model adapter."""

    HIGH = "high"
    LOW = "low"


class KnowledgeRole(StrEnum):
    """Purpose of a note, independent from its storage destination."""

    VAULT_GOVERNANCE = "vault-governance"
    PROJECT_DECISION = "project-decision"
    REUSABLE_KNOW_HOW = "reusable-know-how"
    REFERENCE = "reference"


class CaptureOrigin(StrEnum):
    """Trusted entry point that authorized the capture action."""

    DIRECT_INBOX = "direct-inbox"
    TRUSTED_CONVERSATION = "trusted-conversation"


class OutcomeStatus(StrEnum):
    """Terminal state for one source file during a scanner run."""

    PROMOTED = "promoted"
    DUPLICATE = "duplicate"
    HELD = "held"


@dataclass(frozen=True, slots=True)
class Classification:
    """Validated model response before a note reaches staging."""

    destination: str
    markdown: str
    confidence: Confidence
    reason: str
    role: KnowledgeRole = KnowledgeRole.REFERENCE


class Classifier(Protocol):
    """Fresh-context classifier contract used by the local pipeline."""

    def classify(
        self, source: Path, reasoning_effort: str, context: RoutingContext
    ) -> Classification:
        """Return a classification without changing the vault."""
        ...


@dataclass(frozen=True, slots=True)
class IngestConfig:
    """Filesystem and policy settings for one vault."""

    vault: Path
    validator: Path
    stability_seconds: int
    archive_days: int

    @property
    def inbox(self) -> Path:
        """Return the one directory eligible for automatic processing."""
        return self.vault / "수신함" / "직접 추가"

    @property
    def state_dir(self) -> Path:
        """Return hidden automation state excluded from ordinary vault search."""
        return self.vault / ".obsidian-ingest"

    @property
    def archive_dir(self) -> Path:
        """Return the recoverable 30-day source archive."""
        return self.state_dir / "archive"

    @property
    def staging_dir(self) -> Path:
        """Return transient candidate-note storage."""
        return self.state_dir / "staging"

    @property
    def database(self) -> Path:
        """Return the SQLite idempotency and URL index path."""
        return self.state_dir / "state.sqlite3"


@dataclass(frozen=True, slots=True)
class ProcessOutcome:
    """Observable result returned for each stable source file."""

    source: Path
    status: OutcomeStatus
    reason: str
    published: Path | None
