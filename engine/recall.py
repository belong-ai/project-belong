"""Simple source-grounded semantic recall.

This is intentionally lightweight: keyword overlap and text matching first,
embeddings/vector search later.
"""

from __future__ import annotations

import re
from uuid import uuid4

from .companion import companion_root
from .json_store import append_jsonl, read_jsonl, write_jsonl
from .schemas import now_iso


WORD_RE = re.compile(r"[a-zA-Z0-9_']+")


def _tokens(text: str) -> set[str]:
    return {token.lower() for token in WORD_RE.findall(text) if len(token) > 2}


def add_memory(
    companion_id: str,
    text: str,
    *,
    keywords: list[str] | None = None,
    source: dict | None = None,
    importance: int | float = 5,
) -> dict:
    entry = {
        "id": str(uuid4()),
        "text": text.strip(),
        "created_at": now_iso(),
        "keywords": keywords or [],
        "importance": _normalize_importance(importance),
        "source": source or {},
    }
    if not entry["text"]:
        raise ValueError("Memory text cannot be empty")
    append_jsonl(companion_root(companion_id) / "memory" / "semantic.jsonl", entry)
    return entry


def save_episode_memories(companion_id: str, session_id: str, episode_path: str, memories: list[dict]) -> list[dict]:
    """Store or replace semantic memory rows judged from a wrapped episode."""

    path = companion_root(companion_id) / "memory" / "semantic.jsonl"
    rows = read_jsonl(path)
    kept = [
        row
        for row in rows
        if not (
            row.get("source", {}).get("type") == "wrap_memory"
            and row.get("source", {}).get("session_id") == session_id
        )
    ]
    entries = []
    timestamp = now_iso()
    for index, item in enumerate(memories):
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        keywords = item.get("keywords") if isinstance(item.get("keywords"), list) else []
        importance = item.get("importance", item.get("gravity", item.get("salience", 5)))
        entries.append(
            {
                "id": str(uuid4()),
                "text": text,
                "created_at": timestamp,
                "keywords": [str(keyword) for keyword in keywords if str(keyword).strip()],
                "importance": _normalize_importance(importance),
                "source": {
                    "type": "wrap_memory",
                    "session_id": session_id,
                    "path": episode_path,
                    "index": index,
                },
            }
        )
    write_jsonl(path, [*kept, *entries])
    return entries


def recall(companion_id: str, query: str, *, limit: int = 5) -> list[dict]:
    query_tokens = _tokens(query)
    rows = read_jsonl(companion_root(companion_id) / "memory" / "semantic.jsonl")
    scored: list[tuple[float, dict]] = []

    for row in rows:
        text = row.get("text", "")
        keywords = " ".join(row.get("keywords", []))
        haystack = f"{text} {keywords}"
        hay_tokens = _tokens(haystack)
        overlap = len(query_tokens & hay_tokens)
        phrase_bonus = 2 if query.lower() and query.lower() in haystack.lower() else 0
        relevance = overlap + phrase_bonus
        importance_bonus = _normalize_importance(row.get("importance", 5)) / 10
        score = relevance + importance_bonus
        if relevance > 0:
            scored.append((score, row))

    scored.sort(key=lambda item: (item[0], item[1].get("created_at", "")), reverse=True)
    return [row for _, row in scored[:limit]]


def _normalize_importance(value: object) -> int:
    if isinstance(value, str):
        try:
            value = int(value)
        except ValueError:
            value = 5
    if type(value) not in (int, float):
        value = 5
    return max(1, min(10, int(value)))


def delete_memory(companion_id: str, memory_id: str) -> bool:
    path = companion_root(companion_id) / "memory" / "semantic.jsonl"
    rows = read_jsonl(path)
    kept = [row for row in rows if row.get("id") != memory_id]
    if len(kept) == len(rows):
        return False
    write_jsonl(path, kept)
    return True
