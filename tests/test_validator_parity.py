from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).parents[1]
FIXTURE_DIRECTORY = REPOSITORY_ROOT / "tests" / "fixtures" / "capture_quality"
PROJECT_VALIDATOR = REPOSITORY_ROOT / "scripts" / "validate_knowledge_note.py"
INSTALLED_VALIDATOR = (
    Path.home() / ".codex/skills/obsidian-knowledge/scripts/validate_knowledge_note.py"
)
ISSUE_CODE_PATTERN = re.compile(r"^-\s+([a-z0-9_.-]+):", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class ValidatorOutcome:
    returncode: int
    issue_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class FixtureExpectation:
    scenario: str
    baseline_exit_code: int
    baseline_issue_codes: tuple[str, ...]
    quality_contract_code: str | None


def _fixture_pairs() -> tuple[tuple[Path, Path], ...]:
    notes = tuple(sorted(FIXTURE_DIRECTORY.glob("*.md")))
    expectation_paths = tuple(note.with_suffix(".expect.json") for note in notes)
    assert len(notes) >= 12
    assert all(path.is_file() for path in expectation_paths)
    return tuple(zip(notes, expectation_paths, strict=True))


def _read_expectation(path: Path) -> FixtureExpectation:
    payload = json.loads(path.read_text(encoding="utf-8"))
    baseline = payload["baseline"]
    quality_contract_code = payload.get("quality_contract_code")
    return FixtureExpectation(
        scenario=payload["scenario"],
        baseline_exit_code=baseline["exit_code"],
        baseline_issue_codes=tuple(sorted(baseline["issue_codes"])),
        quality_contract_code=quality_contract_code,
    )


def _run_validator(validator: Path, note: Path) -> ValidatorOutcome:
    completed = subprocess.run(
        [sys.executable, str(validator), str(note)],
        check=False,
        capture_output=True,
        cwd=REPOSITORY_ROOT,
        text=True,
    )
    output = f"{completed.stdout}\n{completed.stderr}"
    return ValidatorOutcome(
        returncode=completed.returncode,
        issue_codes=tuple(sorted(set(ISSUE_CODE_PATTERN.findall(output)))),
    )


def _outcomes(note: Path) -> tuple[ValidatorOutcome, ValidatorOutcome]:
    return _run_validator(PROJECT_VALIDATOR, note), _run_validator(INSTALLED_VALIDATOR, note)


FIXTURE_PAIRS = _fixture_pairs()


@pytest.mark.parametrize(
    ("note", "expectation_path"),
    FIXTURE_PAIRS,
    ids=[note.stem for note, _ in FIXTURE_PAIRS],
)
def test_validator_entrypoints_match_paired_fixture_contract(
    note: Path, expectation_path: Path
) -> None:
    # Given: a wholly synthetic note and its captured current validator contract.
    expectation = _read_expectation(expectation_path)

    # When: both published validator entrypoints evaluate the same immutable fixture.
    project_outcome, installed_outcome = _outcomes(note)

    # Then: exit status and normalized machine-readable issue codes stay identical and known.
    assert project_outcome.returncode == installed_outcome.returncode, expectation.scenario
    assert project_outcome.issue_codes == installed_outcome.issue_codes, expectation.scenario
    if expectation.quality_contract_code is None:
        assert project_outcome.returncode == expectation.baseline_exit_code, expectation.scenario
        assert project_outcome.issue_codes == expectation.baseline_issue_codes, expectation.scenario
        return
    assert project_outcome.returncode == 1, expectation.scenario
    assert expectation.quality_contract_code in project_outcome.issue_codes


def test_both_validators_hold_evidence_free_core_search_cards_with_a_contract_code() -> None:
    # Given: a paired fixture whose core search-card fields use an evidence-free placeholder.
    note = FIXTURE_DIRECTORY / "11-placeholder-core-search-card.md"
    expectation = _read_expectation(note.with_suffix(".expect.json"))
    assert expectation.quality_contract_code is not None

    # When: both current validator entrypoints evaluate the same quality-boundary fixture.
    project_outcome, installed_outcome = _outcomes(note)

    # Then: both reject it and expose the shared structured hold reason for downstream routing.
    assert project_outcome.returncode == installed_outcome.returncode
    assert project_outcome.issue_codes == installed_outcome.issue_codes
    assert project_outcome.returncode == 1
    assert expectation.quality_contract_code in project_outcome.issue_codes
    assert expectation.quality_contract_code in installed_outcome.issue_codes


def test_installed_validator_fails_clearly_when_canonical_repository_is_invalid(
    tmp_path: Path,
) -> None:
    note = FIXTURE_DIRECTORY / "01-valid-ai-url.md"

    completed = subprocess.run(
        [sys.executable, str(INSTALLED_VALIDATOR), str(note)],
        check=False,
        capture_output=True,
        cwd=REPOSITORY_ROOT,
        env=os.environ
        | {"OBSIDIAN_DIRECT_INGEST_REPOSITORY": str(tmp_path / "missing-repository")},
        text=True,
    )

    assert completed.returncode == 2
    assert "validator.repository" in completed.stderr
