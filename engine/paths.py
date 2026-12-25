"""Filesystem layout for the Belong prototype."""

from __future__ import annotations

import os
import re
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MEMORY_ROOT = PROJECT_ROOT / ".memory"
LEGACY_MEMORY_ROOT = PROJECT_ROOT / "memory"
DEFAULT_SETTINGS_ROOT = PROJECT_ROOT / "settings"
TEMPLATES_ROOT = PROJECT_ROOT / "templates"


def memory_root() -> Path:
    """Return the user memory root.

    `BELONG_MEMORY_DIR` lets an IDE session or app surface open a different
    shared memory folder. `BELONG_DATA_DIR` is accepted as a legacy alias.
    """

    override = os.environ.get("BELONG_MEMORY_DIR") or os.environ.get("BELONG_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if DEFAULT_MEMORY_ROOT.exists() or not (LEGACY_MEMORY_ROOT / "companions").exists():
        return DEFAULT_MEMORY_ROOT
    return LEGACY_MEMORY_ROOT


def settings_root() -> Path:
    """Return the shared settings root."""

    override = os.environ.get("BELONG_SETTINGS_DIR")
    return Path(override).expanduser().resolve() if override else DEFAULT_SETTINGS_ROOT


def data_root() -> Path:
    """Backward-compatible name for the memory root."""

    return memory_root()


def workspace_config_path() -> Path:
    return settings_root() / "workspace.local.json"


def legacy_workspace_config_path() -> Path:
    return settings_root() / "workspace.json"


def templates_root() -> Path:
    return TEMPLATES_ROOT


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "companion"


def companions_dir() -> Path:
    return memory_root() / "companions"


def companion_dir(companion_id: str) -> Path:
    return companions_dir() / companion_id


def ensure_companion_dirs(companion_id: str) -> Path:
    root = companion_dir(companion_id)
    (root / "memory").mkdir(parents=True, exist_ok=True)
    (root / "sessions").mkdir(parents=True, exist_ok=True)
    return root
