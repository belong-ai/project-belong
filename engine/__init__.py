"""Small generic engine for the Belong AI prototype.

The first prototype is context-note based: a companion has a profile, a living
context note, source-backed memory, and saved sessions.
"""

from .companion import create_companion, get_companion, list_companions
from .context import build_startup_context
from .recall import add_memory, delete_memory, recall
from .session import append_message, create_session, load_session, save_summary

__all__ = [
    "add_memory",
    "append_message",
    "build_startup_context",
    "create_companion",
    "create_session",
    "delete_memory",
    "get_companion",
    "list_companions",
    "load_session",
    "recall",
    "save_summary",
]
