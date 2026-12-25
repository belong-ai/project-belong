# Wrap Up Prompt

Use this when the user asks to wrap or the session clearly ends.

1. Save the raw visible chat as one episode file: `../.memory/companions/<id>/sessions/<timestamp>.json`.
2. Put `meta`, `messages`, and an embedded `summary` string in that file.
3. Add semantic memory rows to `../.memory/companions/<id>/memory/semantic.jsonl` only for durable facts, preferences, corrections, or open threads that should survive future sessions.
4. Each semantic row should include `text`, `keywords`, `importance` from 1-10, and a `source` object pointing back to the episode path.
5. If nothing durable belongs in semantic memory, say so.

The summary should preserve:

- what happened
- what changed
- open threads
- important corrections
- any files changed

Do not save secrets unless the user explicitly wants them stored.

## Episode Shape

```json
{
  "meta": {
    "id": "<timestamp>",
    "title": "<short title>",
    "created_at": "<iso timestamp>",
    "updated_at": "<iso timestamp>",
    "wrapped_at": "<iso timestamp>",
  },
  "messages": [],
  "summary": "<concise summary>"
}
```

## Semantic Row Shape

```json
{
  "id": "<uuid>",
  "text": "<durable memory>",
  "created_at": "<iso timestamp>",
  "keywords": ["short", "recall", "terms"],
  "importance": 1,
  "source": {
    "type": "wrap_memory",
    "session_id": "<timestamp>",
    "path": "sessions/<timestamp>.json",
    "index": 0
  }
}
```
