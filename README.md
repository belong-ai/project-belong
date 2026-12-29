# Belong AI

Belong is a local companion prototype with memory you can inspect, edit, redact,
delete, or export as ordinary files. The IDE and web app are two ways to work
with the same companion; neither owns its memory.

For the research behind this prototype, see the Belong AI overview and the
Belonging as Alignment working papers.

Overview: <https://belongai.pages.dev/>

Papers: <https://github.com/belong-ai/belonging-as-alignment>

## What goes where

| Path | Owns |
| --- | --- |
| `engine/` | Shared Python helpers for companion creation, startup context, recall, episode files, and wrap summaries. It has no provider or API-key requirement. The IDE can use it for structured operations or work directly with the same files. |
| `ide-native-pack/` | The IDE interface: a startup entry point and contract, a Cursor rule, and prompts for wrap-up and memory maintenance. |
| `web-prototype/` | Browser interface, inference providers, launcher, and development tests. If web settings are changed, the app creates ignored local files such as `runtime_config.local.json` and `.secrets.local.json`; they are not part of the standalone prototype. |
| `templates/` | Tracked starter files laid out like the live roots, for example `templates/.memory/...`, `templates/settings/...`, and optional web runtime examples under `templates/web-prototype/...`. Use these to recover or manually initialize local folders. |
| `settings/` | Ignored local workspace preferences: the user name and memory limits in `workspace.local.json`. No API key is needed here. |
| `.memory/` | Default live companion profiles and memory under `companions/<id>/`. This folder is ignored by Git so private conversations are harder to upload accidentally. |

Both interfaces default to the project’s `.memory/` and `settings/` folders.
Changing folders in the web app does **not** retarget the IDE automatically.
If you use custom roots, give the IDE those same paths. Python helpers use
`BELONG_MEMORY_DIR` and `BELONG_SETTINGS_DIR` for root overrides. Existing
legacy `memory/companions/` data is still opened when `.memory/` has not been
created yet.

## Start in an IDE

Open `ide-native-pack/` in your agentic IDE. Cursor has a rule in that folder
that points to [AGENT_START_HERE.md](ide-native-pack/AGENT_START_HERE.md); in
another IDE, give the agent that file directly. Specify the companion to open
and chat normally. When you want to save the session, ask the agent to wrap
using the [wrap prompt](ide-native-pack/prompts/wrap_up.md).

If you open the project root instead of `ide-native-pack/`, tell the agent:
“Use `ide-native-pack/AGENT_START_HERE.md` and open companion `<id>`.” The
agent should then use the shared `engine/` helpers or the same transparent files
under `.memory/companions/<id>/`. A correct wrap saves one JSON episode under
`.memory/companions/<id>/sessions/` with `meta`, `messages`, and embedded
`summary`, then adds only durable memories to `memory/semantic.jsonl`.

In Cursor or Grok Build, the included Cursor rule should point the agent at the
startup file automatically when `ide-native-pack/` is the selected folder. In
other agentic IDEs, paste or attach `AGENT_START_HERE.md` as the startup
instruction. Antigravity-style IDEs should work the same way as long as the
agent can read and write the repository files.

To create a companion by hand, copy
`templates/.memory/companions/blank-companion/` to `.memory/companions/<id>/`. Edit
`profile.json` and `context.md`, and match the profile ID to the folder name.
The [workspace starter](templates/settings/workspace.json) shows the default
memory limits. The live app writes your machine's copy to ignored
`settings/workspace.local.json`. No secrets file is needed to start in the IDE.
The web app uses the same blank companion template when creating a new
companion, then rewrites `profile.json` for the chosen ID/name.

The web app normally creates its own ignored
`web-prototype/runtime_config.local.json` and
`web-prototype/.secrets.local.json` through the API Key page. If those files are
missing or corrupted, the examples under `templates/web-prototype/` show the
expected shape. Keep real API keys only in the ignored live local secrets file,
not in templates.

## Start the web app

Python 3.10 or newer is required.

On Windows, run
[run_belong_prototype.bat](web-prototype/run_belong_prototype.bat).

On macOS or Linux, run:

```sh
cd web-prototype
chmod +x run_belong_prototype.sh
./run_belong_prototype.sh
```

The launcher creates a local virtual environment, installs dependencies, starts
the server, and opens <http://127.0.0.1:8790>.

Use **Companion** to open an existing companion or create one. Use **Chat** to
talk, **Memory** to inspect or edit transparent files, **Profile** for the
selected companion's name and description, and **Settings** for folder roots,
user name, and workspace memory limits. A memory limit of `0` skips that source
when building automatic context; files remain available for direct inspection.

Use **API Key** to configure the web app's model provider. The primary provider
is **Cursor / Grok Build** through the Cursor SDK. Its default bridge URL is
`http://127.0.0.1:8791/v1`. Only the web app needs this key. It is stored in an
ignored local `.secrets.local.json` or read from `CURSOR_API_KEY`.

The API page has a provider picker. Choosing a provider presets the settings
JSON and suggested model list. Paste a key to save it locally, or tick the
environment-variable option to use the provider's env var instead. The Cursor
SDK install button appears only for Cursor / Grok Build.

If Cursor / Grok Build is disabled or has no key, the app uses the explicitly
selected provider JSON. Supported values include:

```json
{"provider":"anthropic","model":"claude-sonnet-5-6","api_key_env":"ANTHROPIC_API_KEY"}
{"provider":"xai","model":"grok-4.7","api_key_env":"XAI_API_KEY"}
{"provider":"google","model":"gemini-4-carbon","api_key_env":"GEMINI_API_KEY"}
{"provider":"openai","model":"gpt-6.3-astra","api_key_env":"OPENAI_API_KEY"}
{"provider":"local","base_url":"http://127.0.0.1:1234/v1","model":"local-model"}
{"provider":"custom","base_url":"https://example.com/v1","model":"model-id","api_key_env":"PROVIDER_API_KEY"}
```

You can also set `temperature` and `max_tokens`. These web settings are written
to ignored local `runtime_config.local.json` and do not configure the model selected
in your IDE.

For a local LLM, the web app does not load a `.gguf` or model file directly.
Run a local inference server first, then point Belong at that server's
chat-completions `/v1` endpoint. The easiest normal routes are LM Studio,
Ollama with a compatible server endpoint, or `llama.cpp` server.

On the first web launch after upgrading, the app adopts the active key from
a legacy workspace `.secrets.json` if present, leaving the old file untouched.
Later launches and workspace switches keep using the web credential store.
Older Cursor options still work until saved in the web app. Memory limits and
web provider settings are workspace/app-level settings, not companion-specific
settings.

## Privacy note

Memory files are saved locally by default and ignored by Git, but they are not
automatically private from the model provider you use. When you chat, selected
memory content can be included in the prompt sent to the configured API server:
for example `context.md`, embedded episode summaries, bounded episode recall
snippets, and semantic memory hits. Inspect and redact memory files as needed,
set memory limits to `0` for sources you do not want sent, and avoid putting
highly sensitive information into a companion unless you are comfortable with
the configured model endpoint receiving the relevant context.

## Companion files

Under `.memory/companions/<id>/`:

| File or directory | Purpose |
| --- | --- |
| `profile.json` | Companion ID, name, and description. |
| `context.md` | The short living note read at startup. |
| `memory/semantic.jsonl` | Durable, source-aware memories, one JSON object per line. |
| `sessions/` | Source conversations. Each episode is one timestamp-named JSON file containing `meta`, `messages`, and an optional embedded `summary` after wrap. |

Live companions, local settings, credentials, and web runtime files are
ignored by Git. Publish the source and templates through Git, not by uploading
the whole working folder.

## Development checks

`web-prototype/tests/` checks the web app's settings, credentials, chat, and
wrap against a temporary workspace. It is not needed to run either interface.
From the project root, run `python -m unittest discover -s web-prototype/tests -v`.

## License
You may run and modify this prototype locally for personal evaluation. See [LICENSE](LICENSE).
