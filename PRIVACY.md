# 개인정보 및 로컬 데이터

## 저장소에 포함하지 않는 항목

- 개인 Obsidian 노트와 볼트 전체
- 이름, 이메일, 계정명, 개인 절대 경로가 들어간 설정
- `.obsidian-ingest/`, SQLite 데이터베이스, 로그, 캐시
- `.env`, API 키, 토큰, 인증 파일
- 사용자가 생성한 LaunchAgent plist

`.gitignore`는 위 항목의 일반적인 파일명을 차단하지만, 공개 전에는 반드시 커밋 대상 파일을 직접 검토해야 합니다.

## 로컬 처리

검색 색인은 볼트 안의 `.obsidian-ingest/state.sqlite3`에 노트 경로, 검색 메타데이터, 본문을 저장합니다. 이 파일은 로컬 파생 데이터이며 공개 저장소에 포함하면 안 됩니다.

직접 수집 분류를 실행하면 Codex 하위 프로세스에 다음 정보가 전달됩니다.

- 사용자가 `수신함/직접 추가/`에 넣은 원문
- 두 개의 공개 노트 템플릿
- 로컬 색인에서 선택된 제한된 관련 검색 카드

기본 분류는 읽기 전용 샌드박스와 웹 검색 비활성 상태로 실행됩니다. 원문의 최상위 frontmatter에 정확히 `research: true`가 있을 때만 웹 검색 옵션을 추가합니다.

## 삭제와 보존

설치기는 기존 파일을 덮어쓰거나 삭제하지 않습니다. 분류에 성공한 원문은 즉시 삭제하지 않고 `.obsidian-ingest/archive/`로 이동합니다. 오래된 아카이브 정리는 명시적인 `cleanup` 또는 `--cleanup-expired` 실행에서만 macOS 휴지통으로 이동합니다.

## 공개 전 점검

```bash
git status --short
git diff --cached --name-only
git grep -nE '(/Users/|BEGIN (RSA|OPENSSH|EC) PRIVATE KEY|api[_-]?key|token|secret)'
```

개인 설정과 실제 볼트가 아닌 새 복제본에서 설치와 테스트를 다시 실행하는 것을 권장합니다.
