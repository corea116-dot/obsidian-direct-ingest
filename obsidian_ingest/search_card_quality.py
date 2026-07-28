from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Final

QUALITY_CONTRACT_CODE: Final = "insufficient-source-for-quality-contract"
QUALITY_CONTRACT_MESSAGE: Final = (
    "핵심 검색 카드 항목에는 확인된 근거를 바탕으로 한 구체적인 값이 필요합니다."
)
CORE_LABELS: Final = frozenset(
    {"한줄결론", "사용시점", "할수있는일", "입력→출력", "주의·제약"}
)
EVIDENCE_FREE_VALUES: Final = frozenset(
    {
        "해당 없음",
        "미확인",
        "없음",
        "알 수 없음",
        "n/a",
        "na",
        "tbd",
        "todo",
        "unknown",
        "not applicable",
    }
)
EVIDENCE_FREE_PATTERN: Final = re.compile(
    r"(근거|정보|내용)\s*(이\s*)?없|확인\s*(불가|되지\s*않)|"
    r"제공되지\s*않|찾을\s*수\s*없|insufficient evidence|not provided|no information",
    re.IGNORECASE,
)
TEMPLATE_PATTERN: Final = re.compile(
    r"\{\{|\}\}|\[여기에|작성\s*(하세요|필요)|입력\s*(하세요|필요)|<placeholder>",
    re.IGNORECASE,
)


def core_search_card_issues(
    values: Mapping[str, str],
) -> tuple[tuple[str, str], ...]:
    core_values = (values.get(label, "").strip() for label in CORE_LABELS)
    if any(
        not value
        or value.casefold() in EVIDENCE_FREE_VALUES
        or TEMPLATE_PATTERN.search(value) is not None
        or EVIDENCE_FREE_PATTERN.search(value) is not None
        for value in core_values
    ):
        return ((QUALITY_CONTRACT_CODE, QUALITY_CONTRACT_MESSAGE),)
    return ()
