from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path

from obsidian_ingest.models import Classification, IngestConfig
from obsidian_ingest.routing import RoutingContext

VALID_AI_NOTE = """---
type: ai-resource
domain: ai
category: ai-tool
topics: [automation]
work_types: [automation]
related_projects: []
keywords: [자동화, AI, automation, Codex]
use_when: [Markdown 자료를 자동 정리할 때]
avoid_when: [원문이 없는 경우]
capabilities: [자료를 분류한다]
tools: [Codex]
source_type: document
source_verification: partial
content_coverage: [text]
status: inbox
date_added: "2026-07-26"
last_reviewed:
creator: Test
url: https://example.com/ai-tool
aliases: []
tags: [ai]
---

# 테스트 AI 도구 자동 분류

## AI 검색 카드

- **한 줄 결론:** 테스트 자료를 AI 도구로 분류한다.
- **사용 시점:** Markdown을 자동 저장할 때
- **할 수 있는 일:** 템플릿 노트를 생성한다.
- **입력 → 출력:** Markdown → 검색 가능한 노트
- **필수·권장 도구:** Codex
- **주의·제약:** 검증된 범위만 기록한다.

## 바로 적용할 방법

- **사용 상황:** 직접 추가 폴더에 파일을 넣는다.
- **입력값 / 준비물:** Markdown 파일
- **실행 순서:** 파일을 저장하고 자동 처리를 기다린다.
- **기대 결과:** AI 도구 폴더에 노트가 생긴다.

## 재사용 프롬프트 또는 워크플로

```text
자료를 검증한 뒤 적절한 폴더에 저장한다.
```

## 연결

- 최상위 허브: [[지식 허브]]
- 분야 허브: [[AI 지식 허브]]
"""


class StubClassifier:
    def __init__(self, replies: list[Classification]) -> None:
        self._replies = replies
        self.reasoning_efforts: list[str] = []

    def classify(
        self, source: Path, reasoning_effort: str, context: RoutingContext
    ) -> Classification:
        self.reasoning_efforts.append(reasoning_effort)
        return self._replies.pop(0)


def config_for(tmp_path: Path) -> IngestConfig:
    return IngestConfig(
        vault=tmp_path / "vault",
        validator=Path(__file__).parents[1] / "scripts" / "validate_knowledge_note.py",
        stability_seconds=60,
        archive_days=30,
    )


def write_stable_source(config: IngestConfig, name: str, body: str, now: datetime) -> Path:
    source = config.inbox / name
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(body, encoding="utf-8")
    timestamp = (now - timedelta(seconds=301)).timestamp()
    source.chmod(0o600)
    os.utime(source, (timestamp, timestamp))
    return source
