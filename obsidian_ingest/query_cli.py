from __future__ import annotations

import argparse
import json
from datetime import datetime

from .index_models import IndexCheckResult
from .models import IngestConfig
from .search import retrieve_notes, routing_search, search_notes


def check_payload(result: IndexCheckResult) -> dict[str, int | str]:
    return {
        "note_count": result.note_count,
        "fts_count": result.fts_count,
        "url_count": result.url_count,
        "missing_path_count": result.missing_path_count,
        "quick_check": result.quick_check,
    }


def run_search(
    arguments: argparse.Namespace,
    config: IngestConfig,
    now: datetime,
) -> int:
    if arguments.routing:
        result = routing_search(config, arguments.query, now, arguments.include_system)
    else:
        result = search_notes(config, arguments.query, now, arguments.include_system)
    print(
        json.dumps(
            {
                "candidate_count": result.candidate_count,
                "chars_used": result.chars_used,
                "max_chars": result.max_chars,
                "index_last_synced_at": result.index_last_synced_at,
                "index_stale": result.index_stale,
                "fallback_used": result.fallback_used,
                "fallback_reason": result.fallback_reason,
                "cards": [
                    {
                        "note_id": item.note_id,
                        "title": item.title,
                        "note_path": item.note_path,
                        "domain": item.domain,
                        "status": item.status,
                        "source_verification": item.source_verification,
                        "summary": item.summary,
                        "search_card": item.search_card,
                        "score": item.score,
                        "chars_used": item.chars_used,
                    }
                    for item in result.cards
                ],
            },
            ensure_ascii=False,
        )
    )
    return 0


def run_retrieve(arguments: argparse.Namespace, config: IngestConfig) -> int:
    result = retrieve_notes(
        config,
        tuple(arguments.note_id),
        arguments.query,
        arguments.used_chars,
    )
    print(
        json.dumps(
            {
                "excerpt_chars": result.excerpt_chars,
                "total_chars": result.total_chars,
                "max_chars": result.max_chars,
                "insufficient_context": result.insufficient_context,
                "excerpts": [
                    {
                        "note_id": item.note_id,
                        "title": item.title,
                        "note_path": item.note_path,
                        "heading": item.heading,
                        "text": item.text,
                        "chars_used": item.chars_used,
                    }
                    for item in result.excerpts
                ],
            },
            ensure_ascii=False,
        )
    )
    return 0
