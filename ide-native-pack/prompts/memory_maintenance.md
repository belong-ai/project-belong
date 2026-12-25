# Memory Maintenance Prompt

Use this when the user asks to inspect, edit, delete, or clean memory.

Work directly with the transparent files under `../.memory/companions/<id>/`.

## Tasks

- To edit current context, update `../.memory/companions/<id>/context.md`.
- To delete a durable fact, remove its row from `../.memory/companions/<id>/memory/semantic.jsonl`.
- To redact sensitive details, preserve the useful structure while removing names or identifiers.
- To inspect a past session, open the relevant file under `../.memory/companions/<id>/sessions/`.
- To check recent continuity, read the embedded summaries in the newest files under `../.memory/companions/<id>/sessions/`.

After editing, report the exact files changed.

Do not invent memory. If a fact cannot be found, say it is not present in the current files.
