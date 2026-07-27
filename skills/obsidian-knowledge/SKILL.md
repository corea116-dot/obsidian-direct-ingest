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

## Save reusable knowledge

Save only when the user explicitly asks to capture, store, update, or manage Obsidian knowledge.

1. Search for matching decisions and titles before creating a note.
2. For conversations, preserve durable decisions, constraints, procedures, and exceptions. Do not save a raw transcript.
3. Merge into an existing decision note only when the match is clear. Never delete or consolidate user-authored notes without explicit permission.
4. Use `템플릿/AI 콘텐츠 노트 템플릿.md` for AI material and `템플릿/일반 지식 노트 템플릿.md` otherwise.
5. Keep domain, project, and resource type as separate metadata.
6. Include Korean and English retrieval keywords, use conditions, capabilities, input-to-output, verification status, checked content scope, reuse steps, and links to `[[지식 허브]]`.
7. Use one primary destination from the vault schema. If a new domain is uncertain, save the draft in `수신함/검토 대기/` and ask the user before creating a domain.
8. Never overwrite an existing note. Choose a distinct title when a path already exists.
9. Validate the completed note:

   ```text
   uv run --script <validator> <absolute-note-path>
   ```

10. Only after validation passes, update the single-note index:

    ```text
    uv run --script <ingest> sync-index --vault <vault> --path <absolute-note-path>
    ```

11. Report the saved path and verification result.

## Direct inbox

For source material that should be classified by the local Codex pipeline, place a copy in `수신함/직접 추가/`. The scanner processes only stable Markdown files in that directory. It archives the source locally after promotion and never cleans old archives unless the user explicitly passes `--cleanup-expired` or runs `cleanup`.

Read [vault-schema.md](references/vault-schema.md) when choosing metadata, destinations, or new-domain handling.
