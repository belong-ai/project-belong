"""Session persistence for companion conversations."""

from __future__ import annotations

from .companion import companion_root
from .json_store import read_json, read_jsonl, write_json
from .schemas import now_iso


def _timestamp_id() -> str:
    return now_iso().replace("+00:00", "Z").replace(":", "")


def _session_file(companion_id: str, session_id: str):
    return companion_root(companion_id) / "sessions" / f"{session_id}.json"


def _legacy_session_dir(companion_id: str, session_id: str):
    return companion_root(companion_id) / "sessions" / session_id


def create_session(companion_id: str, *, title: str = "") -> dict:
    root = companion_root(companion_id)
    sessions_dir = root / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    base_id = _timestamp_id()
    session_id = base_id
    counter = 2
    while (sessions_dir / f"{session_id}.json").exists() or (sessions_dir / session_id).exists():
        session_id = f"{base_id}-{counter}"
        counter += 1
    meta = {
        "id": session_id,
        "title": title,
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    write_json(sessions_dir / f"{session_id}.json", {"meta": meta, "messages": []})
    return meta


def append_message(companion_id: str, session_id: str, role: str, content: str) -> dict:
    message = {"role": role, "content": content, "created_at": now_iso()}
    path = _session_file(companion_id, session_id)
    if path.exists():
        session = read_json(path, default={}) or {}
        meta = session.get("meta") or {}
        messages = session.get("messages") or []
        messages.append(message)
        meta["updated_at"] = now_iso()
        session["meta"] = meta
        session["messages"] = messages
        write_json(path, session)
        return message

    session_dir = _legacy_session_dir(companion_id, session_id)
    if not session_dir.exists():
        raise FileNotFoundError(f"Session not found: {session_id}")
    from .json_store import append_jsonl

    append_jsonl(session_dir / "messages.jsonl", message)
    meta = read_json(session_dir / "meta.json", default={}) or {}
    meta["updated_at"] = now_iso()
    write_json(session_dir / "meta.json", meta)
    return message


def load_session(companion_id: str, session_id: str) -> dict:
    path = _session_file(companion_id, session_id)
    if path.exists():
        session = read_json(path, default={}) or {}
        return {
            "meta": session.get("meta") or {},
            "messages": session.get("messages") or [],
            "summary": str(session.get("summary") or ""),
            "context_snapshot": str(session.get("context_snapshot") or ""),
            "context_trace": session.get("context_trace") or {},
        }

    session_dir = _legacy_session_dir(companion_id, session_id)
    if not session_dir.exists():
        raise FileNotFoundError(f"Session not found: {session_id}")
    return {
        "meta": read_json(session_dir / "meta.json", default={}) or {},
        "messages": read_jsonl(session_dir / "messages.jsonl"),
    }


def save_summary(companion_id: str, session_id: str, summary: str) -> str:
    text = summary.strip()
    if not text:
        raise ValueError("Summary cannot be empty")
    session = load_session(companion_id, session_id)
    meta = session.get("meta") or {}
    meta["wrapped_at"] = now_iso()
    path = _session_file(companion_id, session_id)
    if path.exists():
        payload = read_json(path, default={}) or {}
        payload["meta"] = meta
        payload["messages"] = session.get("messages") or []
        payload["summary"] = text
        write_json(path, payload)
        return str(path.relative_to(companion_root(companion_id)).as_posix())
    legacy_dir = _legacy_session_dir(companion_id, session_id)
    write_json(legacy_dir / "summary.json", {"summary": text, "wrapped_at": meta["wrapped_at"]})
    write_json(legacy_dir / "meta.json", meta)
    return str((legacy_dir / "summary.json").relative_to(companion_root(companion_id)).as_posix())


def save_context_snapshot(companion_id: str, session_id: str, context: str, trace: dict) -> None:
    path = _session_file(companion_id, session_id)
    if not path.exists():
        return
    session = read_json(path, default={}) or {}
    session["context_snapshot"] = context
    session["context_trace"] = trace
    write_json(path, session)
