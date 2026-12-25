"""Workspace settings for the Belong prototype."""

import json
from pathlib import Path

from .paths import legacy_workspace_config_path, workspace_config_path


DEFAULT_MEMORY_SETTINGS = {
    "recall_limit": 8,
    "load_recent_summaries": 3,
    "load_recent_episodes": 2,
}


def mapping(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def read_config(path: Path) -> dict:
    try:
        return mapping(json.loads(path.read_text(encoding="utf-8")))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def read_workspace_config() -> dict:
    current = read_config(workspace_config_path())
    return current or read_config(legacy_workspace_config_path())


def normalize_memory_settings(settings: dict) -> dict[str, int]:
    result = {}
    for key in DEFAULT_MEMORY_SETTINGS:
        value = settings.get(key)
        if isinstance(value, str):
            try:
                value = int(value)
            except ValueError:
                continue
        if type(value) is int and value >= 0:
            result[key] = value
    return result


def load_memory_settings(companion_id: str) -> dict[str, int]:
    workspace = normalize_memory_settings(mapping(read_workspace_config().get("memory")))
    return {**DEFAULT_MEMORY_SETTINGS, **workspace}
