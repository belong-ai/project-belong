import json
import os
import shutil
import subprocess
import sys
import threading
import types
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.request import Request, urlopen

WEB_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB_ROOT), str(WEB_ROOT.parent)]

import belong_app as web  # noqa: E402
import web_llm  # noqa: E402
from engine.companion import create_companion  # noqa: E402
from engine.context import build_startup_context  # noqa: E402
from engine.json_store import read_jsonl, write_json  # noqa: E402
from engine.paths import workspace_config_path  # noqa: E402
from engine.recall import add_memory, recall  # noqa: E402
from engine.session import append_message, create_session, save_summary  # noqa: E402
from engine.settings import load_memory_settings  # noqa: E402
from web_llm import load_llm_settings  # noqa: E402


class SettingsBoundaryTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ, {
            "BELONG_MEMORY_DIR": str(self.root / "memory"),
            "BELONG_SETTINGS_DIR": str(self.root / "settings"),
        }))
        stack.enter_context(patch.multiple(
            web,
            APP_RUNTIME_CONFIG=self.root / "runtime_config.json",
            WEB_SECRETS=self.root / "web" / ".secrets.json",
        ))
        os.environ.pop("CURSOR_API_KEY", None)

    def test_workspace_memory_limits_control_context_without_per_companion_writes(self):
        companion_id = create_companion("Test")["id"]
        session_id = create_session(companion_id)["id"]
        append_message(companion_id, session_id, "user", "old episode")
        append_message(companion_id, session_id, "user", "nebula cassette detail")
        add_memory(companion_id, "remember the telescope")
        save_summary(companion_id, session_id, "old summary")
        context = build_startup_context(companion_id, live_message="telescope")
        self.assertIn("remember the telescope", context)
        self.assertNotIn("old episode", context)
        self.assertIn("nebula cassette detail", build_startup_context(companion_id, live_message="nebula cassette"))
        zeros = {"recall_limit": 0, "load_recent_episodes": 0, "load_recent_summaries": 0}
        web.save_memory_settings(zeros)
        context = build_startup_context(companion_id, live_message="telescope")
        for text in ("old episode", "remember the telescope", "old summary"):
            self.assertNotIn(text, context)
        with self.assertRaises(ValueError):
            web.save_memory_settings({"recall_limit": -1})
        self.assertEqual(load_memory_settings(companion_id), zeros)

    def test_semantic_recall_uses_importance_as_general_ranking_signal(self):
        companion_id = create_companion("Test")["id"]
        add_memory(companion_id, "Mira naming weak note.", keywords=["mira"], importance=1)
        add_memory(companion_id, "Mira naming important note.", keywords=["mira"], importance=10)
        hits = recall(companion_id, "mira", limit=2)
        self.assertEqual(hits[0]["text"], "Mira naming important note.")
        self.assertEqual(hits[0]["importance"], 10)

    def test_cursor_settings_and_credentials_stay_in_web_when_workspace_switches(self):
        workspace = {"user_name": "Test", "provider_settings": {"cursor": {"active_model": "grok-4.7"}}}
        write_json(workspace_config_path(), workspace)
        web.write_app_runtime_config({
            "memory_dir": os.environ["BELONG_MEMORY_DIR"],
            "provider_settings": {"cursor": {"active_model": "gpt-5.5"}},
        })
        self.assertEqual(web.api_keys_payload()["providers"][0]["active_model"], "grok-4.7")
        web.save_cursor_api_key({"api_key": "test-key", "enabled": True, "active_model": "gpt-5.5"})
        runtime = web.read_app_runtime_config()
        self.assertEqual(runtime["cursor"]["active_model"], "gpt-5.5")
        self.assertEqual(runtime["memory_dir"], os.environ["BELONG_MEMORY_DIR"])
        self.assertNotIn("test-key", json.dumps(runtime))
        self.assertEqual(web.read_workspace_config(), workspace)
        self.assertFalse((workspace_config_path().parent / ".secrets.json").exists())

        os.environ["BELONG_SETTINGS_DIR"] = str(self.root / "another-workspace")
        secret = web.cursor_credentials(web.read_secret_config())
        self.assertEqual(load_llm_settings("older", runtime_config=runtime, cursor_secret=secret)["api_key"], "test-key")
        self.assertNotIn("secrets_path", web.api_keys_payload())
        os.environ["CURSOR_API_KEY"] = "test-environment-key"
        web.save_cursor_api_key({"clear": True})
        self.assertEqual(web.api_keys_payload()["providers"][0]["source"], "environment")

    def test_startup_adopts_previous_effective_key_without_reviving_old_keys(self):
        legacy = workspace_config_path().parent / ".secrets.json"
        write_json(web.WEB_SECRETS, {"api_keys": {"cursor": {"api_key": "stale-web-key"}}})
        write_json(legacy, {"api_keys": {"cursor": {"api_key": "workspace-key"}}})
        before = legacy.read_bytes()
        web._load_runtime_config()
        self.assertEqual(web.cursor_credentials(web.read_secret_config())["api_key"], "workspace-key")
        web.save_cursor_api_key({"clear": True})
        web._load_runtime_config()
        self.assertEqual(web.api_keys_payload()["providers"][0]["source"], "missing")
        self.assertEqual(legacy.read_bytes(), before)

    def test_startup_respects_key_cleared_in_old_workspace(self):
        write_json(web.WEB_SECRETS, {"api_keys": {"cursor": {"api_key": "stale-web-key"}}})
        write_json(workspace_config_path().parent / ".secrets.json", {"api_keys": {"cursor": {}}})
        web._load_runtime_config()
        self.assertEqual(web.api_keys_payload()["providers"][0]["source"], "missing")

    def test_web_routes_apply_new_settings_to_chat_and_wrap(self):
        server = web.ThreadingHTTPServer(("127.0.0.1", 0), web.BelongHandler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        def request(path, method="GET", body=None):
            url = f"http://127.0.0.1:{server.server_port}/api/{path}"
            data = json.dumps(body).encode("utf-8") if body is not None else None
            with urlopen(Request(url, data=data, method=method), timeout=5) as response:
                return json.load(response)

        request("memory-settings", "PUT", {"memory": {"recall_limit": 2}})
        request("llm-settings", "PUT", {"llm": {"provider": "local", "model": "web-model"}})
        request("api-keys/cursor", "PUT", {"enabled": False, "api_key": "test-web-key"})
        self.assertEqual(request("status")["memory_settings"], {"recall_limit": 2})
        companion_id = request("companions", "POST", {"name": "Test"})["profile"]["id"]
        self.assertNotIn("settings", request(f"companions/{companion_id}"))
        with patch.object(web, "chat_completion", return_value="Test response") as inference:
            chat = request(f"companions/{companion_id}/chat", "POST", {"message": "Hello."})
            request(f"companions/{companion_id}/wrap", "POST", {"session_id": chat["session_id"]})
        self.assertEqual(inference.call_count, 2)
        for call in inference.call_args_list:
            self.assertEqual(call.kwargs["runtime_config"]["llm"]["model"], "web-model")
            self.assertNotIn("api_key", call.kwargs["cursor_secret"])

    def test_chat_keeps_startup_context_and_adds_fresh_turn_recall(self):
        server = web.ThreadingHTTPServer(("127.0.0.1", 0), web.BelongHandler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        def request(path, method="GET", body=None):
            url = f"http://127.0.0.1:{server.server_port}/api/{path}"
            data = json.dumps(body).encode("utf-8") if body is not None else None
            with urlopen(Request(url, data=data, method=method), timeout=5) as response:
                return json.load(response)

        request("memory-settings", "PUT", {"memory": {"recall_limit": 2}})
        companion_id = request("companions", "POST", {"name": "Test"})["profile"]["id"]
        add_memory(companion_id, "The user wants the blue lantern remembered.", keywords=["blue", "lantern"])
        with patch.object(web, "chat_completion", return_value="Test response") as inference:
            first = request(f"companions/{companion_id}/chat", "POST", {"message": "Hello."})
            second = request(
                f"companions/{companion_id}/chat",
                "POST",
                {"message": "blue lantern", "session_id": first["session_id"]},
            )
        first_context = inference.call_args_list[0].kwargs["system_context"]
        second_context = inference.call_args_list[1].kwargs["system_context"]
        self.assertIn("You are a Belong companion", first_context)
        self.assertIn("You are a Belong companion", second_context)
        self.assertNotIn("blue lantern remembered", first_context)
        self.assertIn("blue lantern remembered", second_context)
        self.assertEqual(first["context_trace"]["recall"]["hits"], 0)
        self.assertIn("profile.json", [item["path"] for item in first["context_trace"]["files"]])
        self.assertEqual(second["context_trace"]["recall"]["hits"], 1)

    def test_cursor_chat_reuses_live_agent_for_same_session(self):
        class FakeResult:
            error_message = ""

            def __init__(self, result):
                self.result = result

        class FakeSend:
            def __init__(self, prompt):
                self.prompt = prompt

            def wait(self):
                return FakeResult("ok")

        class FakeAgent:
            created = []

            def __init__(self):
                self.prompts = []
                self.closed = False
                FakeAgent.created.append(self)

            @classmethod
            def create(cls, **kwargs):
                return cls()

            def send(self, prompt):
                self.prompts.append(prompt)
                return FakeSend(prompt)

            def close(self):
                self.closed = True

        fake_sdk = types.SimpleNamespace(Agent=FakeAgent)
        runtime = {"cursor": {"enabled": True, "active_model": "gpt-5.5"}}
        secret = {"api_key": "test-key"}
        web_llm._CURSOR_AGENTS.clear()
        with patch.dict(sys.modules, {"cursor_sdk": fake_sdk}), patch.object(web_llm, "_cursor_sdk_client", return_value=object()):
            web_llm.chat_completion(
                "test",
                [{"role": "user", "content": "Hello."}],
                system_context="SYSTEM STARTUP",
                session_key="test:session",
                runtime_config=runtime,
                cursor_secret=secret,
            )
            web_llm.chat_completion(
                "test",
                [
                    {"role": "user", "content": "Hello."},
                    {"role": "assistant", "content": "ok"},
                    {"role": "user", "content": "Second turn."},
                ],
                system_context="SYSTEM STARTUP",
                session_key="test:session",
                runtime_config=runtime,
                cursor_secret=secret,
            )

        self.assertEqual(len(FakeAgent.created), 1)
        first_prompt, second_prompt = FakeAgent.created[0].prompts
        self.assertIn("SYSTEM STARTUP", first_prompt)
        self.assertIn("Conversation:", first_prompt)
        self.assertNotIn("SYSTEM STARTUP", second_prompt)
        self.assertIn("Continue the same Belong prototype chat.", second_prompt)
        self.assertIn("Second turn.", second_prompt)
        web_llm._CURSOR_AGENTS.clear()

    def test_chat_recall_directive_fetches_episode_snippet_before_final_reply(self):
        server = web.ThreadingHTTPServer(("127.0.0.1", 0), web.BelongHandler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        def request(path, method="GET", body=None):
            url = f"http://127.0.0.1:{server.server_port}/api/{path}"
            data = json.dumps(body).encode("utf-8") if body is not None else None
            with urlopen(Request(url, data=data, method=method), timeout=5) as response:
                return json.load(response)

        web.save_memory_settings({"recall_limit": 3})
        companion_id = create_companion("Test")["id"]
        old_session = create_session(companion_id, title="Mira naming")["id"]
        append_message(companion_id, old_session, "assistant", "The prototype name Mira was chosen for its mirror-light association.")
        with patch.object(
            web,
            "chat_completion",
            side_effect=[
                '<!--belong-recall {"query":"Mira mirror light"}-->',
                "Mira was the name in the saved episode.",
            ],
        ) as inference:
            chat = request(f"companions/{companion_id}/chat", "POST", {"message": "What was the Mira naming episode?"})

        self.assertEqual(inference.call_count, 2)
        self.assertEqual(chat["reply"], "Mira was the name in the saved episode.")
        self.assertGreaterEqual(chat["context_trace"]["recall"]["hits"], 1)
        second_call_messages = inference.call_args_list[1].args[1]
        self.assertIn("Memory recall result", second_call_messages[-1]["content"])
        self.assertIn("Mira", second_call_messages[-1]["content"])

    def test_followup_recall_uses_recent_chat_context(self):
        server = web.ThreadingHTTPServer(("127.0.0.1", 0), web.BelongHandler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        def request(path, method="GET", body=None):
            url = f"http://127.0.0.1:{server.server_port}/api/{path}"
            data = json.dumps(body).encode("utf-8") if body is not None else None
            with urlopen(Request(url, data=data, method=method), timeout=5) as response:
                return json.load(response)

        web.save_memory_settings({"recall_limit": 2})
        companion_id = create_companion("Test")["id"]
        old_session = create_session(companion_id, title="Mira naming")["id"]
        append_message(companion_id, old_session, "assistant", "I think I’d choose something simple and gentle. Maybe **Mira**.")
        later_session = create_session(companion_id, title="Mira explanation")["id"]
        append_message(companion_id, later_session, "assistant", "Mira came up because it sounded gentle, simple, and connected to mirror.")
        with patch.object(web, "chat_completion", return_value="ok") as inference:
            first = request(f"companions/{companion_id}/chat", "POST", {"message": "Tell me about Mira."})
            request(
                f"companions/{companion_id}/chat",
                "POST",
                {"message": "Do you have the exact original wording?", "session_id": first["session_id"]},
            )

        second_incremental_context = inference.call_args_list[1].kwargs["incremental_context"]
        self.assertIn("Maybe **Mira**", second_incremental_context)

    def test_wrap_saves_episode_summary_to_semantic_memory(self):
        companion_id = create_companion("Test")["id"]
        session_id = create_session(companion_id)["id"]
        append_message(companion_id, session_id, "user", "Remember the blue lantern.")
        append_message(companion_id, session_id, "assistant", "I will keep the blue lantern in mind.")
        wrap_json = json.dumps({
            "summary": "The user asked to remember the blue lantern.",
            "semantic_memories": [
                {"text": "The user wants the companion to remember the blue lantern.", "keywords": ["blue", "lantern"], "importance": 8},
                {"text": "Blue lantern is a durable recall test item.", "keywords": ["recall", "test"]},
            ],
        })
        with patch.object(web, "chat_completion", return_value=wrap_json):
            summary, episode_path = web._wrap_session(companion_id, session_id)
            web._wrap_session(companion_id, session_id)
        rows = read_jsonl(self.root / "memory" / "companions" / companion_id / "memory" / "semantic.jsonl")
        self.assertEqual(len(rows), 2)
        self.assertEqual(summary, "The user asked to remember the blue lantern.")
        self.assertEqual(rows[0]["text"], "The user wants the companion to remember the blue lantern.")
        self.assertEqual(rows[0]["keywords"], ["blue", "lantern"])
        self.assertEqual(rows[0]["importance"], 8)
        self.assertEqual(rows[0]["source"]["type"], "wrap_memory")
        self.assertEqual(rows[0]["source"]["session_id"], session_id)
        self.assertEqual(rows[0]["source"]["path"], episode_path)
        self.assertEqual(rows[1]["source"]["index"], 1)

    def test_reset_and_delete_companion_remove_expected_files(self):
        companion_id = create_companion("Test")["id"]
        root = self.root / "memory" / "companions" / companion_id
        session_id = create_session(companion_id)["id"]
        append_message(companion_id, session_id, "user", "temporary")
        legacy_session = root / "sessions" / "legacy-session"
        legacy_session.mkdir()
        write_json(legacy_session / "meta.json", {"id": "legacy-session"})
        (legacy_session / "messages.jsonl").write_text('{"role":"user","content":"legacy"}\n', encoding="utf-8")
        add_memory(companion_id, "temporary memory", keywords=["temporary"])
        self.assertTrue(any((root / "sessions").glob("*.json")))
        self.assertTrue((root / "memory" / "semantic.jsonl").read_text(encoding="utf-8").strip())

        reset_result = web.reset_companion_memory(companion_id)
        self.assertGreaterEqual(reset_result["deleted_episodes"], 3)
        self.assertFalse(any((root / "sessions").rglob("*.*")))
        self.assertTrue((root / "sessions").exists())
        self.assertEqual((root / "memory" / "semantic.jsonl").read_text(encoding="utf-8"), "")
        self.assertTrue((root / "profile.json").exists())
        self.assertIn("Belong companion", (root / "context.md").read_text(encoding="utf-8"))
        (root / "memory" / "semantic.jsonl").unlink()
        sections = web.list_companion_files(companion_id)
        semantic_files = [file for section in sections if section["label"] == "Semantic Memory" for file in section["files"]]
        self.assertEqual(semantic_files[0]["path"], "memory/semantic.jsonl")
        self.assertTrue((root / "memory" / "semantic.jsonl").exists())

        delete_result = web.delete_companion(companion_id)
        self.assertTrue(delete_result["removed"])
        self.assertFalse(root.exists())

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
    def test_inline_browser_script_parses(self):
        script = web.INDEX_HTML.split("<script>", 1)[1].split("</script>", 1)[0]
        result = subprocess.run(["node", "--check"], input=script, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
