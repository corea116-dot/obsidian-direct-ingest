---
type: system-decision
domain: development
resource_type: decision
keywords: [운영, 결정, governance, capture]
use_when: [볼트 운영 결정을 기록할 때]
capabilities: [경로별 권한을 분리한다]
tools: [Codex]
source_type: conversation
source_verification: verified
content_coverage: [thread-complete]
status: adopted
url:
destination: 지식 시스템
capture_origin: trusted-conversation
knowledge_role: vault-governance
---

# 합성 볼트 운영 결정

## 지식 검색 카드

- **한 줄 결론:** 신뢰된 대화만 운영 결정을 기록할 수 있다.
- **사용 시점:** 볼트 정책을 변경할 때
- **사용하지 않을 시점:** 일반 자료를 수집할 때
- **할 수 있는 일:** 운영 결정의 권한을 제한한다.
- **입력 → 출력:** 대화 결정 → 시스템 정책
- **관련 프로젝트:** 공통
- **필수·권장 도구:** Codex
- **주의·제약:** 직접 수신함은 운영 결정을 만들 수 없다.

## 바로 쓸 수 있는 요청 예시

```text
신뢰된 대화의 운영 결정을 시스템 정책 노트에 기록한다.
```

## 연결

- 최상위 허브: [[지식 허브]]
