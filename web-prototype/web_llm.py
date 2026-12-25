"""Inference providers for the browser interface."""

from __future__ import annotations

import json
import os
import queue
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from engine.settings import mapping, read_workspace_config


ROOT = Path(os.environ.get("BELONG_APP_ROOT", Path(__file__).resolve().parent)).expanduser().resolve()
LEGACY_CURSOR_BASE_URL = "http://127.0.0.1:8787/v1"
DEFAULT_CURSOR_BASE_URL = "http://127.0.0.1:8791/v1"
PROVIDER_DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "local": "http://127.0.0.1:1234/v1",
    "custom": "http://127.0.0.1:1234/v1",
    "openai-compatible": "http://127.0.0.1:1234/v1",
    "xai": "https://api.x.ai/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "google": "https://generativelanguage.googleapis.com/v1beta",
}
CURSOR_OPTION_KEYS = ("enabled", "base_url", "active_model", "models", "api_key_env")
CURSOR_SDK_STATE_ROOT = ROOT / ".cursor-sdk"
_CURSOR_CLIENT: Any | None = None
_CURSOR_CLIENT_PORT: int | None = None
_CURSOR_CLIENT_HOST: str | None = None
_CURSOR_AGENTS: dict[str, Any] = {}


class LLMClientError(RuntimeError):
    pass


def load_llm_settings(
    companion_id: str,
    *,
    runtime_config: dict | None = None,
    cursor_secret: dict | None = None,
) -> dict[str, Any]:
    runtime = mapping(runtime_config)
    secret = mapping(cursor_secret)
    cursor = load_cursor_options(runtime, cursor_secret=secret)
    if secret.get("api_key"):
        cursor["api_key"] = secret["api_key"]
    cursor_key_available = cursor.get("api_key") or os.environ.get(cursor.get("api_key_env") or "CURSOR_API_KEY")
    if cursor.get("enabled", bool(cursor_key_available)) and cursor_key_available:
        model = cursor_model_id(cursor.get("active_model"))
        return {
            "provider": "cursor",
            "model": model,
            "base_url": cursor_base_url(cursor),
            "api_key_env": cursor.get("api_key_env") or "CURSOR_API_KEY",
            "api_key": cursor.get("api_key", ""),
            "params": _model_params(cursor, model),
        }
    llm = mapping(runtime.get("llm"))
    if not llm:
        return {"provider": "missing", "model": "", "base_url": "", "api_key_env": "", "params": {}}
    provider = str(llm.get("provider") or "custom").strip()
    base_url = str(llm.get("base_url") or PROVIDER_DEFAULT_BASE_URLS.get(provider, "")).rstrip("/")
    return {
        "provider": provider,
        "model": llm.get("model", "local-model"),
        "base_url": base_url,
        "api_key_env": llm.get("api_key_env", ""),
        "api_key": secret.get("api_key", ""),
        "temperature": llm.get("temperature", 0.7),
        "max_tokens": llm.get("max_tokens", 1200),
        "params": {},
    }


def chat_completion(
    companion_id: str,
    messages: list[dict[str, str]],
    *,
    system_context: str = "",
    session_key: str = "",
    incremental_context: str = "",
    timeout: int = 120,
    runtime_config: dict | None = None,
    cursor_secret: dict | None = None,
) -> str:
    """Call the web app's selected inference provider."""
    settings = load_llm_settings(companion_id, runtime_config=runtime_config, cursor_secret=cursor_secret)
    if settings["provider"] == "missing":
        raise LLMClientError("No model provider is configured. Enable Cursor / Grok Build or choose another provider in API Key.")
    if settings["provider"] not in {"openai", "local", "custom", "openai-compatible", "xai", "anthropic", "google", "cursor"}:
        raise LLMClientError(f"Unsupported provider: {settings['provider']}")

    outbound = []
    if system_context:
        outbound.append({"role": "system", "content": system_context})
    outbound.extend(
        {"role": message.get("role", "user"), "content": message.get("content", "")}
        for message in messages
    )
    if settings["provider"] == "cursor":
        return _chat_with_cursor_sdk(
            settings,
            outbound,
            session_key=session_key,
            incremental_context=incremental_context,
        )
    if settings["provider"] == "anthropic":
        return _chat_with_anthropic(settings, outbound, timeout=timeout)
    if settings["provider"] == "google":
        return _chat_with_google(settings, outbound, timeout=timeout)

    payload = {
        "model": settings["model"],
        "messages": outbound,
        "temperature": settings["temperature"],
        "max_tokens": settings.get("max_tokens", 1200),
    }
    request = urllib.request.Request(
        settings["base_url"] + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers=_headers(settings),
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise LLMClientError(f"LLM HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise LLMClientError(f"Could not reach LLM endpoint: {exc.reason}") from exc

    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMClientError(f"Unexpected LLM response: {data}") from exc


def chat_prompt_chars(
    companion_id: str,
    messages: list[dict[str, str]],
    *,
    system_context: str = "",
    session_key: str = "",
    incremental_context: str = "",
    runtime_config: dict | None = None,
    cursor_secret: dict | None = None,
) -> int:
    """Estimate the prompt actually sent by this provider path."""

    settings = load_llm_settings(companion_id, runtime_config=runtime_config, cursor_secret=cursor_secret)
    outbound = []
    if system_context:
        outbound.append({"role": "system", "content": system_context})
    outbound.extend(
        {"role": message.get("role", "user"), "content": message.get("content", "")}
        for message in messages
    )
    if settings["provider"] == "cursor" and session_key:
        key = _cursor_agent_cache_key(settings, session_key)
        if key in _CURSOR_AGENTS:
            return len(_incremental_chat_prompt(outbound, incremental_context=incremental_context))
    return len(_chat_prompt(outbound))


def close_chat_session(
    companion_id: str,
    session_key: str,
    *,
    runtime_config: dict | None = None,
    cursor_secret: dict | None = None,
) -> None:
    """Close a live provider session when the local chat session ends."""

    if not session_key:
        return
    settings = load_llm_settings(companion_id, runtime_config=runtime_config, cursor_secret=cursor_secret)
    if settings["provider"] != "cursor":
        return
    key = _cursor_agent_cache_key(settings, session_key)
    agent = _CURSOR_AGENTS.pop(key, None)
    if agent is not None:
        _close_agent_quietly(agent)


def _headers(settings: dict[str, Any]) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    env_name = settings.get("api_key_env") or ""
    api_key = settings.get("api_key") or (os.environ.get(env_name) if env_name else "")
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def _api_key(settings: dict[str, Any]) -> str:
    env_name = settings.get("api_key_env") or ""
    return settings.get("api_key") or (os.environ.get(env_name) if env_name else "")


def _chat_with_anthropic(settings: dict[str, Any], messages: list[dict[str, str]], *, timeout: int) -> str:
    system = "\n\n".join(message["content"] for message in messages if message.get("role") == "system")
    chat_messages = [
        {"role": message.get("role", "user"), "content": message.get("content", "")}
        for message in messages
        if message.get("role") != "system"
    ]
    payload = {
        "model": settings["model"],
        "messages": chat_messages,
        "system": system,
        "temperature": settings.get("temperature", 0.7),
        "max_tokens": settings.get("max_tokens", 1200),
    }
    headers = {
        "Content-Type": "application/json",
        "anthropic-version": "2023-06-01",
        "x-api-key": _api_key(settings),
    }
    return _post_json_for_text(settings["base_url"] + "/messages", payload, headers, ("content", 0, "text"), timeout)


def _chat_with_google(settings: dict[str, Any], messages: list[dict[str, str]], *, timeout: int) -> str:
    text = _chat_prompt(messages)
    payload = {
        "contents": [{"role": "user", "parts": [{"text": text}]}],
        "generationConfig": {
            "temperature": settings.get("temperature", 0.7),
            "maxOutputTokens": settings.get("max_tokens", 1200),
        },
    }
    key = _api_key(settings)
    url = f"{settings['base_url']}/models/{settings['model']}:generateContent"
    if key:
        url = f"{url}?key={key}"
    return _post_json_for_text(url, payload, {"Content-Type": "application/json"}, ("candidates", 0, "content", "parts", 0, "text"), timeout)


def _post_json_for_text(url: str, payload: dict, headers: dict, path: tuple, timeout: int) -> str:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise LLMClientError(f"LLM HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise LLMClientError(f"Could not reach LLM endpoint: {exc.reason}") from exc
    value: Any = data
    try:
        for key in path:
            value = value[key]
        return str(value)
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMClientError(f"Unexpected LLM response: {data}") from exc


def load_cursor_options(runtime_config: dict, *, cursor_secret: dict) -> dict[str, Any]:
    """Prefer current web options; older workspaces took precedence over older app files."""
    cursor = runtime_config.get("cursor")
    if not isinstance(cursor, dict):
        cursor = {
            **cursor_secret,
            **mapping(mapping(runtime_config.get("provider_settings")).get("cursor")),
            **mapping(mapping(read_workspace_config().get("provider_settings")).get("cursor")),
        }
    return {key: cursor[key] for key in CURSOR_OPTION_KEYS if key in cursor}


def cursor_base_url(cursor: dict) -> str:
    value = str(cursor.get("base_url") or "").strip().rstrip("/")
    if not value or value == LEGACY_CURSOR_BASE_URL:
        return DEFAULT_CURSOR_BASE_URL
    return value


def _model_params(cursor: dict[str, Any], model_id: str) -> dict[str, Any]:
    for item in cursor.get("models") or []:
        if not isinstance(item, dict) or item.get("id") != model_id:
            continue
        params: dict[str, Any] = {}
        for param in item.get("params") or []:
            if isinstance(param, dict) and param.get("id"):
                params[str(param["id"])] = param.get("value")
        return params
    return {}


def cursor_model_id(value: Any) -> str:
    model = str(value or "").strip()
    return model or "gpt-5.5"


def _chat_with_cursor_sdk(
    settings: dict[str, Any],
    messages: list[dict[str, str]],
    *,
    session_key: str = "",
    incremental_context: str = "",
) -> str:
    try:
        import cursor_sdk
    except ImportError as exc:
        raise LLMClientError(
            "Cursor SDK is not installed in the prototype venv. "
            "Use API Key to install it, or restart through the launcher so requirements.txt is installed."
        ) from exc

    api_key = settings.get("api_key") or os.environ.get(settings.get("api_key_env") or "")
    if not api_key:
        raise LLMClientError("Cursor provider is enabled, but CURSOR_API_KEY is missing.")

    prompt = _chat_prompt(messages)
    model = {
        "id": settings["model"],
        "params": [{"id": key, "value": value} for key, value in (settings.get("params") or {}).items()],
    }
    cache_key = _cursor_agent_cache_key(settings, session_key) if session_key else ""
    if cache_key and cache_key in _CURSOR_AGENTS:
        agent = _CURSOR_AGENTS[cache_key]
        try:
            return _send_cursor_agent(agent, _incremental_chat_prompt(messages, incremental_context=incremental_context))
        except Exception:  # noqa: BLE001
            _close_agent_quietly(agent)
            _CURSOR_AGENTS.pop(cache_key, None)

    last_error: Exception | None = None
    for attempt in range(2):
        agent = None
        try:
            client = _cursor_sdk_client(cursor_sdk, settings["base_url"])
            agent = cursor_sdk.Agent.create(
                client=client,
                api_key=api_key,
                model=model,
                name="Belong prototype chat",
                local={"cwd": str(ROOT), "auto_review": False},
            )
            reply = _send_cursor_agent(agent, prompt)
            if cache_key:
                _CURSOR_AGENTS[cache_key] = agent
            else:
                _close_agent_quietly(agent)
            return reply
        except LLMClientError:
            if agent is not None:
                _close_agent_quietly(agent)
            raise
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if agent is not None:
                _close_agent_quietly(agent)
            _reset_cursor_sdk_client()
            if attempt == 0 and _looks_like_socket_or_bridge_error(exc):
                continue
            break
    assert last_error is not None
    raise LLMClientError(f"Cursor SDK chat failed: {last_error}") from last_error


def _send_cursor_agent(agent: Any, prompt: str) -> str:
    result = agent.send(prompt).wait()
    if getattr(result, "error_message", None):
        raise LLMClientError(f"Cursor SDK chat failed: {result.error_message}")
    reply = str(getattr(result, "result", "") or "").strip()
    if not reply:
        raise LLMClientError("Cursor SDK returned an empty reply.")
    return reply


def _cursor_agent_cache_key(settings: dict[str, Any], session_key: str) -> str:
    params = json.dumps(settings.get("params") or {}, sort_keys=True)
    return f"{settings.get('base_url')}|{settings.get('model')}|{params}|{session_key}"


def _chat_prompt(messages: list[dict[str, str]]) -> str:
    lines = [
        "You are the companion replying inside the Belong AI prototype chat.",
        "Answer the latest user message naturally. Do not edit files or use tools.",
        "",
        "Conversation:",
    ]
    for message in messages:
        role = message.get("role", "user")
        content = message.get("content", "")
        lines.append(f"{role}: {content}")
    lines.append("")
    lines.append("assistant:")
    return "\n".join(lines)


def _incremental_chat_prompt(messages: list[dict[str, str]], *, incremental_context: str = "") -> str:
    latest = ""
    for message in reversed(messages):
        if message.get("role") == "user":
            latest = message.get("content", "")
            break
    lines = [
        "Continue the same Belong prototype chat.",
        "Answer the latest user message naturally.",
    ]
    if incremental_context.strip():
        lines.extend(["", "Current-turn memory/context:", incremental_context.strip()])
    lines.extend(["", f"user: {latest}", "", "assistant:"])
    return "\n".join(lines)


def _cursor_sdk_client(cursor_sdk: Any, base_url: str) -> Any:
    global _CURSOR_CLIENT, _CURSOR_CLIENT_HOST, _CURSOR_CLIENT_PORT
    _patch_cursor_sdk_windows_bridge()
    parsed = urlparse(base_url)
    port = parsed.port or 8791
    host = parsed.hostname or "127.0.0.1"
    if _CURSOR_CLIENT is not None and _CURSOR_CLIENT_HOST == host and _CURSOR_CLIENT_PORT == port:
        try:
            _CURSOR_CLIENT.ping()
            return _CURSOR_CLIENT
        except Exception:  # noqa: BLE001
            _reset_cursor_sdk_client()
    CURSOR_SDK_STATE_ROOT.mkdir(parents=True, exist_ok=True)
    _CURSOR_CLIENT = _launch_cursor_bridge(cursor_sdk, host=host, port=port)
    _CURSOR_CLIENT_HOST = host
    _CURSOR_CLIENT_PORT = port
    return _CURSOR_CLIENT


def _launch_cursor_bridge(cursor_sdk: Any, *, host: str, port: int) -> Any:
    try:
        return _launch_cursor_bridge_on_port(cursor_sdk, host=host, port=port)
    except Exception as exc:  # noqa: BLE001
        if not _is_address_in_use_error(exc):
            raise
        # The bridge is private to this process; use an ephemeral port if its preferred port is busy.
        return _launch_cursor_bridge_on_port(cursor_sdk, host=host, port=0)


def _launch_cursor_bridge_on_port(cursor_sdk: Any, *, host: str, port: int) -> Any:
    return cursor_sdk.Client.launch_bridge(
        workspace=str(ROOT),
        state_root=str(CURSOR_SDK_STATE_ROOT),
        host=host,
        port=port,
        timeout=30,
        local={"cwd": str(ROOT), "auto_review": False},
        allow_api_key_env_fallback=True,
    )


def _patch_cursor_sdk_windows_bridge() -> None:
    if os.name != "nt":
        return
    try:
        import cursor_sdk._bridge as bridge_mod
    except Exception:  # noqa: BLE001
        return
    if getattr(bridge_mod, "_belong_windows_discovery_patch", False):
        return

    def read_discovery_windows(process: Any, timeout: float, lines: Any | None = None) -> dict[str, Any]:
        if process.stderr is None:
            raise bridge_mod.CursorSDKError("Bridge process stderr is unavailable")
        output: queue.Queue[tuple[str, Any]] = queue.Queue()

        def reader() -> None:
            stderr_lines: list[str] = []
            while True:
                line = process.stderr.readline()
                if not line:
                    output.put(("exit", "".join(stderr_lines)))
                    return
                stderr_lines.append(line)
                if lines is not None:
                    lines.feed(line.encode("utf-8", errors="replace"))
                discovery = bridge_mod.parse_discovery_line(line)
                if discovery is not None:
                    output.put(("discovery", discovery))
                    return

        thread = threading.Thread(target=reader, name="cursor-sdk-bridge-discovery", daemon=True)
        thread.start()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                kind, value = output.get(timeout=min(0.1, max(0.0, deadline - time.monotonic())))
            except queue.Empty:
                if process.poll() is not None:
                    continue
                continue
            if kind == "discovery":
                return value
            raise bridge_mod.CursorSDKError(
                f"Bridge exited before discovery with status {process.poll()}: {value}"
            )
        raise bridge_mod.CursorSDKError("Timed out waiting for bridge discovery")

    bridge_mod._read_discovery = read_discovery_windows
    bridge_mod._belong_windows_discovery_patch = True


def _reset_cursor_sdk_client() -> None:
    global _CURSOR_CLIENT, _CURSOR_CLIENT_HOST, _CURSOR_CLIENT_PORT
    for agent in list(_CURSOR_AGENTS.values()):
        _close_agent_quietly(agent)
    _CURSOR_AGENTS.clear()
    client = _CURSOR_CLIENT
    _CURSOR_CLIENT = None
    _CURSOR_CLIENT_HOST = None
    _CURSOR_CLIENT_PORT = None
    if client is not None:
        try:
            client.close()
        except Exception:  # noqa: BLE001
            pass


def _close_agent_quietly(agent: Any) -> None:
    try:
        agent.close()
    except Exception:  # noqa: BLE001
        pass


def _looks_like_socket_or_bridge_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return "socket" in text or "winerror 10038" in text or "connection" in text or "bridge" in text


def _is_address_in_use_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return "eaddrinuse" in text or "address already in use" in text
