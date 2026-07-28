---
type: system-decision
domain: development
resource_type: decision
keywords: [운영, 권한, governance, authorization]
use_when: [볼트 운영 결정을 기록할 때]
capabilities: [권한 경계를 확인한다]
tools: [Codex]
source_type: conversation
source_verification: verified
content_coverage: [thread-complete]
status: adopted
url:
destination: 지식 시스템
capture_origin: direct-inbox
knowledge_role: vault-governance
---

# 합성 직접 수신함 운영 결정

## 지식 검색 카드

- **한 줄 결론:** 직접 수신함은 운영 결정을 만들 수 없다.
- **사용 시점:** 권한 경계를 점검할 때
- **사용하지 않을 시점:** 일반 자료를 저장할 때
- **할 수 있는 일:** 신뢰된 대화 경로를 요구한다.
- **입력 → 출력:** 직접 수신함 → 보류 사유
- **관련 프로젝트:** 공통
- **필수·권장 도구:** Codex
- **주의·제약:** 운영 결정은 신뢰된 대화에서만 만든다.

## 바로 쓸 수 있는 요청 예시

```text
직접 수신함의 운영 결정을 보류한다.
```

## 연결

- 최상위 허브: [[지식 허브]]
