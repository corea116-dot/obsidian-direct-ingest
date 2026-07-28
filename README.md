# Obsidian Direct Ingest

Codex가 Obsidian 볼트에서 필요한 지식을 제한적으로 검색하고, 검증된 형식으로 저장하며, `수신함/직접 추가/`의 원본 파일을 Markdown으로 변환·분류하도록 돕는 로컬 도구입니다.

공개판에는 다음 항목이 포함됩니다.

- 설치 가능한 `$obsidian-knowledge` Codex 스킬
- 같은 폴더·허브·템플릿 구조를 만드는 스타터 볼트
- 명시적 검색 발동과 제한형 지식 합성을 설명하는 운영 가이드
- 검색 카드 기반 SQLite FTS 색인
- Markdown 품질 검증기
- 원문 안정성 확인, 중복 URL 차단, 보존형 아카이브를 갖춘 직접 수집 파이프라인

## 지원 범위

현재 공개판은 macOS, Python 3.13 이상, [uv](https://docs.astral.sh/uv/), Codex CLI, Obsidian을 기준으로 합니다. `fcntl`, LaunchAgent, macOS 휴지통을 사용하므로 Windows와 Linux는 아직 공식 지원하지 않습니다.

## 설치

저장소를 내려받은 뒤 프로젝트 폴더에서 실행합니다.

```bash
uv run --script scripts/bootstrap.py --vault "/absolute/path/to/your/ObsidianVault"
```

설치기는 다음 작업만 수행합니다.

1. 비어 있는 스타터 볼트 파일을 추가합니다.
2. `$CODEX_HOME/skills/obsidian-knowledge`가 없을 때만 공개 스킬을 복사합니다.
3. 개인 경로가 담긴 로컬 설정을 `~/.config/obsidian-direct-ingest/config.toml`에 새로 만듭니다.

기존 볼트 파일, 기존 스킬, 기존 설정은 덮어쓰거나 삭제하지 않습니다. 다른 위치를 쓰려면 `--codex-home`과 `--config`를 지정할 수 있습니다.

새 스킬 설치에는 관리 파일별 SHA-256 manifest가 함께 생성됩니다. 기본 재실행은 소스 변경과 사용자 변경을 JSON의 `source_drift`, `user_modified`, `legacy_skill`로 보고할 뿐 기존 스킬을 덮어쓰지 않습니다. 관리 설치 당시 해시와 현재 파일이 같은 항목만 명시적으로 갱신하려면 `--update-skill`을 사용합니다. 사용자가 바꾼 파일과 신뢰할 manifest가 없는 기존 설치는 그대로 보존됩니다.

스타터 볼트의 `지식 허브.md`, `지식 시스템/AI의 지식 검색 및 활용 규칙.md`, `지식 시스템/자료 등록 절차.md`에는 다음 공개 운영 원칙이 포함됩니다.

- 사용자가 Obsidian 활용을 명시한 요청에서만 개인 지식 검색을 시작합니다.
- 저장 요청은 `new-save`, `synthesis-eligible`, `defer`로 나눕니다.
- 제한형 라우팅은 후보 10개, 카드 3개·2,000자까지만 사용합니다.
- 합성 후보일 때만 본문 최대 3개를 읽고, 카드 포함 총 15,000자로 제한합니다.
- 직접 수신함과 watcher는 create-or-hold만 수행하며 기존 노트를 수정하지 않습니다.
- 직접 저장은 `source_type`과 독립적인 `trusted-conversation`, Raw는 `direct-inbox` origin을 사용합니다.
- 두 경로는 같은 `verify-capture` 품질 계약과 `searchable|saved-index-pending|held` 상태를 사용하지만 수정 권한은 공유하지 않습니다.

설치 후 Codex를 다시 시작하고 다음처럼 요청합니다.

```text
$obsidian-knowledge 내 볼트에서 배포 전 검증 절차를 찾아 이번 프로젝트에 적용해줘.
```

```text
$obsidian-knowledge 이 대화에서 반복 사용할 결정과 제약만 옵시디언에 저장해줘.
```

## 직접 수집

분류할 파일의 복사본을 볼트의 `수신함/직접 추가/`에 넣습니다. 지원 형식은 Markdown·텍스트·JSON·CSV, HTML·RTF·DOC·DOCX·ODT, 텍스트 PDF와 PNG·JPG·HEIC·TIFF 이미지입니다. PDF와 이미지는 macOS PDFKit/Vision으로 로컬 텍스트 추출 또는 OCR을 합니다.

지원하지 않는 형식, 암호화·손상 파일, 텍스트를 추출하지 못한 이미지는 모델에 보내지 않고 `보류`로 남습니다. 자동 처리는 기존 노트를 수정하거나 병합하지 않습니다.

Raw 경로는 `capture_origin: direct-inbox`의 create-or-hold 전용이며 기존 노트 병합·업데이트와 vault-governance 생성을 할 수 없습니다. 직접 대화 저장은 `source_type`과 독립적으로 `capture_origin: trusted-conversation`을 사용하고, 제한형 `new-save|synthesis-eligible|defer` 및 최대 한 개 `update-one` 권한을 유지합니다.

```bash
uv run --script ingest.py scan --vault "/absolute/path/to/your/ObsidianVault"
```

스캐너는 원본 SHA-256으로 중복을 먼저 차단하고, 로컬 변환 Markdown만 Codex에 전달합니다. 성공한 최종 노트에는 `원본 추출 내용`과 파일명·형식·해시·OCR 여부를 남기고, 원본은 확장자를 유지해 `.obsidian-ingest/archive/`에 보관합니다. Codex가 사용할 수 없거나 결과 신뢰도가 낮으면 원문을 그대로 보류합니다.

오래된 아카이브는 기본 실행에서 삭제하거나 이동하지 않습니다. 30일이 지난 원문을 macOS 휴지통으로 옮기려면 사용자가 명시적으로 실행해야 합니다.

```bash
uv run --script ingest.py cleanup --vault "/absolute/path/to/your/ObsidianVault"
```

또는 `scan`과 `daily`에 `--cleanup-expired`를 직접 지정할 수 있습니다.

## 검색과 검증

```bash
uv run --script ingest.py search --vault "/absolute/path/to/your/ObsidianVault" "배포 검증"
uv run --script ingest.py verify-capture --vault "/absolute/path/to/your/ObsidianVault" --path "/absolute/path/to/note.md" --capture-origin trusted-conversation --action create
```

색인은 `.obsidian-ingest/state.sqlite3`에 생성되는 로컬 파생 데이터입니다. Git에 올리지 마세요.

직접 저장 완료에는 마지막 `verify-capture`를 사용하고 기존 노트의 `update-one`이면 `--action update`를 지정합니다. `searchable`은 품질·단일 경로 색인·미래 검색어 top 3 재발견 성공, `saved-index-pending`은 노트 저장 후 색인 복구 필요, `held`는 품질 또는 권한 실패를 뜻합니다. Raw `direct-inbox`도 같은 상태를 반환하지만 create-or-hold 권한만 가집니다. 각 capture 작업은 본문 없는 감사 이벤트를 최대 하나 기록하며, 감사 기록 실패는 노트나 원본 아카이브를 되돌리지 않고 상태와 별도의 `audit_pending`으로 보고합니다.

## 지식 건강 점검

다음 명령은 기존 SQLite 색인만 읽어 끊어진 내부 링크, 메타데이터 누락, 중복·고아·노후 검토 후보를 최대 10개 JSON으로 반환합니다.

```bash
uv run --script ingest.py knowledge-check --vault "/absolute/path/to/your/ObsidianVault"
```

점검은 LLM을 호출하지 않고, Markdown 파일을 다시 읽거나 색인을 동기화·재구축하지 않으며, 볼트 노트를 수정하지 않습니다. 색인이 stale 또는 unavailable이면 해당 상태만 반환하므로 먼저 수동으로 원인을 확인하세요. 활성 노트는 `last_reviewed`가 실행일 기준 120일 이상 지났을 때만 노후 후보가 되며, `archived`, `rejected`, `discarded`는 제외합니다.

## 자동 실행

안전 점검용 LaunchAgent plist를 출력할 수 있습니다. 일일 작업은 매일 오전 3시에 실행되어 수신함을 다시 확인하고, 만료된 보관 원본과 주간 SQLite quick-check도 처리합니다.

```bash
uv run --script ingest.py render-plist --vault "/absolute/path/to/your/ObsidianVault" > local.obsidian-direct-ingest.plist
```

출력 파일에는 사용자의 절대 경로가 들어가므로 저장소에 커밋하지 마세요. LaunchAgent 등록은 사용자의 macOS 환경을 바꾸는 작업이므로 자동 설치하지 않습니다.

이벤트 기반 처리용 plist도 별도로 출력할 수 있습니다. `수신함/직접 추가/`가 바뀌면 실행하되, 마지막 파일 변경 뒤 90초 동안 조용할 때만 처리합니다. 수신함에 새 파일이 없으면 SQLite 색인 동기화와 Codex 호출을 모두 건너뜁니다.

```bash
uv run --script ingest.py render-watch-plist --vault "/absolute/path/to/your/ObsidianVault" > local.obsidian-direct-ingest.watch.plist
```

PDF·이미지 OCR을 처음 쓸 때는 macOS의 `swiftc`로 작은 로컬 도우미를 한 번 빌드합니다. 따라서 Xcode 또는 Command Line Tools가 필요합니다. 이후에는 빌드된 도우미를 재사용합니다.

매월 1일 21:15에 같은 읽기 전용 건강 점검만 실행하는 별도 plist는 다음처럼 출력합니다.
이 명령은 새 볼트에서도 LaunchAgent 로그가 열리도록 `.obsidian-ingest/logs/` 디렉터리만 준비하며, Markdown이나 SQLite 색인은 만들거나 수정하지 않습니다.

```bash
uv run --script ingest.py render-health-plist --vault "/absolute/path/to/your/ObsidianVault" > local.obsidian-direct-ingest.health.plist
```

운영 로그와 비공개 상태 파일의 권한을 보정하고, 5MB를 넘은 LaunchAgent 로그를 최대 3개까지 순환하려면 다음 명령을 사용합니다. 일일 작업도 같은 유지보수를 자동 실행하며 LLM이나 Markdown 전체 스캔을 사용하지 않습니다.

```bash
uv run --script ingest.py maintain-logs --vault "/absolute/path/to/your/ObsidianVault"
```

## 개발 검증

```bash
uv run --with pytest pytest
uv run --with ruff ruff check .
uv run --with basedpyright basedpyright
```

개인정보와 로컬 데이터 처리 범위는 [PRIVACY.md](PRIVACY.md), 보안 제보 방법은 [SECURITY.md](SECURITY.md)를 확인하세요.
