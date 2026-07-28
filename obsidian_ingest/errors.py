from __future__ import annotations

from dataclasses import dataclass
from typing import override


@dataclass(frozen=True, slots=True)
class CodexRunError(Exception):
    """A fixed-model Codex invocation failed and must not trigger any fallback model."""

    reason: str

    @override
    def __str__(self) -> str:
        """Render the safe operator-facing reason."""
        return self.reason


@dataclass(frozen=True, slots=True)
class IndexUnavailableError(Exception):
    reason: str

    @override
    def __str__(self) -> str:
        return self.reason


class FieldIndexError(Exception):
    pass


class SourceChangedError(OSError):
    pass


@dataclass(frozen=True, slots=True)
class ExtractionError(Exception):
    """A local source conversion failed without invoking the model."""

    reason: str

    @override
    def __str__(self) -> str:
        return self.reason
