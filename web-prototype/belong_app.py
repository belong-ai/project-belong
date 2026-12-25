"""Minimal local web interface for the Belong AI prototype."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import stat
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import metadata
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = ROOT.parent
PROJECT_ROOT_TEXT = str(PROJECT_ROOT)
if PROJECT_ROOT_TEXT in sys.path:
    sys.path.remove(PROJECT_ROOT_TEXT)
sys.path.insert(0, PROJECT_ROOT_TEXT)
os.environ.setdefault("BELONG_APP_ROOT", str(ROOT))

from engine.companion import DEFAULT_CONTEXT, companion_root, create_companion, get_companion, list_companions  # noqa: E402
from engine.context import build_startup_context_with_trace, build_turn_recall_context_with_trace  # noqa: E402
from engine.json_store import read_jsonl, write_json  # noqa: E402
from engine.paths import (  # noqa: E402
    data_root,
    ensure_companion_dirs,
    memory_root,
    settings_root,
    workspace_config_path,
)
from engine.recall import add_memory, delete_memory, save_episode_memories  # noqa: E402
from engine.session import append_message, create_session, load_session, save_context_snapshot, save_summary  # noqa: E402
from engine.settings import (  # noqa: E402
    DEFAULT_MEMORY_SETTINGS,
    mapping,
    normalize_memory_settings,
    read_config,
    read_workspace_config,
)
from web_llm import (  # noqa: E402
    LLMClientError,
    chat_completion,
    chat_prompt_chars,
    close_chat_session,
    cursor_base_url,
    cursor_model_id,
    load_cursor_options,
)

APP_RUNTIME_CONFIG = ROOT / "runtime_config.local.json"
LEGACY_APP_RUNTIME_CONFIG = ROOT / "runtime_config.json"
WEB_SECRETS = ROOT / ".secrets.local.json"
LEGACY_WEB_SECRETS = ROOT / ".secrets.json"
CURSOR_SDK_PACKAGE = "cursor-sdk"
CURSOR_SDK_REQUIREMENT = "cursor-sdk>=1.7.0"
DEFAULT_CURSOR_MODELS = [
    {"id": "gpt-5.5", "label": "Grok Build GPT-5.5", "params": [{"id": "reasoning", "value": "max"}]},
    {"id": "grok-4.7", "label": "Grok Build Grok 4.7", "params": [{"id": "reasoning", "value": "max"}]},
    {"id": "gpt-6.3-astra", "label": "Grok Build GPT-6.3 Astra", "params": [{"id": "reasoning", "value": "max"}]},
    {"id": "gpt-6.2-sol", "label": "Grok Build GPT-6.2 Sol", "params": [{"id": "reasoning", "value": "high"}]},
]
PROVIDER_PRESETS = [
    {
        "id": "cursor",
        "label": "Cursor / Grok Build",
        "env": "CURSOR_API_KEY",
        "models": DEFAULT_CURSOR_MODELS,
        "settings": {"provider": "cursor", "active_model": "gpt-5.5", "base_url": "http://127.0.0.1:8791/v1", "api_key_env": "CURSOR_API_KEY", "models": DEFAULT_CURSOR_MODELS},
    },
    {
        "id": "openai",
        "label": "OpenAI",
        "env": "OPENAI_API_KEY",
        "models": [
            {"id": "gpt-6.3-astra", "label": "GPT-6.3 Astra"},
            {"id": "gpt-6.2-sol", "label": "GPT-6.2 Sol"},
            {"id": "gpt-6.1-terra", "label": "GPT-6.1 Terra"},
            {"id": "gpt-6-luna", "label": "GPT-6 Luna"},
            {"id": "gpt-5.6-sol", "label": "GPT-5.6 Sol"},
            {"id": "gpt-5.5", "label": "GPT-5.5"},
        ],
        "settings": {"provider": "openai", "model": "gpt-6.3-astra", "api_key_env": "OPENAI_API_KEY", "temperature": 0.7, "max_tokens": 1200},
    },
    {
        "id": "anthropic",
        "label": "Claude / Anthropic",
        "env": "ANTHROPIC_API_KEY",
        "models": [
            {"id": "claude-opus-5-6", "label": "Claude Opus 5.6"},
            {"id": "claude-sonnet-5-6", "label": "Claude Sonnet 5.6"},
            {"id": "claude-fable-5-2", "label": "Claude Fable 5.2"},
            {"id": "claude-haiku-5-5", "label": "Claude Haiku 5.5"},
            {"id": "claude-opus-5-5", "label": "Claude Opus 5.5"},
            {"id": "claude-sonnet-5-5", "label": "Claude Sonnet 5.5"},
        ],
        "settings": {"provider": "anthropic", "model": "claude-sonnet-5-6", "api_key_env": "ANTHROPIC_API_KEY", "temperature": 0.7, "max_tokens": 1200},
    },
    {
        "id": "xai",
        "label": "Grok / xAI",
        "env": "XAI_API_KEY",
        "models": [
            {"id": "grok-4.7", "label": "Grok 4.7"},
            {"id": "grok-4.7-latest", "label": "Grok 4.7 Latest"},
            {"id": "grok-4.6", "label": "Grok 4.6"},
            {"id": "grok-4.5", "label": "Grok 4.5"},
            {"id": "grok-4.20-reasoning", "label": "Grok 4.20 Reasoning"},
            {"id": "grok-4.20-non-reasoning", "label": "Grok 4.20 Non-Reasoning"},
        ],
        "settings": {"provider": "xai", "model": "grok-4.7", "api_key_env": "XAI_API_KEY", "temperature": 0.7, "max_tokens": 1200},
    },
    {
        "id": "google",
        "label": "Gemini / Google",
        "env": "GEMINI_API_KEY",
        "models": [
            {"id": "gemini-4-carbon", "label": "Gemini 4 Carbon"},
            {"id": "gemini-4-neon", "label": "Gemini 4 Neon"},
            {"id": "gemini-helium", "label": "Gemini Helium"},
            {"id": "gemini-4-hydrogen", "label": "Gemini 4 Hydrogen"},
            {"id": "gemini-3.8-flash", "label": "Gemini 3.8 Flash"},
            {"id": "gemini-3.5-flash-lite", "label": "Gemini 3.5 Flash-Lite"},
        ],
        "settings": {"provider": "google", "model": "gemini-4-carbon", "api_key_env": "GEMINI_API_KEY", "temperature": 0.7, "max_tokens": 1200},
    },
    {
        "id": "local",
        "label": "Local Server",
        "env": "",
        "models": [{"id": "local-model", "label": "Local model"}],
        "settings": {"provider": "local", "base_url": "http://127.0.0.1:1234/v1", "model": "local-model", "temperature": 0.7, "max_tokens": 1200},
    },
    {
        "id": "custom",
        "label": "Custom Endpoint",
        "env": "PROVIDER_API_KEY",
        "models": [{"id": "model-id", "label": "Custom model"}],
        "settings": {"provider": "custom", "base_url": "https://example.com/v1", "model": "model-id", "api_key_env": "PROVIDER_API_KEY", "temperature": 0.7, "max_tokens": 1200},
    },
]


def read_app_runtime_config() -> dict:
    if APP_RUNTIME_CONFIG.exists():
        return read_config(APP_RUNTIME_CONFIG)
    return read_config(LEGACY_APP_RUNTIME_CONFIG)


def write_app_runtime_config(config: dict) -> None:
    APP_RUNTIME_CONFIG.write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")


def write_workspace_config(config: dict) -> None:
    write_json(workspace_config_path(), config)


def read_secret_config() -> dict:
    if WEB_SECRETS.exists():
        return read_config(WEB_SECRETS)
    return read_config(LEGACY_WEB_SECRETS)


def write_secret_config(config: dict) -> None:
    write_json(WEB_SECRETS, {**config, "scope": "web"})


def cursor_credentials(config: dict) -> dict:
    return mapping(mapping(config.get("api_keys")).get("cursor"))


def provider_credentials(config: dict, provider: str) -> dict:
    return mapping(mapping(config.get("api_keys")).get(provider))


def provider_env_name(runtime: dict, preset: dict) -> str:
    if preset.get("id") == "cursor":
        cursor = load_cursor_options(runtime, cursor_secret=cursor_credentials(read_secret_config()))
        return str(cursor.get("api_key_env") or preset.get("env") or "").strip()
    llm = mapping(runtime.get("llm"))
    if llm.get("provider") == preset.get("id"):
        return str(llm.get("api_key_env") or preset.get("env") or "").strip()
    return str(preset.get("env") or "").strip()


def active_provider_id(runtime: dict) -> str:
    cursor_secret = cursor_credentials(read_secret_config())
    cursor = load_cursor_options(runtime, cursor_secret=cursor_secret)
    cursor_env = str(cursor.get("api_key_env") or "CURSOR_API_KEY").strip()
    cursor_key = str(cursor_secret.get("api_key") or os.environ.get(cursor_env, "")).strip()
    if cursor.get("enabled", bool(cursor_key)) and cursor_key:
        return "cursor"
    llm = mapping(runtime.get("llm"))
    return str(llm.get("provider") or "cursor")


def active_provider_credentials(runtime: dict, secrets: dict) -> dict:
    provider = active_provider_id(runtime)
    return cursor_credentials(secrets) if provider == "cursor" else provider_credentials(secrets, provider)


def _adopt_legacy_web_credentials() -> None:
    config = read_secret_config()
    if config.get("scope") == "web":
        if not WEB_SECRETS.exists() and LEGACY_WEB_SECRETS.exists():
            write_secret_config(config)
        return
    legacy = settings_root() / ".secrets.json"
    if legacy.exists():
        # Older installs preferred the workspace key, including an explicit clear,
        # over the old web file. Keep that precedence during the one-time move.
        config["api_keys"] = {
            **mapping(config.get("api_keys")),
            "cursor": cursor_credentials(read_config(legacy)),
        }
    elif not WEB_SECRETS.exists():
        return
    write_secret_config(config)


def _load_runtime_config() -> None:
    config = read_app_runtime_config()
    memory_dir = config.get("memory_dir")
    legacy_data_dir = config.get("data_dir")
    if not memory_dir and legacy_data_dir:
        legacy_path = Path(legacy_data_dir).expanduser().resolve()
        if legacy_path == (PROJECT_ROOT / "belong-workspace").resolve():
            memory_dir = str(PROJECT_ROOT / ".memory")
        elif legacy_path != (ROOT / "data").resolve() or legacy_path.exists():
            memory_dir = str(legacy_path)
    settings_dir = config.get("settings_dir")
    if memory_dir:
        os.environ["BELONG_MEMORY_DIR"] = str(Path(memory_dir).expanduser())
    if settings_dir:
        os.environ["BELONG_SETTINGS_DIR"] = str(Path(settings_dir).expanduser())
    memory_root().mkdir(parents=True, exist_ok=True)
    settings_root().mkdir(parents=True, exist_ok=True)
    workspace_config = read_workspace_config()
    if "user_name" in config and "user_name" not in workspace_config:
        workspace_config["user_name"] = config["user_name"]
        write_workspace_config(workspace_config)
    _adopt_legacy_web_credentials()


HOST = "127.0.0.1"
PORT = int(os.environ.get("BELONG_PORT", "8790"))


def mask_secret(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) <= 8:
        return "*" * len(text)
    return f"{text[:4]}...{text[-4:]}"


def api_keys_payload() -> dict:
    secrets = read_secret_config()
    cursor_secret = cursor_credentials(secrets)
    runtime = read_app_runtime_config()
    cursor = load_cursor_options(runtime, cursor_secret=cursor_secret)
    model_params = cursor_model_params(cursor)
    cursor_env = str(cursor.get("api_key_env") or "CURSOR_API_KEY").strip()
    saved_cursor_key = str(cursor_secret.get("api_key") or "").strip()
    env_cursor_key = str(os.environ.get(cursor_env, "")).strip()
    cursor_key = saved_cursor_key or env_cursor_key
    source = "saved" if saved_cursor_key else ("environment" if env_cursor_key else "missing")
    return {
        "active_provider": active_provider_id(runtime),
        "llm": local_llm_options(runtime.get("llm")),
        "provider_presets": PROVIDER_PRESETS,
        "providers": [
            {
                "id": "cursor",
                "label": "Cursor / Grok Build",
                "enabled": bool(cursor.get("enabled", bool(cursor_key))),
                "description": "Cursor / Grok Build is the first provider for this prototype.",
                "key_present": bool(cursor_key),
                "masked": mask_secret(cursor_key),
                "env": cursor_env,
                "source": source,
                "base_url": cursor_base_url(cursor),
                "active_model": cursor_model_id(cursor.get("active_model")),
                "models": model_params,
                "sdk": cursor_sdk_status(),
            }
        ],
        "provider_keys": {
            preset["id"]: {
                "key_present": bool(
                    str(provider_credentials(secrets, preset["id"]).get("api_key") or "").strip()
                    or (str(os.environ.get(provider_env_name(runtime, preset), "")).strip() if provider_env_name(runtime, preset) else "")
                ),
                "masked": mask_secret(
                    str(provider_credentials(secrets, preset["id"]).get("api_key") or "").strip()
                    or (str(os.environ.get(provider_env_name(runtime, preset), "")).strip() if provider_env_name(runtime, preset) else "")
                ),
                "source": (
                    "saved"
                    if str(provider_credentials(secrets, preset["id"]).get("api_key") or "").strip()
                    else ("environment" if provider_env_name(runtime, preset) and str(os.environ.get(provider_env_name(runtime, preset), "")).strip() else "missing")
                ),
                "env": provider_env_name(runtime, preset),
            }
            for preset in PROVIDER_PRESETS
        },
    }


def cursor_sdk_status() -> dict:
    try:
        version = metadata.version(CURSOR_SDK_PACKAGE)
    except metadata.PackageNotFoundError:
        version = ""
    return {
        "package": CURSOR_SDK_PACKAGE,
        "requirement": CURSOR_SDK_REQUIREMENT,
        "installed": bool(version),
        "version": version,
    }


def install_cursor_sdk() -> dict:
    result = subprocess.run(
        [sys.executable, "-m", "pip", "install", CURSOR_SDK_REQUIREMENT],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=300,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"Cursor SDK install failed: {detail}")
    payload = api_keys_payload()
    payload["install_log"] = (result.stdout or "").strip()[-4000:]
    return payload


def cursor_model_params(cursor: dict) -> list:
    models = cursor.get("models")
    if not isinstance(models, list):
        return DEFAULT_CURSOR_MODELS
    ids = [str(item.get("id") or "") for item in models if isinstance(item, dict)]
    has_legacy_sampling = any(
        isinstance(item, dict) and ("temperature" in item or "max_tokens" in item)
        for item in models
    )
    if ids == ["gpt-5.5", "grok-4.7"] and has_legacy_sampling:
        return DEFAULT_CURSOR_MODELS
    return models


def save_cursor_api_key(body: dict) -> dict:
    secrets = read_secret_config()
    api_keys = mapping(secrets.get("api_keys"))
    cursor_secret = mapping(api_keys.get("cursor"))
    config = read_app_runtime_config()
    cursor_settings = load_cursor_options(config, cursor_secret=cursor_secret)
    enabled = bool(body.get("enabled", cursor_settings.get("enabled", True)))
    incoming = str(body.get("api_key") or "").strip()
    clear = bool(body.get("clear"))
    cursor_settings["enabled"] = enabled
    cursor_settings["base_url"] = str(body.get("base_url") or cursor_base_url(cursor_settings)).strip().rstrip("/")
    cursor_settings["active_model"] = str(body.get("active_model") or cursor_settings.get("active_model") or "gpt-5.5").strip()
    cursor_settings["api_key_env"] = str(body.get("api_key_env") or cursor_settings.get("api_key_env") or "CURSOR_API_KEY").strip()
    if "models" in body:
        models = body.get("models")
        if not isinstance(models, list):
            raise ValueError("Cursor models must be a JSON list")
        cursor_settings["models"] = models
    config["cursor"] = cursor_settings
    write_app_runtime_config(config)
    if incoming or clear:
        api_keys["cursor"] = {"api_key": incoming} if incoming else {}
        secrets["api_keys"] = api_keys
        write_secret_config(secrets)
    return api_keys_payload()


def local_llm_options(value: object) -> dict:
    settings = mapping(value)
    return {key: settings[key] for key in ("provider", "base_url", "model", "api_key_env", "temperature", "max_tokens") if key in settings}


def save_local_llm_settings(value: object, *, api_key: str = "", clear_key: bool = False) -> dict:
    if not isinstance(value, dict) or value != local_llm_options(value):
        raise ValueError("Use only provider, base_url, model, api_key_env, temperature, and max_tokens for non-Cursor inference.")
    if value and value.get("provider", "openai") not in ("openai", "anthropic", "xai", "google", "local", "custom", "openai-compatible"):
        raise ValueError("Provider must be openai, anthropic, xai, google, local, or custom.")
    if any(not isinstance(value[key], str) for key in ("base_url", "model", "api_key_env") if key in value):
        raise ValueError("Base URL, model, and API key environment name must be strings.")
    if "temperature" in value and type(value["temperature"]) not in (int, float):
        raise ValueError("Temperature must be a number.")
    if "max_tokens" in value and type(value["max_tokens"]) is not int:
        raise ValueError("max_tokens must be an integer.")
    config = read_app_runtime_config()
    provider = str(value.get("provider") or "").strip()
    if value:
        config["llm"] = value
    else:
        config.pop("llm", None)
    write_app_runtime_config(config)
    if provider and (api_key.strip() or clear_key):
        secrets = read_secret_config()
        api_keys = mapping(secrets.get("api_keys"))
        api_keys[provider] = {"api_key": api_key.strip()} if api_key.strip() else {}
        secrets["api_keys"] = api_keys
        write_secret_config(secrets)
    return api_keys_payload()


def memory_settings_payload(config: dict) -> dict:
    return {
        "memory_settings": normalize_memory_settings(mapping(config.get("memory"))),
        "memory_defaults": DEFAULT_MEMORY_SETTINGS,
    }


def save_memory_settings(value: object) -> dict:
    if not isinstance(value, dict):
        raise ValueError("Memory limits must be a JSON object.")
    memory = normalize_memory_settings(value)
    if memory.keys() != value.keys():
        raise ValueError("Memory limits must be non-negative integers for known settings.")
    config = read_workspace_config()
    if memory:
        config["memory"] = memory
    else:
        config.pop("memory", None)
    write_workspace_config(config)
    return memory_settings_payload(config)


INDEX_HTML = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Belong AI Prototype</title>
  <style>
    :root {
      color-scheme: dark;
      --bg: #0f1012;
      --panel: #18191d;
      --panel-2: #22242a;
      --text: #f1f2f4;
      --muted: #a8adb8;
      --line: #303440;
      --accent: #88b7ff;
      --accent-2: #d7e7ff;
      --danger: #ff8f8f;
      --shadow: rgba(0, 0, 0, .35);
    }
    body[data-theme="light"] {
      color-scheme: light;
      --bg: #f6f6f3;
      --panel: #ffffff;
      --panel-2: #eeeeea;
      --text: #171717;
      --muted: #62666f;
      --line: #d8d8d1;
      --accent: #255f9f;
      --accent-2: #e7f0fb;
      --danger: #9d2626;
      --shadow: rgba(0, 0, 0, .14);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: "Segoe UI", system-ui, sans-serif;
      background: var(--bg);
      color: var(--text);
    }
    button, input, textarea, select {
      font: inherit;
      color: inherit;
      background: var(--panel-2);
      border: 1px solid var(--line);
      border-radius: 8px;
    }
    button {
      cursor: pointer;
      padding: 8px 12px;
    }
    button.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
    body[data-theme="dark"] button.primary { color: #07111f; background: var(--accent-2); border-color: var(--accent-2); }
    button.danger { color: var(--danger); }
    button.ghost { background: transparent; }
    button:disabled, textarea:disabled { opacity: .55; cursor: not-allowed; }
    input, textarea {
      width: 100%;
      padding: 9px 10px;
    }
    textarea {
      min-height: 160px;
      resize: vertical;
      line-height: 1.45;
    }
    .app {
      height: 100vh;
      overflow: hidden;
    }
    main {
      display: flex;
      flex-direction: column;
      min-width: 0;
      height: 100vh;
    }
    h1, h2, h3 { margin: 0 0 10px; }
    h1 { font-size: 21px; }
    h2 { font-size: 18px; }
    h3 { font-size: 14px; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; }
    .small { color: var(--muted); font-size: 13px; line-height: 1.45; }
    .block {
      border: 1px solid var(--line);
      background: rgba(255,255,255,.02);
      border-radius: 12px;
      padding: 12px;
      margin: 14px 0;
    }
    .row { display: flex; gap: 8px; align-items: center; }
    .row > * { flex: 1; }
    .top-row { display: flex; justify-content: space-between; gap: 12px; align-items: start; }
    header .top-row {
      align-items: center;
      width: min(1120px, 100%);
      margin: 0 auto;
    }
    .header-actions {
      display: flex;
      gap: 8px;
      align-items: center;
      flex-wrap: wrap;
      justify-content: flex-end;
    }
    .list { display: grid; gap: 8px; margin-top: 10px; }
    .companion {
      text-align: left;
      width: 100%;
    }
    .companion-row {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      gap: 8px;
      align-items: stretch;
    }
    .companion-row.confirming {
      grid-template-columns: minmax(0, 1fr) auto auto;
      border: 1px solid var(--danger);
      border-radius: 12px;
      padding: 8px;
      background: rgba(255,143,143,.08);
    }
    .companion-row .danger {
      min-width: 96px;
      white-space: nowrap;
    }
    .delete-warning {
      grid-column: 1 / -1;
      color: var(--danger);
      font-size: 13px;
      line-height: 1.4;
    }
    .companion.active {
      border-color: var(--accent);
      background: var(--accent-2);
      color: #101114;
    }
    header {
      border-bottom: 1px solid var(--line);
      padding: 16px 20px;
      background: var(--panel);
    }
    .tabs {
      display: flex;
      gap: 8px;
      width: min(1120px, calc(100% - 40px));
      margin: 0 auto;
      padding: 8px 0 0;
      background: var(--panel);
      align-items: center;
    }
    .active-companion-bar {
      display: flex;
      justify-content: center;
      padding: 10px 20px 0;
      background: var(--panel);
      color: var(--text);
      font-size: 14px;
      font-weight: 600;
    }
    .active-companion-bar span {
      display: inline-block;
      width: min(1120px, 100%);
      border: 1px solid var(--line);
      border-radius: 999px;
      background: rgba(136,183,255,.09);
      padding: 6px 10px;
    }
    button[data-tab].active { border-color: var(--accent); }
    .tabs .spacer { flex: 1; }
    .pane { display: none; padding: 20px; flex: 1; min-height: 0; overflow: auto; }
    .pane.active { display: flex; flex-direction: column; }
    #chatPane.active {
      padding: 18px;
      background: var(--bg);
      overflow: hidden;
      align-items: center;
    }
    #chatPane .chat-meta,
    #chatPane .messages,
    #chatPane .token-usage,
    #chatPane .composer {
      width: min(920px, 100%);
    }
    #profilePane > .single-column,
    #settingsPane > .single-column,
    #apiKeysPane > .top-row,
    #apiKeysPane > .provider-card,
    #memoryPane > .top-row,
    #memoryPane > .block {
      width: min(1120px, 100%);
      margin-left: auto;
      margin-right: auto;
    }
    .start {
      justify-content: flex-start;
      align-items: center;
      padding: 28px;
    }
    .start-card {
      width: min(920px, 100%);
      border: 1px solid var(--line);
      background: var(--panel);
      border-radius: 18px;
      padding: 26px;
      box-shadow: 0 18px 44px var(--shadow);
    }
    .steps {
      display: grid;
      gap: 12px;
      margin: 18px 0;
    }
    .onboarding-steps {
      display: grid;
      gap: 10px;
      margin: 16px 0;
    }
    .onboarding-step {
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 12px;
      background: rgba(136,183,255,.05);
    }
    .onboarding-step strong {
      display: block;
      color: var(--text);
      margin-bottom: 4px;
    }
    .setup-flow {
      display: grid;
      gap: 14px;
      margin-top: 18px;
    }
    .step {
      border: 1px solid var(--line);
      background: rgba(255,255,255,.025);
      border-radius: 14px;
      padding: 14px;
    }
    .section-title {
      margin: 24px 0 10px;
      padding-top: 18px;
      border-top: 1px solid var(--line);
    }
    .section-title:first-of-type {
      margin-top: 18px;
      padding-top: 0;
      border-top: 0;
    }
    .two-column {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 14px;
    }
    .single-column {
      display: grid;
      gap: 14px;
    }
    .selected-companion {
      border: 1px solid var(--line);
      border-radius: 14px;
      padding: 14px;
      background: rgba(136,183,255,.06);
    }
    .selected-companion h3 {
      color: var(--text);
      text-transform: none;
      letter-spacing: 0;
      font-size: 16px;
    }
    .meta-pills {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-top: 10px;
    }
    .meta-pill {
      border: 1px solid var(--line);
      border-radius: 999px;
      padding: 5px 9px;
      color: var(--muted);
      font-size: 12px;
      background: rgba(255,255,255,.02);
    }
    .companion-actions {
      display: flex;
      gap: 8px;
      margin-top: 12px;
    }
    .choice-list {
      display: grid;
      gap: 8px;
      margin-top: 10px;
    }
    .messages {
      flex: 1 1 auto;
      overflow-y: auto;
      padding: 0 0 18px;
      display: flex;
      flex-direction: column;
      gap: 14px;
      min-height: 0;
      scroll-behavior: smooth;
    }
    .messages:empty::before {
      content: "No messages yet. Start the conversation below.";
      color: var(--muted);
      border: 1px dashed var(--line);
      border-radius: 14px;
      padding: 14px 16px;
      max-width: 520px;
    }
    .token-usage {
      flex: 0 0 auto;
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 10px;
      border: 1px solid var(--line);
      border-radius: 12px;
      background: var(--panel);
      padding: 10px 12px;
      margin-bottom: 10px;
      color: var(--muted);
      font-size: 13px;
    }
    .chat-meta {
      color: var(--muted);
      font-size: 13px;
      margin: 0 0 8px;
      min-height: 20px;
    }
    .round-trace {
      max-width: 850px;
      border: 1px solid var(--line);
      border-radius: 12px;
      background: rgba(136,183,255,.08);
      color: var(--muted);
      font-size: 12px;
      line-height: 1.45;
      padding: 9px 12px;
      align-self: flex-start;
    }
    .msg {
      max-width: 850px;
      padding: 14px 16px;
      border: 1px solid var(--line);
      border-radius: 14px;
      line-height: 1.55;
      white-space: normal;
    }
    .msg .label {
      color: var(--muted);
      font-size: 12px;
      letter-spacing: .08em;
      margin-bottom: 7px;
      text-transform: uppercase;
    }
    .msg p { margin: 0 0 .72em; }
    .msg p:last-child { margin-bottom: 0; }
    .msg blockquote {
      margin: .3em 0 .8em;
      padding: 8px 12px;
      border-left: 3px solid var(--accent);
      background: rgba(136,183,255,.08);
      color: var(--text);
      border-radius: 8px;
    }
    .msg blockquote p { margin: 0; }
    .msg.user { margin-left: auto; background: #171720; border-color: #2f3042; }
    body[data-theme="light"] .msg.user { background: #e9f1fb; }
    .msg.assistant { background: #121217; border-color: #25252b; }
    body[data-theme="light"] .msg.assistant { background: #fff; }
    .context-card {
      max-width: 850px;
      border: 1px solid var(--line);
      border-radius: 14px;
      padding: 10px 12px;
      background: rgba(255,255,255,.015);
      color: var(--muted);
      font-size: 12px;
      line-height: 1.45;
    }
    .context-card summary {
      cursor: pointer;
      color: var(--text);
      font-size: 12px;
      letter-spacing: .06em;
      text-transform: uppercase;
    }
    .context-card ul {
      margin: 8px 0 0;
      padding-left: 18px;
    }
    .context-card li { margin: 4px 0; }
    .chat-meta {
      flex: 0 0 auto;
      display: flex;
      align-items: center;
      gap: 12px;
      min-height: 22px;
      color: var(--muted);
      font-size: 13px;
      margin: 0 0 8px;
    }
    .chat-meta .chat-actions {
      margin-left: auto;
      display: flex;
      gap: 8px;
      align-items: center;
    }
    .replying {
      color: var(--accent-2);
    }
    body[data-theme="light"] .replying { color: var(--accent); }
    .composer {
      flex: 0 0 auto;
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      gap: 10px;
      padding-top: 8px;
      border-top: 1px solid var(--line);
      background: transparent;
    }
    .composer textarea { min-height: 54px; max-height: 180px; border-radius: 12px; padding: 12px; }
    .grid {
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
      gap: 14px;
    }
    .single-column {
      display: grid;
      gap: 14px;
      max-width: 900px;
    }
    .standalone-create {
      border-color: var(--accent);
      background: rgba(136,183,255,.07);
    }
    .model-row {
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
      gap: 10px;
      margin-top: 8px;
    }
    .model-picker,
    .provider-picker {
      display: block;
      width: 100%;
      grid-column: 1 / -1;
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 10px;
      background: rgba(136,183,255,.06);
    }
    .model-picker input,
    .model-picker select,
    .provider-picker select {
      display: block;
      width: 100%;
      min-height: 44px;
      margin-top: 6px;
      font-size: 16px;
      font-weight: 600;
    }
    .model-pick-row {
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(220px, 320px);
      gap: 8px;
      align-items: end;
    }
    .memory-item {
      border: 1px solid var(--line);
      border-radius: 10px;
      padding: 10px;
      background: rgba(255,255,255,.02);
      margin-bottom: 8px;
    }
    .file-browser {
      display: grid;
      grid-template-columns: minmax(220px, 340px) minmax(0, 1fr);
      gap: 14px;
      min-height: 520px;
    }
    .file-list {
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 10px;
      overflow: auto;
      background: rgba(255,255,255,.02);
    }
    .file-row {
      display: block;
      width: 100%;
      text-align: left;
      margin: 6px 0;
      overflow-wrap: anywhere;
    }
    .file-row.active { border-color: var(--accent); }
    .file-section {
      border: 1px solid var(--line);
      border-radius: 10px;
      padding: 8px;
      margin-bottom: 10px;
      background: rgba(255,255,255,.015);
    }
    body[data-theme="light"] .file-section { background: rgba(0,0,0,.015); }
    .file-section summary {
      cursor: pointer;
      list-style: none;
    }
    .file-section summary::-webkit-details-marker { display: none; }
    .file-section-title {
      color: var(--accent-2);
      font-size: 12px;
      letter-spacing: .08em;
      text-transform: uppercase;
    }
    body[data-theme="light"] .file-section-title { color: var(--accent); }
    .file-editor {
      display: flex;
      flex-direction: column;
      min-width: 0;
    }
    .file-actions {
      display: flex;
      gap: 8px;
      flex: 0 0 auto;
      white-space: nowrap;
    }
    .file-actions button {
      flex: 0 0 auto;
      white-space: nowrap;
    }
    .view-toggle {
      display: inline-flex;
      gap: 4px;
      border: 1px solid var(--line);
      border-radius: 10px;
      padding: 3px;
      background: rgba(255,255,255,.02);
    }
    .view-toggle button {
      border: 0;
      padding: 5px 9px;
      background: transparent;
    }
    .view-toggle button.active {
      background: var(--accent-2);
      color: #101114;
    }
    .file-editor textarea {
      flex: 1;
      min-height: 420px;
      font-family: Consolas, "Cascadia Mono", monospace;
      font-size: 13px;
    }
    .formatted-view {
      display: none;
      flex: 1;
      min-height: 420px;
      overflow: auto;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: var(--panel-2);
      padding: 12px;
      line-height: 1.45;
    }
    .formatted-card {
      border: 1px solid var(--line);
      border-radius: 10px;
      padding: 10px;
      margin: 0 0 10px;
      background: rgba(255,255,255,.025);
    }
    .formatted-card h4 {
      margin: 0 0 6px;
      font-size: 13px;
      color: var(--accent);
    }
    .formatted-view pre {
      white-space: pre-wrap;
      overflow-wrap: anywhere;
      margin: 0;
      font-family: Consolas, "Cascadia Mono", monospace;
      font-size: 13px;
    }
    .settings-tree {
      display: grid;
      gap: 8px;
    }
    .settings-node {
      border-left: 2px solid var(--line);
      padding-left: 10px;
      margin-left: 4px;
    }
    .settings-key {
      color: var(--accent);
      font-weight: 600;
    }
    .danger-zone {
      border: 1px solid rgba(157, 38, 38, .45);
      border-radius: 12px;
      border-color: rgba(157, 38, 38, .45);
      margin-top: 18px;
      padding: 12px;
    }
    .reset-all-btn.danger {
      margin-top: 10px;
      border-color: var(--danger);
      color: #fff;
      background: var(--danger);
      font-weight: 600;
    }
    body[data-theme="light"] .reset-all-btn.danger,
    body[data-theme="dark"] .reset-all-btn.danger {
      color: #1b0909;
      background: var(--danger);
      border-color: var(--danger);
    }
    body[data-theme="light"] .reset-all-btn.danger {
      color: #fff;
    }
    .provider-card {
      border: 1px solid var(--line);
      border-radius: 14px;
      padding: 14px;
      background: rgba(255,255,255,.025);
      max-width: 900px;
    }
    .provider-card input[type="checkbox"] { width: auto; }
    .provider-status {
      color: var(--muted);
      font-size: 13px;
      margin: 6px 0 12px;
    }
    .provider-status.ready { color: #80c990; }
    .provider-status.missing { color: var(--danger); }
    .status {
      min-height: 22px;
      color: var(--muted);
      font-size: 13px;
      padding-top: 8px;
    }
    @media (max-width: 900px) {
      .grid { grid-template-columns: 1fr; }
      .model-row { grid-template-columns: 1fr; }
      .model-pick-row { grid-template-columns: 1fr; }
      .file-browser { grid-template-columns: 1fr; }
      .steps { grid-template-columns: 1fr; }
      .two-column { grid-template-columns: 1fr; }
      .companion-actions { flex-direction: column; }
    }
  </style>
</head>
<body>
<div class="app">
  <main>
    <header>
      <div class="top-row">
        <div>
          <h1>Belong AI Prototype</h1>
        </div>
        <div class="header-actions">
          <button data-tab="startPane">Companion</button>
          <button data-tab="settingsPane">Settings</button>
          <button data-tab="apiKeysPane">API Key</button>
          <button id="themeBtn" class="ghost" title="Toggle light/dark">Theme</button>
        </div>
      </div>
    </header>
    <div class="active-companion-bar">
      <span id="currentTitle">Active Companion: none selected</span>
    </div>
    <nav class="tabs">
      <button data-tab="chatPane" class="active">Chat</button>
      <button data-tab="memoryPane">Memory</button>
      <button data-tab="profilePane">Profile</button>
      <span class="spacer"></span>
      <button id="wrapBtn" disabled>Wrap Session</button>
    </nav>

    <section id="startPane" class="pane start">
      <div class="start-card">
        <h2>Companion</h2>
        <p class="small">Create a new companion or choose an existing local companion.</p>
        <div id="emptyCompanionGuide" class="onboarding-steps">
          <div class="onboarding-step">
            <strong>1. Choose where local memory lives.</strong>
            <span class="small">Use the default folder or set another local folder before creating a companion.</span>
          </div>
          <div class="onboarding-step">
            <strong>2. Create a companion.</strong>
            <span class="small">The app copies the blank template and writes the chosen profile into the memory folder.</span>
          </div>
          <div class="onboarding-step">
            <strong>3. Configure a provider and chat.</strong>
            <span class="small">API keys stay in ignored local files. Wrap Session saves the episode summary and durable memories.</span>
          </div>
        </div>
        <div class="setup-flow">
          <div class="section-title">
            <h3>Choose Or Create</h3>
            <p class="small">The companion folder is the unit whose profile, context, sessions, and memory are loaded.</p>
          </div>
          <div class="single-column">
            <section id="firstRunFolderChoice" class="step">
              <h3>Memory Folder</h3>
              <p class="small">New companions are created under this local folder. Change it before creating a companion if you want memory outside the project folder or any synced folder.</p>
              <input id="startMemoryDirInput" placeholder="Path for Belong memory">
              <button id="startMemoryDirBtn" style="margin-top:8px">Use This Memory Folder</button>
            </section>
            <section id="startCompanionChoice" class="step">
              <h3>Choose Companion</h3>
              <p class="small">Existing local companions.</p>
              <div class="choice-list" id="companionList"></div>
            </section>
            <section class="step">
              <h3 id="createCompanionHeading">Create New Companion</h3>
              <input id="newName" placeholder="Companion name" value="Belong Companion">
              <textarea id="newDescription" placeholder="Optional note: what this companion is for" style="min-height:90px;margin-top:8px"></textarea>
              <button id="startNowBtn" class="primary" style="margin-top:8px">Create / Continue</button>
            </section>
          </div>
        </div>
      </div>
    </section>

    <section id="chatPane" class="pane active">
      <div id="messages" class="messages"></div>
      <div class="chat-meta">
        <span id="replyStatus">Ready.</span>
      </div>
      <div class="token-usage">
        <span id="contextSize">Prompt: not sent yet</span>
        <span id="sessionSize">Session: 0 messages</span>
        <button id="startNewSessionBtn" style="display:none">Start New Session</button>
      </div>
      <div class="composer">
        <textarea id="chatInput" placeholder="Choose or create a companion first..." disabled></textarea>
        <button id="sendBtn" class="primary">Send</button>
      </div>
    </section>

    <section id="profilePane" class="pane">
      <div class="single-column">
        <section class="block">
          <h3>Companion Profile</h3>
          <p class="small">The selected companion's name and short description.</p>
          <input id="profileName" placeholder="Companion name">
          <textarea id="profileDescription" placeholder="Description" style="margin-top:8px"></textarea>
          <button id="saveProfileBtn" style="margin-top:8px">Save Profile</button>
        </section>
      </div>
    </section>

    <section id="settingsPane" class="pane">
      <div class="single-column">
        <section class="block">
          <h3>User Settings</h3>
          <p class="small">The human name shown in chat bubbles. It applies to the workspace.</p>
          <input id="settingsUserName" placeholder="Your name">
          <button id="saveUserNameBtn" style="margin-top:8px">Save User Name</button>
        </section>
        <section class="block">
          <h3>Workspace Folders</h3>
          <p class="small">The browser app and IDE-native pack should point at the same memory and settings roots.</p>
          <div class="single-column">
            <div>
              <h3>Memory Folder</h3>
              <p class="small">Companions, sessions, embedded summaries, and semantic memory.</p>
              <input id="dataDirInput" placeholder="Path for shared Belong memory">
              <div class="row" style="margin-top:8px">
                <button id="saveDataDirBtn">Use Memory Folder</button>
                <button id="reloadBtn" class="ghost">Reload</button>
              </div>
            </div>
            <div>
              <h3>Settings Folder</h3>
              <p class="small">Shared workspace preferences and memory limits. The web API key is configured separately.</p>
              <input id="settingsDirInput" placeholder="Path for shared Belong settings">
              <button id="saveSettingsDirBtn" style="margin-top:8px">Use Settings Folder</button>
            </div>
          </div>
          <div id="dataDirStatus" class="status"></div>
        </section>
        <section class="block">
          <h3>Workspace Memory</h3>
          <p class="small">These limits apply to all companions in this workspace. Use 0 to skip a source. Blank keeps the default or an older saved limit.</p>
          <label class="small">Recall results
            <input data-memory-setting="recall_limit" type="number" min="0">
          </label>
          <label class="small">Recent summaries
            <input data-memory-setting="load_recent_summaries" type="number" min="0">
          </label>
          <label class="small">Recent episodes
            <input data-memory-setting="load_recent_episodes" type="number" min="0">
          </label>
          <button id="saveMemorySettingsBtn" style="margin-top:8px">Save Memory Limits</button>
        </section>
      </div>
    </section>

    <section id="apiKeysPane" class="pane">
      <div class="top-row">
        <div>
          <h2>API Key</h2>
          <p class="small">Pick a provider, inspect or edit the generated settings JSON, then paste a key or explicitly use an environment variable.</p>
        </div>
      </div>
      <section class="provider-card">
        <div class="top-row">
          <div>
            <h3>Provider</h3>
            <p class="small">Keys are saved in ignored local <code>.secrets.local.json</code>. Non-secret provider settings are saved in ignored <code>runtime_config.local.json</code>.</p>
          </div>
        </div>
        <label class="small provider-picker">Provider
          <select id="providerSelect"></select>
        </label>
        <div id="cursorKeyStatus" class="provider-status missing">Missing</div>
        <div id="cursorSdkStatus" class="provider-status missing">Cursor SDK missing</div>
        <div id="apiActionStatus" class="small"></div>
        <input id="cursorApiKey" type="password" autocomplete="off" spellcheck="false" placeholder="Paste API key; blank keeps current">
        <label class="small"><input id="useEnvKey" type="checkbox"> Use environment variable key for this provider</label>
        <label class="small">Environment variable name
          <input id="providerEnvName" spellcheck="false" placeholder="CURSOR_API_KEY">
        </label>
        <label class="small">Endpoint / bridge URL
          <input id="cursorBaseUrl" spellcheck="false" placeholder="http://127.0.0.1:8791/v1">
        </label>
        <div class="model-row">
          <label class="small model-picker">Active model <span class="small">(type the current model ID if it is not listed)</span>
            <div class="model-pick-row">
              <input id="activeModelInput" spellcheck="false" placeholder="Type a model id">
              <select id="modelSelect" title="Pick from preset model IDs"></select>
            </div>
          </label>
          <label class="small">Provider settings JSON
            <textarea id="cursorModelParams" spellcheck="false" style="min-height:160px"></textarea>
          </label>
        </div>
        <div class="view-toggle" aria-label="Provider settings view mode" style="margin-top:8px">
          <button id="apiRawViewBtn" class="active" type="button">Raw</button>
          <button id="apiFormattedViewBtn" type="button">Formatted</button>
        </div>
        <div id="apiFormattedView" class="formatted-view" style="min-height:120px;margin-top:8px"></div>
        <div class="row" style="margin-top:8px">
          <button id="saveCursorKeyBtn" class="primary">Save Provider Settings</button>
          <button id="installCursorSdkBtn">Install Cursor SDK into venv</button>
          <button id="clearCursorKeyBtn" class="danger">Clear Saved Key</button>
        </div>
        <textarea id="localLlmSettings" style="display:none"></textarea>
        <button id="saveLocalLlmBtn" style="display:none">Save Provider Settings</button>
      </section>
    </section>

    <section id="memoryPane" class="pane">
      <div class="top-row">
        <div>
          <h2>Memory</h2>
          <p class="small">Transparent companion files: context note, session episodes with embedded summaries, and semantic memory.</p>
        </div>
      </div>
      <section class="block">
        <h3>Memory File Explorer</h3>
        <p class="small">Open a file, edit names or sensitive details directly, then save. These are the files the prototype loads from.</p>
        <p class="small" id="memoryFileStatus">Choose a companion to see context, episodes, and semantic memory.</p>
        <div class="file-browser">
          <div class="file-list" id="memoryFileList"></div>
          <div class="file-editor">
            <div class="top-row">
              <div>
                <h3 id="memoryFileTitle">Choose a file</h3>
                <p class="small" id="memoryFilePath">Context, episodes, and semantic memory appear here.</p>
              </div>
              <div class="file-actions">
                <span class="view-toggle" aria-label="Memory file view mode">
                  <button id="rawMemoryViewBtn" class="active" type="button">Raw</button>
                  <button id="formattedMemoryViewBtn" type="button">Formatted</button>
                </span>
                <button id="saveMemoryFileBtn" class="primary">Save File</button>
                <button id="deleteMemoryFileBtn" class="danger">Delete File</button>
              </div>
            </div>
            <textarea id="memoryFileText" disabled placeholder="Choose a memory file to inspect or edit."></textarea>
            <div id="memoryFormattedView" class="formatted-view"></div>
          </div>
        </div>
      </section>
      <section class="block">
        <h3>Reset Memory</h3>
        <p class="small">Clears this companion's sessions, episode files, semantic memory, and living context note. Keeps the companion profile.</p>
        <button id="resetBtn" class="danger reset-all-btn">Clear All and Reset Memory</button>
      </section>
    </section>
  </main>
</div>

<script>
const state = {
  companionId: null,
  sessionId: null,
  sessionClosed: false,
  companions: [],
  companionRoot: '',
  lastRoundTraceText: '',
  memoryFilePath: null,
  memoryFileContent: '',
  memoryViewMode: 'raw',
  apiViewMode: 'raw',
  providerPresets: [],
  apiPayload: null,
  memorySections: [],
  userName: 'User',
  pendingDeleteCompanionId: null
};

const $ = (id) => document.getElementById(id);

function status(text) {
  $('dataDirStatus').textContent = text || '';
}

function flashSaved(button) {
  if (!button) return;
  const previous = button.textContent;
  button.textContent = 'Saved.';
  setTimeout(() => { button.textContent = previous; }, 1400);
}

async function api(path, options = {}) {
  const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) };
  const response = await fetch(path, { ...options, headers });
  const text = await response.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = { error: text }; }
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

function setTab(id) {
  document.body.dataset.pane = id;
  document.querySelectorAll('button[data-tab]').forEach(btn => btn.classList.toggle('active', btn.dataset.tab === id));
  document.querySelectorAll('.pane').forEach(pane => pane.classList.toggle('active', pane.id === id));
  if (id === 'chatPane') scrollMessagesToBottom();
  if (id === 'memoryPane' && state.companionId) refreshMemoryFileList();
}

function setTheme(theme) {
  document.body.dataset.theme = theme;
  localStorage.setItem('belongTheme', theme);
  $('themeBtn').textContent = theme === 'light' ? 'Dark' : 'Light';
}

function updateCompanionControls() {
  const hasCompanion = Boolean(state.companionId);
  $('chatInput').disabled = !hasCompanion || state.sessionClosed;
  $('chatInput').placeholder = state.sessionClosed
    ? 'Session wrapped. Start a new session to continue...'
    : (hasCompanion ? 'Talk to the companion...' : 'Choose or create a companion first...');
  $('sendBtn').disabled = !hasCompanion || state.sessionClosed;
  $('wrapBtn').disabled = !hasCompanion || !state.sessionId || state.sessionClosed;
  $('startNewSessionBtn').style.display = state.sessionClosed ? 'inline-flex' : 'none';
}

function renderCompanions() {
  const lists = [$('companionList')].filter(Boolean);
  for (const list of lists) list.innerHTML = '';
  $('startCompanionChoice').style.display = 'block';
  $('emptyCompanionGuide').style.display = state.companions.length ? 'none' : 'grid';
  $('firstRunFolderChoice').style.display = state.companions.length ? 'none' : 'block';
  $('createCompanionHeading').textContent = 'Create New Companion';
  if (!state.companions.length) {
    for (const list of lists) list.innerHTML = '<p class="small">No companions yet.</p>';
    return;
  }
  for (const item of state.companions) {
    for (const list of lists) {
      const confirming = state.pendingDeleteCompanionId === item.id;
      const row = document.createElement('div');
      row.className = 'companion-row' + (confirming ? ' confirming' : '');

      const btn = document.createElement('button');
      btn.className = 'companion' + (item.id === state.companionId ? ' active' : '');
      btn.innerHTML = `<strong>${escapeHtml(item.name || item.id)}</strong><br><span class="small">${escapeHtml(item.id)}</span>`;
      btn.onclick = () => selectCompanion(item.id);

      const deleteBtn = document.createElement('button');
      deleteBtn.className = 'danger';
      deleteBtn.textContent = confirming ? 'Confirm Delete' : 'Delete';
      deleteBtn.title = `Delete ${item.name || item.id}`;
      deleteBtn.onclick = () => deleteCompanionFromList(item);

      row.appendChild(btn);
      row.appendChild(deleteBtn);
      if (confirming) {
        const cancelBtn = document.createElement('button');
        cancelBtn.textContent = 'Cancel';
        cancelBtn.onclick = cancelPendingCompanionDelete;
        const warning = document.createElement('div');
        warning.className = 'delete-warning';
        warning.textContent = `This will delete the whole "${item.name || item.id}" companion folder: profile, context, episodes, semantic memory, and all local memory files.`;
        row.appendChild(cancelBtn);
        row.appendChild(warning);
      }
      list.appendChild(row);
    }
  }
}

function cancelPendingCompanionDelete() {
  state.pendingDeleteCompanionId = null;
  renderCompanions();
}

async function deleteCompanionFromList(item) {
  if (!item || !item.id) return;
  if (state.pendingDeleteCompanionId !== item.id) {
    state.pendingDeleteCompanionId = item.id;
    renderCompanions();
    return;
  }
  const label = item.name || item.id;
  if (!confirm(`Really delete companion "${label}"? This removes the whole companion folder, including profile, context, episodes, semantic memory, and all local memory files. This cannot be undone.`)) {
    state.pendingDeleteCompanionId = null;
    renderCompanions();
    return;
  }
  try {
    const data = await api(`/api/companions/${encodeURIComponent(item.id)}`, { method: 'DELETE' });
    if (!data.removed) throw new Error('The companion folder still exists after delete.');
  } catch (error) {
    alert(`Delete failed: ${error.message}`);
    state.pendingDeleteCompanionId = null;
    renderCompanions();
    return;
  }
  if (state.companionId === item.id) {
    state.companionId = null;
    state.sessionId = null;
    state.sessionClosed = false;
    state.memoryFilePath = null;
    $('messages').innerHTML = '';
    $('currentTitle').textContent = 'Active Companion: none selected';
    $('profileName').value = '';
    $('profileDescription').value = '';
    $('memoryFileTitle').textContent = 'Choose a file';
    $('memoryFilePath').textContent = 'Context, episodes, and semantic memory appear here.';
    $('memoryFileText').value = '';
    $('memoryFileText').disabled = true;
    $('memoryFormattedView').innerHTML = '';
  }
  state.pendingDeleteCompanionId = null;
  await loadCompanions();
  updateCompanionControls();
  status(`Deleted "${label}".`);
}

async function loadStatus() {
  const data = await api('/api/status');
  $('dataDirInput').value = data.data_dir || '';
  $('startMemoryDirInput').value = data.data_dir || '';
  $('settingsDirInput').value = data.settings_dir || '';
  state.userName = data.user_name || 'User';
  $('settingsUserName').value = data.user_name || '';
  renderMemorySettings(data);
  status('Memory: ' + data.data_dir + ' · Settings: ' + data.settings_dir);
}

function renderMemorySettings(data) {
  for (const input of document.querySelectorAll('[data-memory-setting]')) {
    const key = input.dataset.memorySetting;
    input.value = data.memory_settings?.[key] ?? '';
    input.placeholder = data.memory_defaults?.[key] ?? '';
  }
}

function renderApiKeys(data) {
  state.apiPayload = data;
  state.providerPresets = data.provider_presets || [];
  renderProviderSelect(data.active_provider || 'cursor');
  updateProviderFields();
}

function renderProviderSelect(activeProvider) {
  const select = $('providerSelect');
  const existing = Array.from(select.options).map(option => option.value).join('|');
  const next = state.providerPresets.map(item => item.id).join('|');
  if (existing !== next) {
    select.innerHTML = '';
    for (const preset of state.providerPresets) {
      const option = document.createElement('option');
      option.value = preset.id;
      option.textContent = preset.label || preset.id;
      select.appendChild(option);
    }
  }
  select.value = activeProvider;
}

function currentProviderPreset() {
  return state.providerPresets.find(item => item.id === $('providerSelect').value) || state.providerPresets[0] || {};
}

function providerSettingsFromPayload(provider) {
  const data = state.apiPayload || {};
  const preset = currentProviderPreset();
  if (provider === 'cursor') {
    const cursor = (data.providers || []).find(item => item.id === 'cursor') || {};
    return {
      provider: 'cursor',
      enabled: Boolean(cursor.enabled),
      base_url: cursor.base_url || preset.settings?.base_url || 'http://127.0.0.1:8791/v1',
      active_model: cursor.active_model || preset.settings?.active_model || 'gpt-5.5',
      models: cursor.models || preset.models || []
    };
  }
  return Object.keys(data.llm || {}).length ? data.llm : (preset.settings || {});
}

function updateProviderFields() {
  const data = state.apiPayload || {};
  const preset = currentProviderPreset();
  const provider = preset.id || 'cursor';
  const keys = data.provider_keys || {};
  const keyStatus = keys[provider] || {};
  const settings = providerSettingsFromPayload(provider);
  const models = provider === 'cursor' ? (settings.models || preset.models || []) : (preset.models || []);
  const activeModel = settings.active_model || settings.model || models[0]?.id || '';
  $('modelSelect').innerHTML = '';
  const customOption = document.createElement('option');
  customOption.value = '';
  customOption.textContent = 'Pick a preset model...';
  $('modelSelect').appendChild(customOption);
  for (const model of models) {
    const option = document.createElement('option');
    option.value = model.id;
    option.textContent = model.label ? `${model.label} (${model.id})` : model.id;
    $('modelSelect').appendChild(option);
  }
  $('activeModelInput').value = activeModel;
  $('modelSelect').value = models.some(model => model.id === activeModel) ? activeModel : '';
  $('cursorBaseUrl').value = settings.base_url || '';
  $('cursorModelParams').value = JSON.stringify(settings, null, 2);
  $('useEnvKey').checked = keyStatus.source === 'environment';
  $('providerEnvName').value = settings.api_key_env || keyStatus.env || preset.env || '';
  $('cursorApiKey').placeholder = keyStatus.env ? `Paste API key; blank keeps current (${keyStatus.env})` : 'Paste API key; blank keeps current';
  let label = 'Missing';
  if (keyStatus.key_present && keyStatus.source === 'saved') {
    label = `Saved ${keyStatus.masked || ''}`.trim();
  } else if (keyStatus.key_present && keyStatus.source === 'environment') {
    label = `Using environment ${keyStatus.env || ''} ${keyStatus.masked || ''}`.trim();
  }
  $('cursorKeyStatus').textContent = label;
  $('cursorKeyStatus').classList.toggle('ready', Boolean(keyStatus.key_present));
  $('cursorKeyStatus').classList.toggle('missing', !keyStatus.key_present);
  $('installCursorSdkBtn').style.display = provider === 'cursor' ? '' : 'none';
  const cursor = (data.providers || []).find(item => item.id === 'cursor') || {};
  const sdk = cursor.sdk || {};
  const sdkLabel = sdk.installed
    ? `Cursor SDK installed: ${sdk.package || 'cursor-sdk'} ${sdk.version || ''}`.trim()
    : `Cursor SDK missing: ${sdk.requirement || 'cursor-sdk>=1.7.0'}`;
  $('cursorSdkStatus').textContent = sdkLabel;
  $('cursorSdkStatus').style.display = provider === 'cursor' ? '' : 'none';
  $('cursorSdkStatus').classList.toggle('ready', Boolean(sdk.installed));
  $('cursorSdkStatus').classList.toggle('missing', !sdk.installed);
  renderApiFormattedView();
}

function updateActiveModelSetting(value) {
  try {
    const settings = JSON.parse($('cursorModelParams').value || '{}');
    if (settings.provider === 'cursor') settings.active_model = value;
    else settings.model = value;
    $('cursorModelParams').value = JSON.stringify(settings, null, 2);
    const preset = currentProviderPreset();
    const models = settings.provider === 'cursor' ? (settings.models || preset.models || []) : (preset.models || []);
    $('modelSelect').value = models.some(model => model.id === value) ? value : '';
    renderApiFormattedView();
  } catch {}
}

async function loadApiKeys() {
  const data = await api('/api/api-keys');
  renderApiKeys(data);
  $('localLlmSettings').value = JSON.stringify(data.llm || {}, null, 2);
}

function setApiViewMode(mode) {
  state.apiViewMode = mode;
  const raw = mode === 'raw';
  $('apiRawViewBtn').classList.toggle('active', raw);
  $('apiFormattedViewBtn').classList.toggle('active', !raw);
  $('cursorModelParams').style.display = raw ? '' : 'none';
  $('apiFormattedView').style.display = raw ? 'none' : 'block';
  if (!raw) renderApiFormattedView();
}

function renderApiFormattedView() {
  if (state.apiViewMode === 'raw') return;
  let settings = {};
  try { settings = JSON.parse($('cursorModelParams').value || '{}'); } catch { settings = {}; }
  const preset = currentProviderPreset();
  $('apiFormattedView').innerHTML = `
    <div class="formatted-card">
      <h4>${escapeHtml(preset.label || settings.provider || 'Provider')}</h4>
      <p><strong>Provider:</strong> ${escapeHtml(settings.provider || preset.id || '')}</p>
      <p><strong>Model:</strong> ${escapeHtml(settings.model || settings.active_model || '')}</p>
      <p><strong>Endpoint:</strong> ${escapeHtml(settings.base_url || '')}</p>
      <p><strong>Environment key:</strong> ${escapeHtml(settings.api_key_env || preset.env || '')}</p>
      <p class="small">Model IDs change by provider. Use the examples only as hints and type the current model ID if needed.</p>
    </div>
    <div class="formatted-card">
      <h4>Full Settings</h4>
      ${renderSettingsTree(settings)}
    </div>
  `;
}

function renderSettingsTree(value) {
  if (Array.isArray(value)) {
    if (!value.length) return '<span class="small">[]</span>';
    return `<div class="settings-tree">${value.map((item, index) => `
      <div class="settings-node"><span class="settings-key">${index}</span>: ${renderSettingsTree(item)}</div>
    `).join('')}</div>`;
  }
  if (value && typeof value === 'object') {
    const entries = Object.entries(value);
    if (!entries.length) return '<span class="small">{}</span>';
    return `<div class="settings-tree">${entries.map(([key, item]) => `
      <div class="settings-node"><span class="settings-key">${escapeHtml(key)}</span>: ${renderSettingsTree(item)}</div>
    `).join('')}</div>`;
  }
  return `<code>${escapeHtml(String(value))}</code>`;
}

async function loadCompanions() {
  const data = await api('/api/companions');
  state.companions = data.companions || [];
  if (state.companionId && !state.companions.some(item => item.id === state.companionId)) {
    state.companionId = null;
  }
  renderCompanions();
  if (!state.companionId && state.companions.length === 1) {
    await selectCompanion(state.companions[0].id, { stayOnStart: true });
  }
}

async function selectCompanion(id, options = {}) {
  state.pendingDeleteCompanionId = null;
  state.companionId = id;
  state.sessionId = null;
  state.sessionClosed = false;
  renderCompanions();
  const data = await api(`/api/companions/${encodeURIComponent(id)}`);
  state.companionRoot = data.root || '';
  state.memorySections = data.memory_files || [];
  $('currentTitle').textContent = `Active Companion: ${data.profile.name || id}`;
  $('profileName').value = data.profile.name || '';
  $('profileDescription').value = data.profile.description || '';
  renderMemoryFiles(state.memorySections);
  renderMemory(data.memories || []);
  $('messages').innerHTML = '';
  state.lastRoundTraceText = '';
  $('replyStatus').textContent = 'Ready.';
  updateTokenUsage();
  updateCompanionControls();
  if (!options.stayOnStart) setTab('chatPane');
}

function applyProfileUpdate(profile) {
  if (!profile || profile.id !== state.companionId) return;
  const existing = state.companions.find(item => item.id === profile.id);
  if (existing) {
    existing.name = profile.name;
    existing.description = profile.description;
  }
  $('currentTitle').textContent = `Active Companion: ${profile.name || profile.id}`;
  $('profileName').value = profile.name || '';
  $('profileDescription').value = profile.description || '';
  renderCompanions();
}

function roundTraceText(trace) {
  const files = trace.files || [];
  const recall = trace.recall || {};
  const recallText = recall.searched
    ? `${recall.hits || 0} recall hit${recall.hits === 1 ? '' : 's'}`
    : 'recall skipped';
  const loaded = files.map(file => file.path || '').filter(Boolean);
  const shown = loaded.slice(0, 3).join(', ');
  const suffix = loaded.length > 3 ? `, +${loaded.length - 3} more` : '';
  return `Round: ${files.length} file${files.length === 1 ? '' : 's'} checked${shown ? ` (${shown}${suffix})` : ''}; ${recallText}.`;
}

function addRoundTrace(trace) {
  if (!trace) return;
  const text = roundTraceText(trace);
  if (!text || text === state.lastRoundTraceText) return;
  state.lastRoundTraceText = text;
  const div = document.createElement('div');
  div.className = 'round-trace';
  div.textContent = text;
  $('messages').appendChild(div);
  scrollMessagesToBottom();
}

function renderMemory(items) {
  const list = $('memoryList');
  if (!list) return;
  list.innerHTML = '';
  if (!items.length) {
    list.innerHTML = '<p class="small">No semantic memories yet.</p>';
    return;
  }
  for (const item of items) {
    const div = document.createElement('div');
    div.className = 'memory-item';
    div.innerHTML = `
      <div>${escapeHtml(item.text || '')}</div>
      <div class="small">${escapeHtml(item.created_at || '')}</div>
      <button class="danger" data-id="${escapeHtml(item.id || '')}">Delete</button>
    `;
    div.querySelector('button').onclick = async () => {
      if (!confirm('Delete this memory?')) return;
      await api(`/api/companions/${encodeURIComponent(state.companionId)}/memories/${encodeURIComponent(item.id)}`, { method: 'DELETE' });
      await refreshCurrent();
    };
    list.appendChild(div);
  }
}

function renderMemoryFiles(sections) {
  const list = $('memoryFileList');
  list.innerHTML = '';
  state.memorySections = sections || [];
  const episodeSection = state.memorySections.find(section => section.label === 'Episodes');
  const episodeCount = (episodeSection?.files || []).length;
  if (!state.companionId) {
    $('memoryFileStatus').textContent = 'Choose a companion to see context, episodes, and semantic memory.';
    list.innerHTML = '<p class="small">Choose a companion first.</p>';
    return;
  }
  $('memoryFileStatus').textContent = `Showing ${episodeCount} episode file${episodeCount === 1 ? '' : 's'} for ${companionLabel()}.`;
  if (!sections.length) {
    list.innerHTML = '<p class="small">No memory files yet.</p>';
    return;
  }
  for (const section of sections) {
    const wrapper = document.createElement('details');
    wrapper.className = 'file-section';
    wrapper.open = true;
    const title = document.createElement('summary');
    title.className = 'file-section-title';
    title.textContent = `${section.label || 'Files'} (${(section.files || []).length})`;
    wrapper.appendChild(title);
    if (!(section.files || []).length) {
      const empty = document.createElement('p');
      empty.className = 'small';
      empty.textContent = 'No files yet.';
      wrapper.appendChild(empty);
      list.appendChild(wrapper);
      continue;
    }
    for (const file of section.files || []) {
      const btn = document.createElement('button');
      btn.className = 'file-row' + (file.path === state.memoryFilePath ? ' active' : '');
      btn.innerHTML = `${escapeHtml(file.name || file.path)}<br><span class="small">${escapeHtml(file.path || '')}${file.size != null ? ' · ' + file.size + ' bytes' : ''}</span>`;
      btn.onclick = () => openMemoryFile(file.path);
      wrapper.appendChild(btn);
    }
    list.appendChild(wrapper);
  }
}

async function openMemoryFile(path) {
  if (!requireCompanion()) return;
  const data = await api(`/api/companions/${encodeURIComponent(state.companionId)}/file?path=${encodeURIComponent(path)}`);
  state.memoryFilePath = data.path;
  state.memoryFileContent = data.content || '';
  $('memoryFileTitle').textContent = data.name || data.path;
  $('memoryFilePath').textContent = data.path || '';
  $('memoryFileText').value = state.memoryFileContent;
  $('memoryFileText').disabled = false;
  setMemoryViewMode(state.memoryViewMode);
  await refreshMemoryFileList();
}

function setMemoryViewMode(mode) {
  state.memoryViewMode = mode;
  const raw = mode === 'raw';
  $('rawMemoryViewBtn').classList.toggle('active', raw);
  $('formattedMemoryViewBtn').classList.toggle('active', !raw);
  $('memoryFileText').style.display = raw ? '' : 'none';
  $('memoryFormattedView').style.display = raw ? 'none' : 'block';
  $('saveMemoryFileBtn').disabled = !state.memoryFilePath || !raw;
  if (!raw) $('memoryFormattedView').innerHTML = formatMemoryFile(state.memoryFilePath, $('memoryFileText').value);
}

function formatMemoryFile(path, content) {
  const text = String(content || '').trim();
  if (!state.memoryFilePath) return '<p class="small">Choose a memory file to inspect.</p>';
  if (!text) return '<p class="small">This file is empty.</p>';
  try {
    if (path === 'memory/semantic.jsonl') return formatSemanticJsonl(text);
    const data = JSON.parse(text);
    if (path === 'profile.json') return formatProfile(data);
    if (path.startsWith('sessions/')) return formatEpisode(data);
    return `<pre>${escapeHtml(JSON.stringify(data, null, 2))}</pre>`;
  } catch {
    return `<div class="formatted-card">${renderMessageText(text)}</div>`;
  }
}

function formatProfile(data) {
  return `
    <div class="formatted-card">
      <h4>${escapeHtml(data.name || data.id || 'Companion')}</h4>
      <p><strong>ID:</strong> ${escapeHtml(data.id || '')}</p>
      <p><strong>Description:</strong> ${escapeHtml(data.description || '')}</p>
      <p class="small">Created: ${escapeHtml(data.created_at || '')}</p>
    </div>
  `;
}

function formatEpisode(data) {
  const meta = data.meta || {};
  const messages = Array.isArray(data.messages) ? data.messages : [];
  const summary = data.summary ? `
    <div class="formatted-card">
      <h4>Summary</h4>
      ${renderMessageText(data.summary)}
    </div>` : '';
  const transcript = messages.map((message, index) => `
    <div class="formatted-card">
      <h4>${index + 1}. ${escapeHtml(message.role || 'message')}</h4>
      ${renderMessageText(message.content || '')}
      <p class="small">${escapeHtml(message.created_at || '')}</p>
    </div>
  `).join('');
  return `
    <div class="formatted-card">
      <h4>${escapeHtml(meta.title || meta.id || 'Episode')}</h4>
      <p class="small">Created: ${escapeHtml(meta.created_at || '')} · Updated: ${escapeHtml(meta.updated_at || '')}</p>
    </div>
    ${summary}
    ${transcript || '<p class="small">No messages in this episode.</p>'}
  `;
}

function formatSemanticJsonl(text) {
  const rows = text.split(/\n+/).filter(Boolean).map((line) => {
    try { return JSON.parse(line); } catch { return { text: line }; }
  });
  if (!rows.length) return '<p class="small">No semantic memories yet.</p>';
  return rows.map((row, index) => `
    <div class="formatted-card">
      <h4>${index + 1}. Semantic Memory</h4>
      ${renderMessageText(row.text || '')}
      <p class="small">Keywords: ${escapeHtml((row.keywords || []).join(', '))}</p>
      <p class="small">Source: ${escapeHtml(row.source?.path || row.source?.session_id || '')}</p>
    </div>
  `).join('');
}

async function refreshMemoryFileList() {
  if (!state.companionId) return;
  const data = await api(`/api/companions/${encodeURIComponent(state.companionId)}/files`);
  state.memorySections = data.sections || [];
  renderMemoryFiles(state.memorySections);
}

async function refreshCurrent() {
  if (!state.companionId) return;
  const activePane = document.querySelector('.pane.active')?.id;
  await selectCompanion(state.companionId, { stayOnStart: true });
  if (activePane) setTab(activePane);
}

function addMessage(role, text) {
  const div = document.createElement('div');
  div.className = 'msg ' + (role === 'user' ? 'user' : 'assistant');
  div.innerHTML = `<div class="label">${role === 'user' ? userLabel() : companionLabel()}</div><div class="chat-body">${renderMessageText(text)}</div>`;
  $('messages').appendChild(div);
  scrollMessagesToBottom();
}

function updateTokenUsage(data = null) {
  if (data && (data.context_tokens_estimate != null || data.context_chars != null)) {
    $('contextSize').textContent = `Prompt: ~${data.context_tokens_estimate || 0} tokens · ${data.context_chars || 0} chars`;
  } else if (!data) {
    $('contextSize').textContent = 'Prompt: not sent yet';
  }
  const count = (data && data.message_count) || $('messages').children.length || 0;
  $('sessionSize').textContent = `Session: ${count} message${count === 1 ? '' : 's'}`;
}

function scrollMessagesToBottom() {
  const messages = $('messages');
  if (!messages) return;
  const scroll = () => messages.scrollTo({ top: messages.scrollHeight, behavior: 'smooth' });
  scroll();
  requestAnimationFrame(scroll);
  setTimeout(scroll, 60);
}

function userLabel() {
  return state.userName || 'User';
}

function companionLabel() {
  const current = state.companions.find(item => item.id === state.companionId);
  return current?.name || 'Companion';
}

function renderMessageText(text) {
  const blocks = String(text || '').split(/\n{2,}/).filter(block => block.trim());
  if (!blocks.length) return '<p></p>';
  return blocks.map(block => {
    const lines = block.split(/\n/);
    if (lines.every(line => line.trim().startsWith('>'))) {
      const quote = lines.map(line => line.trim().replace(/^>\s?/, '')).join('\n');
      return `<blockquote>${renderMessageText(quote)}</blockquote>`;
    }
    return `<p>${renderInlineMarkdown(block).replace(/\n/g, '<br>')}</p>`;
  }).join('');
}

function renderInlineMarkdown(text) {
  return escapeHtml(text)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
}

async function createBlank(name = 'Belong Companion', description = '') {
  state.pendingDeleteCompanionId = null;
  const data = await api('/api/companions', {
    method: 'POST',
    body: JSON.stringify({ name, description })
  });
  await loadCompanions();
  await selectCompanion(data.profile.id);
}

function requireCompanion() {
  if (!state.companionId) {
    alert('Choose or create a companion first.');
    return false;
  }
  return true;
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

document.querySelectorAll('button[data-tab]').forEach(btn => btn.onclick = () => setTab(btn.dataset.tab));

$('themeBtn').onclick = () => setTheme(document.body.dataset.theme === 'light' ? 'dark' : 'light');

$('saveDataDirBtn').onclick = async () => {
  await api('/api/data-dir', { method: 'POST', body: JSON.stringify({ path: $('dataDirInput').value }) });
  await loadStatus();
  await loadCompanions();
  status('Saved.');
  flashSaved($('saveDataDirBtn'));
};

$('startMemoryDirBtn').onclick = async () => {
  await api('/api/data-dir', { method: 'POST', body: JSON.stringify({ path: $('startMemoryDirInput').value }) });
  await loadStatus();
  await loadCompanions();
  status('Saved.');
  flashSaved($('startMemoryDirBtn'));
};

$('saveSettingsDirBtn').onclick = async () => {
  await api('/api/settings-dir', { method: 'POST', body: JSON.stringify({ path: $('settingsDirInput').value }) });
  await loadStatus();
  await loadApiKeys();
  status('Saved.');
  flashSaved($('saveSettingsDirBtn'));
};

$('reloadBtn').onclick = async () => {
  await loadStatus();
  await loadCompanions();
  if (state.companionId) await selectCompanion(state.companionId);
};

$('rawMemoryViewBtn').onclick = () => setMemoryViewMode('raw');
$('formattedMemoryViewBtn').onclick = () => setMemoryViewMode('formatted');
$('apiRawViewBtn').onclick = () => setApiViewMode('raw');
$('apiFormattedViewBtn').onclick = () => setApiViewMode('formatted');
$('providerSelect').onchange = () => {
  const preset = currentProviderPreset();
  $('cursorModelParams').value = JSON.stringify(preset.settings || {}, null, 2);
  updateProviderFields();
};
$('activeModelInput').onchange = () => {
  updateActiveModelSetting($('activeModelInput').value);
};
$('modelSelect').onchange = () => {
  const value = $('modelSelect').value;
  if (!value) return;
  $('activeModelInput').value = value;
  updateActiveModelSetting(value);
};
$('providerEnvName').onchange = () => {
  try {
    const settings = JSON.parse($('cursorModelParams').value || '{}');
    settings.api_key_env = $('providerEnvName').value;
    $('cursorModelParams').value = JSON.stringify(settings, null, 2);
    renderApiFormattedView();
  } catch {}
};
$('cursorBaseUrl').onchange = () => {
  try {
    const settings = JSON.parse($('cursorModelParams').value || '{}');
    settings.base_url = $('cursorBaseUrl').value;
    $('cursorModelParams').value = JSON.stringify(settings, null, 2);
    renderApiFormattedView();
  } catch {}
};

$('startNowBtn').onclick = async () => {
  await createBlank(
    $('newName').value || 'Belong Companion',
    $('newDescription').value
  );
};

$('saveUserNameBtn').onclick = async () => {
  await saveUserSettings($('settingsUserName').value);
  await loadStatus();
  status('Saved.');
  flashSaved($('saveUserNameBtn'));
};

async function saveUserSettings(value = $('settingsUserName').value) {
  const data = await api('/api/user-settings', {
    method: 'POST',
    body: JSON.stringify({ user_name: value })
  });
  state.userName = data.user_name || 'User';
  $('settingsUserName').value = data.user_name || '';
}

$('saveProfileBtn').onclick = async () => {
  if (!requireCompanion()) return;
  await api(`/api/companions/${encodeURIComponent(state.companionId)}/profile`, {
    method: 'PUT',
    body: JSON.stringify({ name: $('profileName').value, description: $('profileDescription').value })
  });
  await loadCompanions();
  await refreshCurrent();
  status('Saved.');
  flashSaved($('saveProfileBtn'));
};

$('saveMemorySettingsBtn').onclick = async () => {
  const memory = {};
  for (const input of document.querySelectorAll('[data-memory-setting]')) {
    if (!input.reportValidity()) return;
    if (input.value !== '') memory[input.dataset.memorySetting] = input.valueAsNumber;
  }
  const data = await api('/api/memory-settings', {
    method: 'PUT',
    body: JSON.stringify({ memory })
  });
  renderMemorySettings(data);
  status('Saved.');
  flashSaved($('saveMemorySettingsBtn'));
};

$('saveLocalLlmBtn').onclick = async () => {
  let llm;
  try { llm = JSON.parse($('localLlmSettings').value); } catch (error) { alert('Fallback settings JSON is invalid.'); return; }
  const data = await api('/api/llm-settings', {
    method: 'PUT',
    body: JSON.stringify({ llm })
  });
  renderApiKeys(data);
  $('localLlmSettings').value = JSON.stringify(data.llm || {}, null, 2);
  $('apiActionStatus').textContent = 'Saved.';
  flashSaved($('saveLocalLlmBtn'));
};

$('saveCursorKeyBtn').onclick = async () => {
  let settings;
  try { settings = JSON.parse($('cursorModelParams').value); } catch (error) { alert('Provider settings JSON is invalid.'); return; }
  const provider = $('providerSelect').value;
  if (provider === 'cursor') settings.active_model = $('activeModelInput').value || settings.active_model;
  else settings.model = $('activeModelInput').value || settings.model;
  let data;
  if (provider === 'cursor') {
    data = await api('/api/api-keys/cursor', {
      method: 'PUT',
      body: JSON.stringify({
        enabled: true,
        api_key: $('useEnvKey').checked ? '' : $('cursorApiKey').value,
        clear: $('useEnvKey').checked,
        api_key_env: $('providerEnvName').value,
        base_url: settings.base_url || $('cursorBaseUrl').value,
        active_model: settings.active_model || $('activeModelInput').value,
        models: settings.models || []
      })
    });
  } else {
    if ($('useEnvKey').checked && $('providerEnvName').value) {
      settings.api_key_env = $('providerEnvName').value;
    }
    data = await api('/api/llm-settings', {
      method: 'PUT',
      body: JSON.stringify({
        llm: settings,
        api_key: $('useEnvKey').checked ? '' : $('cursorApiKey').value,
        clear_key: $('useEnvKey').checked
      })
    });
  }
  $('cursorApiKey').value = '';
  renderApiKeys(data);
  $('apiActionStatus').textContent = 'Saved.';
  flashSaved($('saveCursorKeyBtn'));
};

$('installCursorSdkBtn').onclick = async () => {
  $('installCursorSdkBtn').disabled = true;
  $('apiActionStatus').textContent = 'Installing Cursor SDK into the prototype venv...';
  try {
    const data = await api('/api/api-keys/cursor/install-sdk', { method: 'POST', body: JSON.stringify({}) });
    renderApiKeys(data);
    $('apiActionStatus').textContent = 'Cursor SDK installed into the prototype venv.';
  } finally {
    $('installCursorSdkBtn').disabled = false;
  }
};

$('clearCursorKeyBtn').onclick = async () => {
  if (!confirm('Clear the saved API key for this provider from this machine?')) return;
  const provider = $('providerSelect').value;
  let data;
  if (provider === 'cursor') {
    data = await api('/api/api-keys/cursor', {
      method: 'PUT',
      body: JSON.stringify({ enabled: true, clear: true })
    });
  } else {
    let settings;
    try { settings = JSON.parse($('cursorModelParams').value); } catch { settings = currentProviderPreset().settings || {}; }
    data = await api('/api/llm-settings', {
      method: 'PUT',
      body: JSON.stringify({ llm: settings, clear_key: true })
    });
  }
  $('cursorApiKey').value = '';
  renderApiKeys(data);
  $('apiActionStatus').textContent = 'Saved API key cleared.';
};

$('saveMemoryFileBtn').onclick = async () => {
  if (!requireCompanion()) return;
  if (!state.memoryFilePath) {
    alert('Choose a memory file first.');
    return;
  }
  await api(`/api/companions/${encodeURIComponent(state.companionId)}/file`, {
    method: 'PUT',
    body: JSON.stringify({ path: state.memoryFilePath, content: $('memoryFileText').value })
  });
  state.memoryFileContent = $('memoryFileText').value;
  status('Saved.');
  flashSaved($('saveMemoryFileBtn'));
  await refreshCurrent();
  await openMemoryFile(state.memoryFilePath);
};

$('deleteMemoryFileBtn').onclick = async () => {
  if (!requireCompanion()) return;
  if (!state.memoryFilePath) {
    alert('Choose a memory file first.');
    return;
  }
  if (!confirm('Delete or clear this memory file?')) return;
  const path = state.memoryFilePath;
  await api(`/api/companions/${encodeURIComponent(state.companionId)}/file?path=${encodeURIComponent(path)}`, {
    method: 'DELETE'
  });
  state.memoryFilePath = null;
  $('memoryFileTitle').textContent = 'Choose a file';
  $('memoryFilePath').textContent = 'Context, episodes, and semantic memory appear here.';
  $('memoryFileText').value = '';
  state.memoryFileContent = '';
  $('memoryFileText').disabled = true;
  $('memoryFormattedView').innerHTML = '';
  setMemoryViewMode('raw');
  status('Memory file deleted or cleared.');
  await refreshCurrent();
};

$('resetBtn').onclick = async () => {
  if (!requireCompanion()) return;
  if (!confirm('Clear all memory and sessions for this companion? This deletes episode files, clears semantic memory, and resets context.md. The companion profile stays.')) return;
  const data = await api(`/api/companions/${encodeURIComponent(state.companionId)}/reset`, { method: 'POST' });
  const payload = data.companion || {};
  status(`All memory and sessions cleared. Removed ${data.deleted_episodes || 0} episode file${data.deleted_episodes === 1 ? '' : 's'}. Profile kept.`);
  state.sessionId = null;
  state.sessionClosed = false;
  state.memoryFilePath = null;
  state.memoryFileContent = '';
  $('messages').innerHTML = '';
  $('memoryFileTitle').textContent = 'Choose a file';
  $('memoryFilePath').textContent = 'Context, episodes, and semantic memory appear here.';
  $('memoryFileText').value = '';
  $('memoryFileText').disabled = true;
  $('memoryFormattedView').innerHTML = '';
  setMemoryViewMode('raw');
  if (payload.profile) {
    state.memorySections = payload.memory_files || [];
    renderMemoryFiles(state.memorySections);
    renderMemory(payload.memories || []);
  } else {
    await refreshCurrent();
  }
};

$('startNewSessionBtn').onclick = () => {
  state.sessionId = null;
  state.sessionClosed = false;
  $('messages').innerHTML = '';
  state.lastRoundTraceText = '';
  $('replyStatus').textContent = 'New session ready.';
  updateTokenUsage();
  updateCompanionControls();
};

$('sendBtn').onclick = async () => {
  if (!requireCompanion()) return;
  const text = $('chatInput').value.trim();
  if (!text) return;
  $('chatInput').value = '';
  addMessage('user', text);
  $('sendBtn').disabled = true;
  $('wrapBtn').disabled = true;
  $('replyStatus').textContent = companionLabel() + ' is replying...';
  $('replyStatus').classList.add('replying');
  try {
    const data = await api(`/api/companions/${encodeURIComponent(state.companionId)}/chat`, {
      method: 'POST',
      body: JSON.stringify({ message: text, session_id: state.sessionId })
    });
    state.sessionId = data.session_id;
    state.sessionClosed = Boolean(data.wrapped);
    updateCompanionControls();
    applyProfileUpdate(data.profile);
    addRoundTrace(data.context_trace);
    addMessage('assistant', data.reply);
    updateTokenUsage(data);
    if (data.wrapped) await refreshMemoryFileList();
  } catch (error) {
    addMessage('assistant', 'Chat error: ' + error.message);
  } finally {
    $('sendBtn').disabled = false;
    $('replyStatus').textContent = 'Ready.';
    $('replyStatus').classList.remove('replying');
    updateCompanionControls();
  }
};

$('wrapBtn').onclick = async () => {
  if (!requireCompanion()) return;
  if (!state.sessionId) {
    alert('No active session to wrap yet.');
    return;
  }
  $('wrapBtn').disabled = true;
  $('sendBtn').disabled = true;
  $('chatInput').disabled = true;
  $('replyStatus').textContent = 'Wrapping session...';
  $('replyStatus').classList.add('replying');
  try {
    const data = await api(`/api/companions/${encodeURIComponent(state.companionId)}/wrap`, {
      method: 'POST',
      body: JSON.stringify({ session_id: state.sessionId })
    });
    state.sessionClosed = true;
    addRoundTrace(data.context_trace);
    addMessage('assistant', data.reply);
    updateTokenUsage(data);
    await refreshMemoryFileList();
    $('replyStatus').textContent = 'Session wrapped.';
  } catch (error) {
    addMessage('assistant', 'Wrap error: ' + error.message);
    $('replyStatus').textContent = 'Ready.';
  } finally {
    $('replyStatus').classList.remove('replying');
    updateCompanionControls();
  }
};

$('chatInput').addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault();
    $('sendBtn').click();
  }
});

(async function init() {
  try {
    setTheme(localStorage.getItem('belongTheme') || 'dark');
    updateCompanionControls();
    await loadStatus();
    await loadApiKeys();
    await loadCompanions();
    if (!state.companions.length) {
      setTab('startPane');
    } else if (state.companionId) {
      setTab('chatPane');
    } else {
      setTab('startPane');
    }
  } catch (error) {
    status('Startup error: ' + error.message);
  }
})();
</script>
</body>
</html>
"""


class BelongHandler(BaseHTTPRequestHandler):
    server_version = "BelongPrototype/0.1"

    def do_GET(self) -> None:
        route = self._route()
        if route == []:
            self._html(INDEX_HTML)
            return
        if route == ["api", "status"]:
            config = read_workspace_config()
            self._json(
                {
                    "data_dir": str(data_root()),
                    "settings_dir": str(settings_root()),
                    "default_data_dir": str(PROJECT_ROOT / ".memory"),
                    "default_settings_dir": str(PROJECT_ROOT / "settings"),
                    "workspace_config": str(workspace_config_path()),
                    "user_name": str(config.get("user_name") or "").strip(),
                    **memory_settings_payload(config),
                }
            )
            return
        if route == ["api", "api-keys"]:
            self._json(api_keys_payload())
            return
        if route == ["api", "companions"]:
            self._json({"companions": list_companions()})
            return
        if len(route) == 4 and route[:2] == ["api", "companions"] and route[3] == "files":
            self._json({"sections": list_companion_files(route[2])})
            return
        if len(route) == 4 and route[:2] == ["api", "companions"] and route[3] == "file":
            path = parse_qs(urlparse(self.path).query).get("path", [""])[0]
            self._json(load_companion_file(route[2], path))
            return
        if len(route) == 3 and route[:2] == ["api", "companions"]:
            self._json(load_companion_payload(route[2]))
            return
        self._not_found()

    def do_POST(self) -> None:
        route = self._route()
        body = self._body()
        try:
            if route == ["api", "data-dir"]:
                self._handle_data_dir(body)
                return
            if route == ["api", "settings-dir"]:
                self._handle_settings_dir(body)
                return
            if route == ["api", "user-settings"]:
                self._handle_user_settings(body)
                return
            if route == ["api", "api-keys", "cursor", "install-sdk"]:
                self._json(install_cursor_sdk())
                return
            if route == ["api", "companions"]:
                profile = create_companion(
                    body.get("name", "Belong Companion"),
                    description=body.get("description", ""),
                    context=body.get("context"),
                )
                self._json({"profile": profile}, status=201)
                return
            if len(route) == 4 and route[:2] == ["api", "companions"] and route[3] == "chat":
                self._handle_chat(route[2], body)
                return
            if len(route) == 4 and route[:2] == ["api", "companions"] and route[3] == "wrap":
                self._handle_wrap(route[2], body)
                return
            if len(route) == 4 and route[:2] == ["api", "companions"] and route[3] == "memories":
                memory = add_memory(
                    route[2],
                    body.get("text", ""),
                    keywords=body.get("keywords") or [],
                    source=body.get("source") or {},
                )
                self._json({"memory": memory}, status=201)
                return
            if len(route) == 4 and route[:2] == ["api", "companions"] and route[3] == "reset":
                result = reset_companion_memory(route[2])
                self._json({"ok": True, **result, "companion": load_companion_payload(route[2])})
                return
            self._not_found()
        except Exception as exc:  # noqa: BLE001
            self._error(str(exc))

    def do_PUT(self) -> None:
        route = self._route()
        body = self._body()
        try:
            if route == ["api", "api-keys", "cursor"]:
                self._json(save_cursor_api_key(body))
                return
            if route == ["api", "llm-settings"]:
                self._json(
                    save_local_llm_settings(
                        body.get("llm"),
                        api_key=str(body.get("api_key") or ""),
                        clear_key=bool(body.get("clear_key")),
                    )
                )
                return
            if route == ["api", "memory-settings"]:
                self._json(save_memory_settings(body.get("memory")))
                return
            if len(route) == 4 and route[:2] == ["api", "companions"]:
                companion_id = route[2]
                target = route[3]
                if target == "profile":
                    self._save_profile(companion_id, body)
                    self._json({"ok": True})
                    return
                if target == "context":
                    companion_root(companion_id).joinpath("context.md").write_text(
                        body.get("context", ""),
                        encoding="utf-8",
                    )
                    self._json({"ok": True})
                    return
                if target == "file":
                    save_companion_file(companion_id, body.get("path", ""), body.get("content", ""))
                    self._json({"ok": True})
                    return
            self._not_found()
        except Exception as exc:  # noqa: BLE001
            self._error(str(exc))

    def do_DELETE(self) -> None:
        route = self._route()
        try:
            if len(route) == 3 and route[:2] == ["api", "companions"]:
                self._json(delete_companion(route[2]))
                return
            if len(route) == 4 and route[:2] == ["api", "companions"] and route[3] == "file":
                path = parse_qs(urlparse(self.path).query).get("path", [""])[0]
                delete_companion_file(route[2], path)
                self._json({"ok": True})
                return
            if len(route) == 5 and route[:2] == ["api", "companions"] and route[3] == "memories":
                deleted = delete_memory(route[2], route[4])
                self._json({"deleted": deleted})
                return
            self._not_found()
        except Exception as exc:  # noqa: BLE001
            self._error(str(exc))

    def log_message(self, format: str, *args: object) -> None:
        sys.stdout.write("%s - %s\n" % (self.address_string(), format % args))

    def _route(self) -> list[str]:
        path = urlparse(self.path).path.strip("/")
        if not path:
            return []
        return [unquote(part) for part in path.split("/") if part]

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        return json.loads(raw) if raw else {}

    def _handle_data_dir(self, body: dict) -> None:
        value = (body.get("path") or "").strip()
        if not value:
            raise ValueError("Memory folder path is required")
        path = Path(value).expanduser().resolve()
        path.mkdir(parents=True, exist_ok=True)
        os.environ["BELONG_MEMORY_DIR"] = str(path)
        config = read_app_runtime_config()
        config["memory_dir"] = str(path)
        config.pop("data_dir", None)
        write_app_runtime_config(config)
        self._json({"data_dir": str(data_root())})

    def _handle_settings_dir(self, body: dict) -> None:
        value = (body.get("path") or "").strip()
        if not value:
            raise ValueError("Settings folder path is required")
        path = Path(value).expanduser().resolve()
        path.mkdir(parents=True, exist_ok=True)
        os.environ["BELONG_SETTINGS_DIR"] = str(path)
        config = read_app_runtime_config()
        config["settings_dir"] = str(path)
        write_app_runtime_config(config)
        self._json({"settings_dir": str(settings_root())})

    def _handle_user_settings(self, body: dict) -> None:
        user_name = str(body.get("user_name") or "").strip()
        config = read_workspace_config()
        if user_name:
            config["user_name"] = user_name
        else:
            config.pop("user_name", None)
        write_workspace_config(config)
        self._json({"user_name": str(config.get("user_name") or "").strip()})

    def _handle_chat(self, companion_id: str, body: dict) -> None:
        message = (body.get("message") or "").strip()
        if not message:
            raise ValueError("Message cannot be empty")
        session_id = body.get("session_id")
        if not session_id:
            session_id = create_session(companion_id, title=message[:60])["id"]
        append_message(companion_id, session_id, "user", message)
        session = load_session(companion_id, session_id)
        startup_context = session.get("context_snapshot") or ""
        startup_trace = None
        is_new_context = not startup_context
        if not startup_context:
            context_packet = build_startup_context_with_trace(
                companion_id,
                live_message=message,
                include_recall=False,
                exclude_session_id=session_id,
            )
            startup_context = context_packet["context"]
            startup_trace = context_packet["trace"]
            user_name = str(read_workspace_config().get("user_name") or "").strip()
            if user_name:
                startup_context = f"{startup_context}\n\n# User\nName: {user_name}"
                startup_trace["files"].append({"path": "settings/workspace.local.json", "purpose": "user name setting"})
            startup_context = (
                f"{startup_context}\n\n# Profile updates\n"
                "If the conversation naturally changes your companion name or stable profile description, "
                "reply normally and append a hidden HTML comment exactly like:\n"
                "<!--belong-profile {\"name\":\"New name\",\"description\":\"Short stable description\"}-->\n"
                "Only include fields that should change. Do not mention this mechanism to the user."
                "\n\n# Memory recall during chat\n"
                "You cannot inspect saved files directly. If the user asks you to recall an older episode, "
                "or if you need a source-grounded snippet that is not already in context, append a hidden "
                "HTML comment exactly like:\n"
                "<!--belong-recall {\"query\":\"short search query\"}-->\n"
                "The app will fetch bounded memory snippets and ask you to answer with them. "
                "Do not mention this mechanism to the user."
            )
            save_context_snapshot(companion_id, session_id, startup_context, startup_trace)
        recall_query = _recent_recall_query(session["messages"])
        turn_packet = build_turn_recall_context_with_trace(
            companion_id,
            live_message=recall_query,
            exclude_session_id=session_id,
        )
        turn_context = turn_packet["context"]
        system_context = startup_context
        if turn_context:
            system_context = f"{startup_context}\n\n{turn_context}"
        context_trace = _chat_context_trace(
            startup_trace if is_new_context else None,
            turn_packet["trace"],
        )
        if _looks_like_wrap_request(message):
            try:
                summary, episode_path = _wrap_session(companion_id, session_id)
            except LLMClientError as exc:
                self._json({"error": str(exc)}, status=502)
                return
            close_chat_session(
                companion_id,
                _session_key(companion_id, session_id),
                runtime_config=read_app_runtime_config(),
                cursor_secret=active_provider_credentials(read_app_runtime_config(), read_secret_config()),
            )
            reply = (
                "I wrapped this session into the episode JSON:\n"
                f"{episode_path}\n\n"
                f"{summary}"
            )
            append_message(companion_id, session_id, "assistant", reply)
            request_chars = chat_prompt_chars(
                companion_id,
                session["messages"],
                system_context=system_context,
                session_key=_session_key(companion_id, session_id),
                incremental_context=turn_context,
                runtime_config=read_app_runtime_config(),
                cursor_secret=active_provider_credentials(read_app_runtime_config(), read_secret_config()),
            )
            self._json(
                {
                    "session_id": session_id,
                    "reply": reply,
                    "wrapped": True,
                    "summary_path": episode_path,
                    "message_count": len(session["messages"]) + 1,
                    "context_chars": request_chars,
                    "context_tokens_estimate": max(1, round(request_chars / 4)) if request_chars else 0,
                    "context_trace": context_trace,
                }
            )
            return
        try:
            request_chars = chat_prompt_chars(
                companion_id,
                session["messages"],
                system_context=system_context,
                session_key=_session_key(companion_id, session_id),
                incremental_context=turn_context,
                runtime_config=read_app_runtime_config(),
                cursor_secret=active_provider_credentials(read_app_runtime_config(), read_secret_config()),
            )
            reply = chat_completion(
                companion_id,
                session["messages"],
                system_context=system_context,
                session_key=_session_key(companion_id, session_id),
                incremental_context=turn_context,
                runtime_config=read_app_runtime_config(),
                cursor_secret=active_provider_credentials(read_app_runtime_config(), read_secret_config()),
            )
        except LLMClientError as exc:
            self._json({"error": str(exc)}, status=502)
            return
        reply, updated_profile = _apply_profile_directive(companion_id, reply)
        reply, recall_query = _extract_recall_directive(reply)
        if recall_query:
            recall_packet = build_turn_recall_context_with_trace(
                companion_id,
                live_message=recall_query,
                exclude_session_id=session_id,
            )
            recall_context = recall_packet["context"] or "No saved memory snippets matched this recall request."
            recall_prompt = (
                "Memory recall result for the user's latest question:\n\n"
                f"{recall_context}\n\n"
                "Now answer the user's latest question naturally. If nothing matched, say so plainly."
            )
            recall_messages = [
                *session["messages"],
                {"role": "assistant", "content": reply or "I need to check memory before answering."},
                {"role": "user", "content": recall_prompt},
            ]
            try:
                request_chars = chat_prompt_chars(
                    companion_id,
                    recall_messages,
                    system_context=system_context,
                    session_key=_session_key(companion_id, session_id),
                    incremental_context=recall_context,
                    runtime_config=read_app_runtime_config(),
                    cursor_secret=active_provider_credentials(read_app_runtime_config(), read_secret_config()),
                )
                reply = chat_completion(
                    companion_id,
                    recall_messages,
                    system_context=system_context,
                    session_key=_session_key(companion_id, session_id),
                    incremental_context=recall_context,
                    runtime_config=read_app_runtime_config(),
                    cursor_secret=active_provider_credentials(read_app_runtime_config(), read_secret_config()),
                )
            except LLMClientError as exc:
                self._json({"error": str(exc)}, status=502)
                return
            reply, updated_profile_after_recall = _apply_profile_directive(companion_id, reply)
            reply, _ = _extract_recall_directive(reply)
            if updated_profile_after_recall:
                updated_profile = updated_profile_after_recall
            context_trace = _merge_context_traces(context_trace, recall_packet["trace"])
        append_message(companion_id, session_id, "assistant", reply)
        self._json(
            {
                "session_id": session_id,
                "reply": reply,
                "profile": updated_profile,
                "wrapped": False,
                "summary_path": "",
                "message_count": len(session["messages"]) + 1,
                "context_chars": request_chars,
                "context_tokens_estimate": max(1, round(request_chars / 4)) if request_chars else 0,
                "context_trace": context_trace,
            }
        )

    def _handle_wrap(self, companion_id: str, body: dict) -> None:
        session_id = str(body.get("session_id") or "").strip()
        if not session_id:
            raise ValueError("No active session to wrap")
        try:
            summary, episode_path = _wrap_session(companion_id, session_id)
        except LLMClientError as exc:
            self._json({"error": str(exc)}, status=502)
            return
        reply = (
            "Wrapped this session into the episode JSON:\n"
            f"{episode_path}\n\n"
            f"{summary}"
        )
        close_chat_session(
            companion_id,
            _session_key(companion_id, session_id),
            runtime_config=read_app_runtime_config(),
            cursor_secret=active_provider_credentials(read_app_runtime_config(), read_secret_config()),
        )
        append_message(companion_id, session_id, "assistant", reply)
        session = load_session(companion_id, session_id)
        self._json(
            {
                "session_id": session_id,
                "reply": reply,
                "wrapped": True,
                "summary": summary,
                "summary_path": episode_path,
                "message_count": len(session.get("messages") or []),
                "context_trace": {
                    "files": [{"path": episode_path, "purpose": "saved embedded summary"}],
                    "settings": {},
                    "recall": {"searched": False, "hits": 0, "items": []},
                },
            }
        )

    def _save_profile(self, companion_id: str, body: dict) -> None:
        root = companion_root(companion_id)
        profile = get_companion(companion_id)
        profile["name"] = (body.get("name") or profile.get("name") or companion_id).strip()
        profile["description"] = (body.get("description") or "").strip()
        write_json(root / "profile.json", profile)

    def _html(self, text: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(text.encode("utf-8"))

    def _json(self, value: dict, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(value, ensure_ascii=False).encode("utf-8"))

    def _error(self, message: str, status: int = 400) -> None:
        self._json({"error": message}, status=status)

    def _not_found(self) -> None:
        self._json({"error": "Not found"}, status=404)


def _looks_like_wrap_request(message: str) -> bool:
    text = " ".join(str(message or "").lower().strip().split())
    if not text:
        return False
    wrap_phrases = (
        "wrap up",
        "let's wrap",
        "lets wrap",
        "end session",
        "close session",
        "stop session",
        "save this session",
        "save the session",
        "finish this session",
        "start a new session",
        "new episode",
    )
    if any(phrase in text for phrase in wrap_phrases):
        return True
    return text in {"bye", "goodbye", "good night", "see you later", "that's all", "thats all"}


def _chat_context_trace(startup_trace: dict | None, turn_trace: dict | None) -> dict | None:
    files = []
    settings = {}
    if startup_trace:
        files.extend(startup_trace.get("files") or [])
        settings.update(startup_trace.get("settings") or {})
    turn_recall = (turn_trace or {}).get("recall") or {}
    has_turn_hits = bool(turn_recall.get("hits"))
    if has_turn_hits:
        files.extend((turn_trace or {}).get("files") or [])
        settings.update((turn_trace or {}).get("settings") or {})
    if not files and not has_turn_hits:
        return None
    return {
        "files": files,
        "settings": settings,
        "recall": turn_recall if has_turn_hits else {"searched": False, "hits": 0, "items": []},
    }


def _merge_context_traces(first: dict | None, second: dict | None) -> dict | None:
    if not first:
        return second
    if not second:
        return first
    first_recall = first.get("recall") or {}
    second_recall = second.get("recall") or {}
    return {
        "files": [*(first.get("files") or []), *(second.get("files") or [])],
        "settings": {**(first.get("settings") or {}), **(second.get("settings") or {})},
        "recall": {
            "searched": bool(first_recall.get("searched") or second_recall.get("searched")),
            "hits": int(first_recall.get("hits") or 0) + int(second_recall.get("hits") or 0),
            "items": [*(first_recall.get("items") or []), *(second_recall.get("items") or [])],
        },
    }


def _apply_profile_directive(companion_id: str, reply: str) -> tuple[str, dict | None]:
    updated_profile: dict | None = None

    def replace(match: re.Match) -> str:
        nonlocal updated_profile
        try:
            payload = json.loads(match.group(1))
        except json.JSONDecodeError:
            return ""
        if not isinstance(payload, dict):
            return ""
        profile = get_companion(companion_id)
        if "name" in payload:
            name = str(payload.get("name") or "").strip()
            if name:
                profile["name"] = name
        if "description" in payload:
            profile["description"] = str(payload.get("description") or "").strip()
        write_json(companion_root(companion_id) / "profile.json", profile)
        updated_profile = profile
        return ""

    cleaned = re.sub(r"<!--\s*belong-profile\s*(\{.*?\})\s*-->", replace, str(reply or ""), flags=re.DOTALL).strip()
    return cleaned, updated_profile


def _extract_recall_directive(reply: str) -> tuple[str, str]:
    query = ""

    def replace(match: re.Match) -> str:
        nonlocal query
        try:
            payload = json.loads(match.group(1))
        except json.JSONDecodeError:
            return ""
        if isinstance(payload, dict):
            query = str(payload.get("query") or "").strip()[:240]
        return ""

    cleaned = re.sub(r"<!--\s*belong-recall\s*(\{.*?\})\s*-->", replace, str(reply or ""), flags=re.DOTALL).strip()
    return cleaned, query


def _recent_recall_query(messages: list[dict], *, limit: int = 5, max_chars: int = 1200) -> str:
    chunks = []
    for message in (messages or [])[-limit:]:
        content = str(message.get("content") or "").strip()
        if content:
            chunks.append(content)
    return "\n".join(chunks)[-max_chars:]


def _session_key(companion_id: str, session_id: str) -> str:
    return f"{companion_id}:{session_id}"


def _wrap_session(companion_id: str, session_id: str) -> tuple[str, str]:
    session = load_session(companion_id, session_id)
    messages = session.get("messages") or []
    if not messages:
        raise ValueError("Session has no messages to wrap")
    transcript = "\n".join(
        f"{message.get('role', 'user')}: {message.get('content', '')}" for message in messages
    )
    prompt = (
        "Wrap this Belong AI prototype chat into JSON for local memory.\n"
        "Return only a JSON object with this shape:\n"
        "{\n"
        '  "summary": "2-5 short paragraphs or bullets for the episode JSON",\n'
        '  "semantic_memories": [\n'
        '    {"text": "durable fact, preference, relationship context, or open thread worth recalling later", "keywords": ["short", "search", "terms"], "importance": 1-10}\n'
        "  ]\n"
        "}\n"
        "The semantic_memories list may be empty. Do not turn the whole summary into one memory. "
        "Pick only durable items that should survive beyond this episode. "
        "Do not invent facts and do not include secrets unless the user explicitly put them in the chat.\n\n"
        f"Transcript:\n{transcript}"
    )
    raw_wrap = chat_completion(
        companion_id,
        [{"role": "user", "content": prompt}],
        system_context="You are writing a memory summary for the companion's local files.",
        runtime_config=read_app_runtime_config(),
        cursor_secret=active_provider_credentials(read_app_runtime_config(), read_secret_config()),
    )
    summary, semantic_memories = _parse_wrap_memory_json(raw_wrap)
    episode_path = save_summary(companion_id, session_id, summary)
    save_episode_memories(companion_id, session_id, episode_path, semantic_memories)
    return summary, episode_path


def _parse_wrap_memory_json(raw: str) -> tuple[str, list[dict]]:
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:].strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return text, []
    if not isinstance(data, dict):
        return text, []
    summary = str(data.get("summary") or "").strip()
    if not summary:
        summary = text
    memories = data.get("semantic_memories")
    if not isinstance(memories, list):
        memories = []
    return summary, [item for item in memories if isinstance(item, dict)]


def ensure_companion_scaffold(companion_id: str) -> Path:
    """Keep required always-visible files present after deletes and resets."""

    root = companion_root(companion_id)
    ensure_companion_dirs(companion_id)
    context_path = root / "context.md"
    if not context_path.exists():
        context_path.write_text(DEFAULT_CONTEXT, encoding="utf-8")
    semantic_path = root / "memory" / "semantic.jsonl"
    semantic_path.parent.mkdir(parents=True, exist_ok=True)
    semantic_path.touch(exist_ok=True)
    (root / "sessions").mkdir(parents=True, exist_ok=True)
    return root


def load_companion_payload(companion_id: str) -> dict:
    root = ensure_companion_scaffold(companion_id)
    return {
        "profile": get_companion(companion_id),
        "root": str(root),
        "context": (root / "context.md").read_text(encoding="utf-8"),
        "memory_files": list_companion_files(companion_id),
        "memories": read_jsonl(root / "memory" / "semantic.jsonl"),
    }


def _file_entry(root: Path, path: Path, *, name: str | None = None) -> dict:
    return {
        "name": name or path.name,
        "path": path.relative_to(root).as_posix(),
        "size": path.stat().st_size if path.exists() else 0,
    }


def remove_tree(path: Path) -> None:
    def retry_with_write_permission(func, target, exc_info):  # noqa: ANN001
        try:
            os.chmod(target, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
            func(target)
        except Exception:
            raise exc_info[1]

    if path.exists():
        shutil.rmtree(path, onerror=retry_with_write_permission)


def list_companion_files(companion_id: str) -> list[dict]:
    root = ensure_companion_scaffold(companion_id)
    session_files = sorted((root / "sessions").glob("*.json"), reverse=True)
    sessions = sorted((root / "sessions").glob("*"), reverse=True)
    episode_files = [_file_entry(root, path) for path in session_files]
    episode_files.extend(
        _file_entry(root, file_path, name=f"{session_dir.name}/{file_path.name}")
        for session_dir in sessions
        if session_dir.is_dir()
        for file_path in (session_dir / "meta.json", session_dir / "messages.jsonl")
        if file_path.exists()
    )

    sections = [
        {
            "label": "Episodes",
            "files": episode_files,
        },
        {
            "label": "Companion",
            "files": [
                _file_entry(root, root / "profile.json", name="profile.json"),
                _file_entry(root, root / "context.md", name="context.md"),
            ],
        },
        {
            "label": "Semantic Memory",
            "files": [_file_entry(root, root / "memory" / "semantic.jsonl", name="semantic.jsonl")],
        },
    ]
    return sections


def _allowed_companion_file(companion_id: str, rel_path: str) -> Path:
    root = ensure_companion_scaffold(companion_id).resolve()
    if not rel_path:
        raise ValueError("File path is required")
    path = (root / rel_path).resolve()
    if not path.is_relative_to(root):
        raise ValueError("File path is outside this companion")
    relative = path.relative_to(root).as_posix()
    allowed_exact = {"profile.json", "context.md", "memory/semantic.jsonl"}
    allowed_nested = (
        relative.startswith("sessions/") and relative.endswith((".json", ".jsonl")),
    )
    if relative not in allowed_exact and not any(allowed_nested):
        raise ValueError("File is not editable through memory inspection")
    return path


def load_companion_file(companion_id: str, rel_path: str) -> dict:
    root = ensure_companion_scaffold(companion_id)
    path = _allowed_companion_file(companion_id, rel_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {rel_path}")
    return {
        "name": path.name,
        "path": path.relative_to(root).as_posix(),
        "content": path.read_text(encoding="utf-8"),
    }


def save_companion_file(companion_id: str, rel_path: str, content: str) -> None:
    path = _allowed_companion_file(companion_id, rel_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.name == "profile.json":
        parsed = json.loads(str(content) or "{}")
        if not isinstance(parsed, dict):
            raise ValueError("profile.json must contain a JSON object")
    path.write_text(str(content), encoding="utf-8")


def delete_companion_file(companion_id: str, rel_path: str) -> None:
    path = _allowed_companion_file(companion_id, rel_path)
    relative = path.relative_to(companion_root(companion_id).resolve()).as_posix()
    if relative == "profile.json":
        raise ValueError("profile.json cannot be deleted from the memory explorer")
    if relative in {"context.md", "memory/semantic.jsonl"}:
        path.write_text("", encoding="utf-8")
        return
    if path.exists():
        path.unlink()
    ensure_companion_scaffold(companion_id)


def reset_companion_memory(companion_id: str) -> dict:
    root = companion_root(companion_id)
    memory = root / "memory"
    sessions = root / "sessions"
    deleted_episodes = 0
    if sessions.exists():
        deleted_episodes = sum(1 for path in sessions.rglob("*") if path.is_file())
    if memory.exists():
        remove_tree(memory)
    if sessions.exists():
        remove_tree(sessions)
    ensure_companion_scaffold(companion_id)
    (root / "context.md").write_text(DEFAULT_CONTEXT, encoding="utf-8")
    remaining = [path for path in sessions.rglob("*") if path.is_file()]
    if remaining:
        raise RuntimeError(f"Reset did not clear sessions: {len(remaining)} file(s) remain")
    return {"deleted_episodes": deleted_episodes}


def delete_companion(companion_id: str) -> dict:
    root = companion_root(companion_id)
    remove_tree(root)
    removed = not root.exists()
    if not removed:
        raise RuntimeError("Companion folder still exists after delete")
    return {"deleted": True, "removed": removed}


def main() -> None:
    _load_runtime_config()
    server = ThreadingHTTPServer((HOST, PORT), BelongHandler)
    url = f"http://{HOST}:{PORT}"
    print(f"Belong AI prototype running at {url}")
    print(f"Data folder: {data_root()}")
    if os.environ.get("BELONG_OPEN_BROWSER", "1") == "1":
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Belong AI prototype.")


if __name__ == "__main__":
    main()
