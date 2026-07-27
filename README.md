# Obsidian Direct Ingest

Codex가 Obsidian 볼트에서 필요한 지식을 제한적으로 검색하고, 검증된 형식으로 저장하며, `수신함/직접 추가/`의 Markdown 원문을 자동 분류하도록 돕는 로컬 도구입니다.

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

스타터 볼트의 `지식 허브.md`, `지식 시스템/AI의 지식 검색 및 활용 규칙.md`, `지식 시스템/자료 등록 절차.md`에는 다음 공개 운영 원칙이 포함됩니다.

- 사용자가 Obsidian 활용을 명시한 요청에서만 개인 지식 검색을 시작합니다.
- 저장 요청은 `new-save`, `synthesis-eligible`, `defer`로 나눕니다.
- 제한형 라우팅은 후보 10개, 카드 3개·2,000자까지만 사용합니다.
- 합성 후보일 때만 본문 최대 3개를 읽고, 카드 포함 총 15,000자로 제한합니다.
- 직접 수신함과 watcher는 create-or-hold만 수행하며 기존 노트를 수정하지 않습니다.

설치 후 Codex를 다시 시작하고 다음처럼 요청합니다.

```text
$obsidian-knowledge 내 볼트에서 배포 전 검증 절차를 찾아 이번 프로젝트에 적용해줘.
```

```text
$obsidian-knowledge 이 대화에서 반복 사용할 결정과 제약만 옵시디언에 저장해줘.
```

## 직접 수집

분류할 Markdown 파일의 복사본을 볼트의 `수신함/직접 추가/`에 넣습니다. 파일 수정이 60초 이상 멈춘 뒤 실행합니다.

```bash
uv run --script ingest.py scan --vault "/absolute/path/to/your/ObsidianVault"
```

스캐너는 Codex가 사용할 수 없거나 결과 신뢰도가 낮으면 원문을 그대로 보류합니다. 성공한 원문은 볼트의 `.obsidian-ingest/archive/`에 보관합니다.

오래된 아카이브는 기본 실행에서 삭제하거나 이동하지 않습니다. 30일이 지난 원문을 macOS 휴지통으로 옮기려면 사용자가 명시적으로 실행해야 합니다.

```bash
uv run --script ingest.py cleanup --vault "/absolute/path/to/your/ObsidianVault"
```

또는 `scan`과 `daily`에 `--cleanup-expired`를 직접 지정할 수 있습니다.

## 검색과 검증

```bash
uv run --script ingest.py sync-index --vault "/absolute/path/to/your/ObsidianVault"
uv run --script ingest.py search --vault "/absolute/path/to/your/ObsidianVault" "배포 검증"
uv run --script scripts/validate_knowledge_note.py "/absolute/path/to/note.md"
```

색인은 `.obsidian-ingest/state.sqlite3`에 생성되는 로컬 파생 데이터입니다. Git에 올리지 마세요.

## 지식 건강 점검

다음 명령은 기존 SQLite 색인만 읽어 끊어진 내부 링크, 메타데이터 누락, 중복·고아·노후 검토 후보를 최대 10개 JSON으로 반환합니다.

```bash
uv run --script ingest.py knowledge-check --vault "/absolute/path/to/your/ObsidianVault"
```

점검은 LLM을 호출하지 않고, Markdown 파일을 다시 읽거나 색인을 동기화·재구축하지 않으며, 볼트 노트를 수정하지 않습니다. 색인이 stale 또는 unavailable이면 해당 상태만 반환하므로 먼저 수동으로 원인을 확인하세요. 활성 노트는 `last_reviewed`가 실행일 기준 120일 이상 지났을 때만 노후 후보가 되며, `archived`, `rejected`, `discarded`는 제외합니다.

## 자동 실행

LaunchAgent plist를 출력할 수 있습니다.

```bash
uv run --script ingest.py render-plist --vault "/absolute/path/to/your/ObsidianVault" > local.obsidian-direct-ingest.plist
```

출력 파일에는 사용자의 절대 경로가 들어가므로 저장소에 커밋하지 마세요. LaunchAgent 등록은 사용자의 macOS 환경을 바꾸는 작업이므로 자동 설치하지 않습니다.

매월 1일 21:15에 같은 읽기 전용 건강 점검만 실행하는 별도 plist는 다음처럼 출력합니다. 기존 일일 21:00 `daily` 작업의 라벨·명령·로그는 변경하지 않습니다.
이 명령은 새 볼트에서도 LaunchAgent 로그가 열리도록 `.obsidian-ingest/logs/` 디렉터리만 준비하며, Markdown이나 SQLite 색인은 만들거나 수정하지 않습니다.

```bash
uv run --script ingest.py render-health-plist --vault "/absolute/path/to/your/ObsidianVault" > local.obsidian-direct-ingest.health.plist
```

## 개발 검증

```bash
uv run --with pytest pytest
uv run --with ruff ruff check .
uv run --with basedpyright basedpyright
```

개인정보와 로컬 데이터 처리 범위는 [PRIVACY.md](PRIVACY.md), 보안 제보 방법은 [SECURITY.md](SECURITY.md)를 확인하세요.
