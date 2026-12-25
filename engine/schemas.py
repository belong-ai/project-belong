"""Shared data shapes for the Belong prototype."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class CompanionProfile:
    id: str
    name: str
    created_at: str
    description: str = ""
    version: int = 1


@dataclass
class MemoryEntry:
    id: str
    text: str
    created_at: str
    source: dict[str, Any] = field(default_factory=dict)
    keywords: list[str] = field(default_factory=list)


@dataclass
class ChatMessage:
    role: str
    content: str
    created_at: str = field(default_factory=now_iso)
