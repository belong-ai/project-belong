"""Companion folder management."""

from __future__ import annotations

import shutil
from dataclasses import asdict
from pathlib import Path

from .json_store import read_json, write_json
from .paths import companion_dir, companions_dir, ensure_companion_dirs, slugify, templates_root
from .schemas import CompanionProfile, now_iso


DEFAULT_CONTEXT = """# Living Context

I'm a Belong companion that forms continuity through context, saved
conversations, and memory.

Let personality form from the user's own conversations.
"""


def _blank_companion_template() -> Path:
    return templates_root() / ".memory" / "companions" / "blank-companion"


def _unique_companion_id(base_id: str) -> str:
    cid = base_id
    counter = 2
    while (companion_dir(cid) / "profile.json").exists():
        cid = f"{base_id}-{counter}"
        counter += 1
    return cid

def create_companion(
    name: str,
    *,
    companion_id: str | None = None,
    description: str = "",
    context: str | None = None,
) -> dict:
    """Create a blank companion and return its profile."""

    cid = companion_id or _unique_companion_id(slugify(name))
    template = _blank_companion_template()
    root = companion_dir(cid)
    if template.exists():
        root.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(template, root, dirs_exist_ok=True)
    root = ensure_companion_dirs(cid)

    profile = CompanionProfile(
        id=cid,
        name=name.strip() or cid,
        description=description.strip(),
        created_at=now_iso(),
    )
    write_json(root / "profile.json", asdict(profile))
    context_path = root / "context.md"
    if context is not None or not context_path.exists():
        context_path.write_text(context or DEFAULT_CONTEXT, encoding="utf-8")
    (root / "memory" / "semantic.jsonl").touch(exist_ok=True)
    return asdict(profile)


def get_companion(companion_id: str) -> dict:
    root = companion_dir(companion_id)
    profile = read_json(root / "profile.json")
    if not profile:
        raise FileNotFoundError(f"Companion not found: {companion_id}")
    return profile


def list_companions() -> list[dict]:
    base = companions_dir()
    if not base.exists():
        return []
    profiles: list[dict] = []
    for child in sorted(base.iterdir(), key=lambda p: p.name):
        if not child.is_dir():
            continue
        profile = read_json(child / "profile.json")
        if profile:
            profiles.append(profile)
    return profiles


def companion_root(companion_id: str) -> Path:
    root = companion_dir(companion_id)
    if not (root / "profile.json").exists():
        raise FileNotFoundError(f"Companion not found: {companion_id}")
    return root
