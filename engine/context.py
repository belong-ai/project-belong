"""Startup context assembly for a companion chat."""

from __future__ import annotations

import re

from .companion import companion_root, get_companion
from .json_store import read_json
from .recall import recall
from .settings import load_memory_settings


BASE_CONTRACT = """You are a Belong companion that forms continuity through
context, saved conversations, and memory.

Let personality form from the user's own conversations.
"""

WORD_RE = re.compile(r"[a-zA-Z0-9_']+")


def _load_recent_summaries(companion_id: str, limit: int) -> list[str]:
    """Load summaries embedded in recent session JSON files."""

    if limit <= 0:
        return []
    root = companion_root(companion_id)
    summaries: list[str] = []
    for path in sorted((root / "sessions").glob("*.json"), reverse=True):
        session = read_json(path, default={}) or {}
        summary = str(session.get("summary") or "").strip()
        if not summary:
            continue
        summaries.append(f"Episode: {path.name}\n{summary}")
        if len(summaries) >= limit:
            break
    return summaries


def _load_recent_episodes(companion_id: str, limit: int, *, exclude_session_id: str = "") -> list[str]:
    """Load recent episode metadata only.

    Transcript snippets should enter context through recall, not automatic
    recent-episode loading.
    """

    if limit <= 0:
        return []
    root = companion_root(companion_id)
    episodes = sorted((root / "sessions").glob("*.json"), reverse=True)
    loaded: list[str] = []
    for path in episodes:
        if exclude_session_id and path.stem == exclude_session_id:
            continue
        session = read_json(path, default={}) or {}
        meta = session.get("meta") or {}
        lines = [f"Episode: {path.name}"]
        if meta.get("title"):
            lines.append(f"Title: {meta.get('title')}")
        if meta.get("created_at"):
            lines.append(f"Created: {meta.get('created_at')}")
        if session.get("summary"):
            lines.append("Summary: embedded in this episode JSON")
        lines.append("Transcript text is not auto-loaded; use recall for bounded snippets.")
        loaded.append("\n".join(lines))
        if len(loaded) >= limit:
            break
    return loaded


def _tokens(text: str) -> set[str]:
    return {token.lower() for token in WORD_RE.findall(text) if len(token) > 2}


def _recall_episode_snippets(
    companion_id: str,
    query: str,
    *,
    limit: int,
    exclude_session_id: str = "",
) -> list[dict]:
    """Return bounded transcript snippets; never load whole episodes by default."""

    if limit <= 0 or not query.strip():
        return []
    root = companion_root(companion_id)
    query_tokens = _tokens(query)
    scored: list[tuple[int, str, dict]] = []
    for path in sorted((root / "sessions").glob("*.json"), reverse=True):
        if exclude_session_id and path.stem == exclude_session_id:
            continue
        session = read_json(path, default={}) or {}
        meta = session.get("meta") or {}
        for index, message in enumerate(session.get("messages") or []):
            content = str(message.get("content") or "").strip()
            if not content:
                continue
            overlap = len(query_tokens & _tokens(content))
            phrase_bonus = 2 if query.lower() in content.lower() else 0
            score = overlap + phrase_bonus
            if score <= 0:
                continue
            snippet = content[:700]
            item = {
                "text": snippet,
                "source": {
                    "path": path.relative_to(root).as_posix(),
                    "message_index": index,
                    "role": message.get("role", "user"),
                    "title": meta.get("title", ""),
                },
                "keywords": [],
                "kind": "episode",
            }
            scored.append((score, str(message.get("created_at") or meta.get("created_at") or ""), item))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    selected: list[tuple[int, str, dict]] = []
    used_sessions: set[str] = set()
    for item in scored:
        session_path = str((item[2].get("source") or {}).get("path") or "")
        if session_path in used_sessions:
            continue
        selected.append(item)
        used_sessions.add(session_path)
        if len(selected) >= limit:
            break
    if len(selected) < limit:
        selected_sources = {(item[2].get("source") or {}).get("path", "") + ":" + str((item[2].get("source") or {}).get("message_index", "")) for item in selected}
        for item in scored:
            source = item[2].get("source") or {}
            source_id = f"{source.get('path', '')}:{source.get('message_index', '')}"
            if source_id in selected_sources:
                continue
            selected.append(item)
            selected_sources.add(source_id)
            if len(selected) >= limit:
                break
    return [item for _, _, item in selected]


def build_startup_context_with_trace(
    companion_id: str,
    *,
    live_message: str = "",
    include_recall: bool = True,
    exclude_session_id: str = "",
) -> dict:
    """Build startup context plus transparent source metadata for the UI."""

    root = companion_root(companion_id)
    profile = get_companion(companion_id)
    memory_settings = load_memory_settings(companion_id)
    context_note = (root / "context.md").read_text(encoding="utf-8")
    context_block = context_note.strip()
    if not context_block.lower().startswith("# living context"):
        context_block = "# Living Context\n" + context_block

    summary_limit = memory_settings["load_recent_summaries"]
    episode_limit = memory_settings["load_recent_episodes"]
    recall_limit = memory_settings["recall_limit"]
    summary_paths = []
    recent_summaries = []
    if summary_limit > 0:
        for path in sorted((root / "sessions").glob("*.json"), reverse=True):
            if exclude_session_id and path.stem == exclude_session_id:
                continue
            session = read_json(path, default={}) or {}
            summary = str(session.get("summary") or "").strip()
            if not summary:
                continue
            summary_paths.append(path)
            recent_summaries.append(f"Episode: {path.name}\n{summary}")
            if len(recent_summaries) >= summary_limit:
                break

    episode_paths = []
    recent_episodes = []
    if episode_limit > 0:
        for path in sorted((root / "sessions").glob("*.json"), reverse=True):
            if exclude_session_id and path.stem == exclude_session_id:
                continue
            episode_paths.append(path)
            session = read_json(path, default={}) or {}
            meta = session.get("meta") or {}
            lines = [f"Episode: {path.name}"]
            if meta.get("title"):
                lines.append(f"Title: {meta.get('title')}")
            if meta.get("created_at"):
                lines.append(f"Created: {meta.get('created_at')}")
            if session.get("summary"):
                lines.append("Summary: embedded in this episode JSON")
            lines.append("Transcript text is not auto-loaded; use recall for bounded snippets.")
            recent_episodes.append("\n".join(lines))
            if len(recent_episodes) >= episode_limit:
                break

    recalled = (
        recall(companion_id, live_message, limit=recall_limit)
        if include_recall and live_message and recall_limit
        else []
    )
    episode_recalled = (
        _recall_episode_snippets(
            companion_id,
            live_message,
            limit=recall_limit,
            exclude_session_id=exclude_session_id,
        )
        if include_recall and live_message and recall_limit
        else []
    )

    parts = [
        BASE_CONTRACT,
        f"# Companion\nName: {profile.get('name', companion_id)}\nID: {companion_id}",
        context_block,
    ]
    if recent_summaries:
        parts.append("# Recent Saved Summaries\n" + "\n\n".join(recent_summaries))
    if recent_episodes:
        parts.append("# Recent Episodes\n" + "\n\n".join(recent_episodes))
    if recalled:
        memory_lines = []
        for item in recalled:
            source = item.get("source") or {}
            source_text = f" source={source}" if source else ""
            memory_lines.append(f"- {item.get('text', '')}{source_text}")
        parts.append("# Recalled Memory\n" + "\n".join(memory_lines))
    if episode_recalled:
        episode_lines = []
        for item in episode_recalled:
            source = item.get("source") or {}
            episode_lines.append(
                f"- {source.get('path', '')} message {source.get('message_index', '')} "
                f"({source.get('role', 'user')}): {item.get('text', '')}"
            )
        parts.append("# Recalled Episode Snippets\n" + "\n".join(episode_lines))

    files = [
        {"path": "profile.json", "purpose": "companion name and identity"},
        {"path": "context.md", "purpose": "living context note"},
    ]
    files.extend(
        {"path": path.relative_to(root).as_posix(), "purpose": "recent embedded summary"}
        for path in summary_paths
    )
    files.extend(
        {"path": path.relative_to(root).as_posix(), "purpose": "recent episode"}
        for path in episode_paths
    )
    if include_recall and live_message and recall_limit:
        files.append({"path": "memory/semantic.jsonl", "purpose": "semantic recall search"})
        files.append({"path": "sessions/*.json", "purpose": "bounded episode snippet recall"})

    return {
        "context": "\n\n".join(part.strip() for part in parts if part.strip()),
        "trace": {
            "files": files,
            "settings": {
                "recall_limit": recall_limit,
                "load_recent_summaries": summary_limit,
                "load_recent_episodes": episode_limit,
            },
            "recall": {
                "searched": bool(include_recall and live_message and recall_limit),
                "hits": len(recalled) + len(episode_recalled),
                "items": [
                    {
                        "text": str(item.get("text") or "")[:240],
                        "source": item.get("source") or {},
                        "keywords": item.get("keywords") or [],
                        "kind": item.get("kind", "semantic"),
                    }
                    for item in [*recalled, *episode_recalled]
                ],
            },
        },
    }


def build_turn_recall_context_with_trace(
    companion_id: str,
    *,
    live_message: str = "",
    exclude_session_id: str = "",
) -> dict:
    """Build current-turn retrieval without rebuilding the stable startup context."""

    memory_settings = load_memory_settings(companion_id)
    recall_limit = memory_settings["recall_limit"]
    recalled = recall(companion_id, live_message, limit=recall_limit) if live_message and recall_limit else []
    episode_recalled = (
        _recall_episode_snippets(
            companion_id,
            live_message,
            limit=recall_limit,
            exclude_session_id=exclude_session_id,
        )
        if live_message and recall_limit
        else []
    )

    parts = []
    if recalled:
        memory_lines = []
        for item in recalled:
            source = item.get("source") or {}
            source_text = f" source={source}" if source else ""
            memory_lines.append(f"- {item.get('text', '')}{source_text}")
        parts.append("# Current Turn Recalled Memory\n" + "\n".join(memory_lines))
    if episode_recalled:
        episode_lines = []
        for item in episode_recalled:
            source = item.get("source") or {}
            episode_lines.append(
                f"- {source.get('path', '')} message {source.get('message_index', '')} "
                f"({source.get('role', 'user')}): {item.get('text', '')}"
            )
        parts.append("# Current Turn Recalled Episode Snippets\n" + "\n".join(episode_lines))

    searched = bool(live_message and recall_limit)
    return {
        "context": "\n\n".join(part.strip() for part in parts if part.strip()),
        "trace": {
            "files": (
                [
                    {"path": "memory/semantic.jsonl", "purpose": "current-turn semantic recall search"},
                    {"path": "sessions/*.json", "purpose": "current-turn bounded episode snippet recall"},
                ]
                if searched
                else []
            ),
            "settings": {"recall_limit": recall_limit},
            "recall": {
                "searched": searched,
                "hits": len(recalled) + len(episode_recalled),
                "items": [
                    {
                        "text": str(item.get("text") or "")[:240],
                        "source": item.get("source") or {},
                        "keywords": item.get("keywords") or [],
                        "kind": item.get("kind", "semantic"),
                    }
                    for item in [*recalled, *episode_recalled]
                ],
            },
        },
    }


def build_startup_context(
    companion_id: str,
    *,
    live_message: str = "",
    include_recall: bool = True,
    exclude_session_id: str = "",
) -> str:
    """Build the prompt/context block for a fresh model call."""
    return build_startup_context_with_trace(
        companion_id,
        live_message=live_message,
        include_recall=include_recall,
        exclude_session_id=exclude_session_id,
    )["context"]
