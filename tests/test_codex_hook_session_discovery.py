import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest


_HOOK_PATH = Path(__file__).resolve().parent.parent / "scripts" / "codex-inbox-hook.py"
_spec = importlib.util.spec_from_file_location("codex_inbox_hook", _HOOK_PATH)
hook_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook_mod)


def _write_pointer(cwd: Path, *, sid: str, project_id: str) -> None:
    pointer = cwd / ".beacon" / "codex" / "receive-loop.session.json"
    pointer.parent.mkdir(parents=True, exist_ok=True)
    pointer.write_text(json.dumps({
        "session_id": sid,
        "project_id": project_id,
        "beacon_bin": "/fake/beacon",
        "written_at": "2026-06-26T00:00:00Z",
    }))


class TestResolveCodexSession:
    def test_pointer_file_wins(self, tmp_path):
        _write_pointer(tmp_path, sid="codex-from-pointer", project_id="proj-1")
        sid, pid = hook_mod._resolve_codex_session(None, str(tmp_path))
        assert sid == "codex-from-pointer"
        assert pid == "proj-1"

    def test_pointer_with_missing_fields_falls_through(self, tmp_path):
        pointer = tmp_path / ".beacon" / "codex" / "receive-loop.session.json"
        pointer.parent.mkdir(parents=True, exist_ok=True)
        pointer.write_text(json.dumps({"project_id": "proj-1"}))
        sid, pid = hook_mod._resolve_codex_session(None, str(tmp_path))
        assert (sid, pid) == ("", "")

    def test_no_pointer_no_fallback_returns_empty(self, tmp_path):
        sid, pid = hook_mod._resolve_codex_session(None, str(tmp_path))
        assert (sid, pid) == ("", "")

    def test_pointer_overrides_parent_pid_match(self, tmp_path):
        cloud = tmp_path / ".beacon" / "cloud.json"
        cloud.parent.mkdir(parents=True, exist_ok=True)
        cloud.write_text(json.dumps({"project_id": "proj-1"}))
        _write_pointer(tmp_path, sid="codex-from-pointer", project_id="proj-1")
        class _FakeCS:
            class _Rec:
                session_id = "codex-from-fallback"
            @staticmethod
            def derive_stable_instance_key(_cwd, _ppid): return "k"
            @staticmethod
            def codex_session_path(_pid, _key): return Path("/dev/null")
            @staticmethod
            def read_codex_session(_p): return _FakeCS._Rec
        sid, pid = hook_mod._resolve_codex_session(_FakeCS(), str(tmp_path))
        assert sid == "codex-from-pointer"


class TestHookOutputShape:
    def test_hook_output_wraps_additional_context(self):
        payload = hook_mod._hook_output("hello")
        assert payload == {
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": "hello",
            }
        }


class TestAppServerDispatchHookNoOp:
    def _seed_inbox(self, cwd: Path, event_id: str) -> Path:
        inbox = cwd / ".beacon" / "codex" / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        f = inbox / f"{event_id}.json"
        f.write_text(json.dumps({
            "event_id": event_id,
            "channel": "dm",
            "sender_session_id": "other",
            "payload": {"text": "hi"},
            "created_at": "2026-07-10T00:00:00Z",
        }))
        return f

    def test_marker_no_ops_and_leaves_inbox_intact(self, tmp_path, monkeypatch, capsys):
        f = self._seed_inbox(tmp_path, "evt-race")
        monkeypatch.setenv("BEACON_CODEX_APP_SERVER_DISPATCH", "1")
        monkeypatch.setattr(sys, "argv", ["codex-inbox-hook", "--cwd", str(tmp_path)])
        rc = hook_mod.main()
        assert rc == 0
        assert capsys.readouterr().out.strip() == "{}"
        assert f.exists()
        assert not (
            tmp_path / ".beacon" / "codex" / "inbox" / ".read" / "evt-race.json"
        ).exists()

    def test_without_marker_the_dm_is_rendered(self, tmp_path, monkeypatch, capsys):
        self._seed_inbox(tmp_path, "evt-fg")
        monkeypatch.delenv("BEACON_CODEX_APP_SERVER_DISPATCH", raising=False)
        monkeypatch.setattr(sys, "argv", ["codex-inbox-hook", "--cwd", str(tmp_path)])
        rc = hook_mod.main()
        assert rc == 0
        assert "BEACON BUS INBOX" in capsys.readouterr().out
