---
name: obsidian-knowledge
description: Search, retrieve, validate, save, and maintain reusable knowledge in a configured Obsidian vault. Use when the user explicitly asks to use their Obsidian vault, stored notes, knowledge system, or saved know-how. Do not activate for unrelated coding or general questions.
---

# Obsidian Knowledge

Use the configured vault as a bounded knowledge source. Never assume a vault path and never copy a user path into this skill.

## Resolve the workspace

1. Resolve this skill directory from the loaded `SKILL.md`.
2. Run `uv run --script <skill-directory>/scripts/read_config.py`.
3. Parse the JSON response and use only its `vault`, `repository`, `ingest`, and `validator` paths.
4. If configuration is missing, stop and tell the user to run the repository bootstrap command.
5. Read `<vault>/지식 허브.md` before searching or writing.

The default private configuration is `~/.config/obsidian-direct-ingest/config.toml`. The user may override it with `OBSIDIAN_INGEST_CONFIG`.

## Search and apply

1. Build a short query from the user's problem, project, tools, and intended output.
2. Run:

   ```text
   uv run --script <ingest> search --vault <vault> --include-system "<query>"
   ```

3. Use the returned search cards to select at most three notes.
4. Retrieve only the selected note IDs:

   ```text
   uv run --script <ingest> retrieve --vault <vault> --note-id <id> "<query>"
   ```

5. Prefer current user instructions and current project files when they conflict with an older note.
6. State briefly when no relevant stored knowledge exists, then continue with ordinary reasoning or research.

Do not perform an unbounded full-vault scan as a fallback.

## AI access audit

Treat an access as one supported `obsidian-knowledge` session, not every filesystem read. Keep `search` and `retrieve` read-only; after the session finishes, write one compact summary:

```text
uv run --script <ingest> audit-access --vault <vault> --session-id '<task-id>' --query '<short intent>' --candidates <count> --selected '<vault-relative-note-path>' --duration-ms <milliseconds>
```

- Record only the short intent, candidate count, notes actually used, elapsed time, fallback status, and result. Never copy note bodies, full prompts, transcripts, credentials, tokens, or personal identifiers into a log.
- Use one `audit-access` event for a search/retrieve session, not one event per candidate or file read.
- `verify-capture` automatically writes exactly one body-free `audit-change` for `searchable` or `saved-index-pending`, or one `audit-error` for `held`. Do not write a second manual capture event.
- A duplicate or `no-change` result with no note mutation writes no change event. Re-running `verify-capture` is a new operation and may write one new event; one invocation never writes more than one capture event.
- Audit failure is orthogonal to the postflight state: preserve the note and source archive, and report `audit_status: pending` plus `audit_pending: true` without changing `searchable`, `saved-index-pending`, or `held`.
- Audit streams are monthly JSONL files under `.obsidian-ingest/logs/`, outside the FTS index. The daily job removes expired complete-month files: access after 30 days, errors after 90 days, changes after 365 days.
- Keep `.obsidian-ingest/` and its `logs/` directory at `0700`, private state and log files at `0600`, and let the daily job rotate each LaunchAgent operational log above 5 MiB while retaining three archives. `maintain-logs` performs the same deterministic local maintenance on demand without an LLM or a Markdown scan.

## Mandatory knowledge-system change record

Treat a change as a knowledge-system change only when it alters vault-wide structure, policy, or operating rules, including hubs, folders, routing, retrieval, capture, synthesis, quality gates, audit policy, or the way Codex operates this knowledge system. Ordinary resource-note creation, content edits, metadata repair, individual moves, indexing, and postflight results are not knowledge-system changes.

For every supported knowledge-system change performed through this skill:

1. Before editing, read `지식 시스템/Obsidian 지식 시스템 설계 및 운영 결정.md`, `지식 시스템/지식 시스템 변경 기록.md`, and each current policy document affected by the proposed change.
2. In the same task, update the current canonical policy or decision document and append one dated entry to `지식 시스템/지식 시스템 변경 기록.md`. The entry must state the reason, decision, changed documents or structures, preserved boundaries, and verification result.
3. Do not create a separate summary note when the existing design decision and change record are the representative targets. Do not add ordinary resource-note activity to the human-readable change record; `audit-change` remains the mechanical trace for those operations.
4. Re-read every changed system document, synchronize the index once, and confirm a bounded `--include-system` search rediscovers both the current policy and its change record. A knowledge-system change is incomplete until this succeeds.
5. If the change record cannot be updated or rediscovered, stop and report the system change as partial with the exact affected paths and issue. Never claim the policy change is complete.

This gate automates recording for changes performed through the supported `obsidian-knowledge` workflow. It does not claim to detect edits made manually or by unrelated applications outside the skill.

## Save reusable knowledge

Save only when the user explicitly asks to capture, store, update, or manage Obsidian knowledge.

Before choosing a destination, category, or resource type, read the current configured `<vault>/지식 시스템/폴더 및 분류 규칙.md` and apply its `저장 전 분류 확인` procedure. It is the sole category authority; hubs, the project registry, schema references, old notes, and memory are not substitutes. Reuse the read within the same save task unless the policy changes. If unreadable, report the blocker without guessing. Keep the short purpose/evidence/destination rationale required there. A clear, explicitly requested single save needs no extra approval; preserve batch selection, ambiguity questions, synthesis permissions, and quality gates.

1. For an explicit save request, use the bounded routing search before choosing a destination:

   ```text
   uv run --script <ingest> search --vault <vault> --include-system --routing "<query>"
   ```

   It may use at most 10 FTS candidates and three routing cards totaling 2,000 vault-derived characters. Classify the request as `new-save`, `synthesis-eligible`, or `defer`.
   Every note created or updated through this trusted conversation must set `capture_origin: trusted-conversation`; `source_type` continues to describe the evidence source and never determines capture authority.
2. `new-save`: create a distinct retrieval-ready note when no representative note owns the conclusion. Do not retrieve an existing body when the cards make this clear.
3. `synthesis-eligible`: retrieve at most three selected notes totaling 15,000 vault-derived characters only when exactly one trusted, AI-managed representative note has the same domain, project, and knowledge role. Choose `no-change`, `propose`, or `update-one`.
4. `defer`: do not modify an existing note when candidates are multiple, conclusions conflict, source verification is low, or the target is user-authored. Preserve the new material in a safe new note or review inbox and ask one focused question.
5. Direct inbox and watcher processing remain create-or-hold only. They never merge, synthesize, or modify an existing note.
6. Search for matching decisions and titles before creating a note.
7. For conversations, preserve durable decisions, constraints, procedures, and exceptions. Do not save a raw transcript.
8. Never delete, consolidate, or modify a user-authored note. `update-one` may change only its single trusted representative target.
9. Use `템플릿/AI 콘텐츠 노트 템플릿.md` for AI material and `템플릿/일반 지식 노트 템플릿.md` otherwise.
10. Keep domain, resource type, and project context separate. Use `project_id` only for a registered user project, `related_projects` only for links, and `source_repository` for an external repository identity; never use the deprecated `projects` field.
11. Include Korean and English retrieval keywords, use conditions, capabilities, input-to-output, verification status, checked content scope, reuse steps, and links to `[[지식 허브]]`.
12. Use one primary destination from the current canonical classification policy. Use the schema reference only for metadata and implementation constraints; follow the canonical policy for uncertain or new-domain classification.
13. Never overwrite an existing note path. Choose a distinct title when a path already exists.
14. Run the canonical quality, path-scoped index, and rediscovery postflight:

   ```text
   uv run --script <ingest> verify-capture --vault <vault> --path <absolute-note-path> --capture-origin trusted-conversation --action <create-or-update>
   ```

15. Parse its JSON state and audit fields. `searchable` means the note passed the shared quality contract, the one path was indexed, and a bounded future query rediscovered it. `saved-index-pending` means the note bytes are saved but searchability still needs recovery. `held` means the quality or authorization gate failed. `audit_pending` reports only audit append availability.
16. In the final user response, report the exact vault-relative path and state for every created or updated note (for example, `저장 위치: AI 도구/example.md`). Report the path even when the state is `saved-index-pending` or `held`; do not present only a parent folder. Claim a searchable completed save only for `searchable`; report the concrete issue codes for `saved-index-pending` or `held`.

The direct-save and Raw paths share the same quality contract and the states `searchable`, `saved-index-pending`, and `held`, but not the same authority. Direct saves use `trusted-conversation` and retain bounded `new-save|synthesis-eligible|defer` plus max-one `update-one`. Raw scanner/watcher saves use `direct-inbox`, remain create-or-hold, and cannot merge, update, synthesize, or create vault-governance notes.

## Development routing registry

For a development note, read `<vault>/지식 시스템/사용자 프로젝트 등록부.md` before assigning a project path. It is the sole authority for `개발/프로젝트/`.

1. Treat any model-produced `destination` as `requested_destination`, not as an authority. The local router resolves and records the final path.
2. Route to `개발/프로젝트/` only when all three conditions hold: `resource_type: project_artifact`, `ownership: user`, and a `project_id` registered in the registry.
3. Apply development-tool metadata (`resource_type: tool`, `ownership: external`, `source_repository`) only after the canonical policy identifies the note as an external development tool. GitHub origin alone never selects a category. Do not infer user ownership from a local clone, PRD, TODO, code, or a related project.
4. `related_projects` is connection metadata only and never selects a folder. Do not emit `projects`.
5. Keep an external resource description in its canonical purpose-based category, separate from a user project's adoption decision; only the registered user's decision or work record may be a project artifact.
6. Before changing existing `개발/프로젝트/` notes, create a dry-run report with:

   ```text
   uv run --script <ingest> migrate-development-projects --vault <vault>
   ```

   Review `current_path`, `planned_path`, `reason`, and `metadata_changes`; use `--apply` only after that report. Every routing audit event must contain `registry_match`, `routing_rule`, `requested_destination`, `final_destination`, and `reason`. If that pre-publication audit append fails, hold the direct-inbox source before archive or publication.

## Knowledge health check

Generate local maintenance candidates on demand with the configured command:

```text
uv run --script <ingest> knowledge-check --vault <vault>
```

It is read-only local candidate generation: at most 10 results, no LLM, no Markdown filesystem scan, no sync or rebuild, and no fallback. `index-stale` and `index-unavailable` are results to report, not triggers to repair the index automatically. The separate monthly LaunchAgent is rendered, never installed, with:

```text
uv run --script <ingest> render-health-plist --vault <vault>
```

It runs on day 1 at 21:15 under its own label and logs; the existing daily 21:00 job remains unchanged.

## Direct inbox

For source material that should be classified by the local Codex pipeline, place a copy in `수신함/직접 추가/`. The scanner uses `capture_origin: direct-inbox`, creates a new note or holds the source, and never merges, updates, synthesizes, or creates a vault-governance note. Its canonical postflight reports `searchable`, `saved-index-pending`, or `held`. It archives the source locally after promotion and never cleans old archives unless the user explicitly passes `--cleanup-expired` or runs `cleanup`.

Read [vault-schema.md](references/vault-schema.md) for metadata and implementation constraints. Read the current vault classification policy for destinations and new-domain decisions.
