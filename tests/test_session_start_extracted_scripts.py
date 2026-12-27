"""Unit coverage for the session-start inline blocks extracted in ms-85 e-3178.

e-3178 moved three embedded ``python3`` heredocs out of the session-start
Skill markdown into tested scripts/lib:

  * Step 1i (beacon-bus receive capability) -> scripts/check-mcp-receive-capability.py
  * Step 2.7 (board open)                  -> scripts/open-board.py
    (ms-170 e-6347 folded its cloud/local branch into one `beacon view`,
     and renamed open-webui.py -> open-board.py per AX/maintainability review)
  * Step 1n-2 (user-scoped DM catch-up)    -> lib/dm_pending formatters
    (fetch orchestration later merged into scripts/session-start-dm-inbox.py
     by ms-85 e-3180; the pure filter/format helpers tested here are shared)

The refactor's contract is **behavior unchanged**: these tests pin the moved
logic (status detection, warning-band text, filter/format, local-mode skip)
so a future edit to the extracted code can't silently drift the observable
session-start output.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))


def _load_script(name: str):
    path = REPO / "scripts" / name
    spec = importlib.util.spec_from_file_location(name.replace("-", "_")[:-3], path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# Step 1i: MCP receive-capability detection
# ---------------------------------------------------------------------------

MCP = _load_script("check-mcp-receive-capability.py")


def test_mcp_no_file(tmp_path):
    assert MCP.detect_status(str(tmp_path)) == "NO_MCP_JSON"


def test_mcp_beacon_bus_present(tmp_path):
    (tmp_path / ".mcp.json").write_text(json.dumps({"mcpServers": {"beacon-bus": {}}}))
    assert MCP.detect_status(str(tmp_path)) == "OK"


def test_mcp_other_server_only(tmp_path):
    (tmp_path / ".mcp.json").write_text(json.dumps({"mcpServers": {"other": {}}}))
    assert MCP.detect_status(str(tmp_path)) == "NO_BEACON_BUS_ENTRY"


def test_mcp_malformed(tmp_path):
    (tmp_path / ".mcp.json").write_text("{not json")
    assert MCP.detect_status(str(tmp_path)) == "MCP_JSON_MALFORMED"


def test_mcp_warning_band_present_for_non_ok():
    band = MCP.format_warning("NO_MCP_JSON")
    # The exact literals the Skill used to build inline (Step 1i band).
    assert band.startswith("⚠ この cwd は「送信専用」の恐れ")
    assert "detail: NO_MCP_JSON" in band
    assert "beacon channel install" in band


def test_mcp_warning_band_empty_for_ok_and_unknown():
    assert MCP.format_warning("OK") == ""
    assert MCP.format_warning("UNKNOWN") == ""


# ---------------------------------------------------------------------------
# Step 2.7: board open — one unified viewer (ms-170 e-6347)
#
# The folded contract: the launcher spawns `beacon view` (the unified viewer
# whose conversion layer absorbs local vs cloud) detached, with NO
# per-project-form branch and NO Tauri desktop / hosted-Web-UI switch, and
# announces only what it OBSERVES (AX review 2026-09-15): VIEWER_URL once the
# board's URL is seen, an explicit failure/unconfirmed marker otherwise —
# never a success marker for an unobserved launch. These tests pin that fold.
# ---------------------------------------------------------------------------

BOARD = _load_script("open-board.py")


def _fake_spawn_writing(url_line, *, rc_seq=(None, None)):
    """Build a fake _spawn that writes url_line to the log and a fake process.

    rc_seq drives successive poll() returns (None = alive, int = exited-rc).
    """
    rc_iter = iter(rc_seq)

    def _spawn(beacon_bin, log_fd):
        if url_line is not None:
            log_fd.write(url_line)
            log_fd.flush()

        class _P:
            def poll(self):
                try:
                    return next(rc_iter)
                except StopIteration:
                    return None

        return _P()

    return _spawn


def test_view_announces_observed_url(tmp_path, monkeypatch, capsys):
    """Once the board's URL is seen in the log, announce VIEWER_URL=<url>.

    Same for cloud and local — the launcher never reads cloud.json, so project
    form does not change what opens (the fold's core contract).
    """
    monkeypatch.chdir(tmp_path)
    log = tmp_path / "view.log"
    monkeypatch.setattr(
        BOARD, "_spawn",
        _fake_spawn_writing("盤を開きました: http://127.0.0.1:8973/\n"),
    )
    marker = BOARD.launch_and_observe("/bin/beacon", str(log))
    assert marker == "VIEWER_URL=http://127.0.0.1:8973/"
    # No cloud URL / desktop marker / handler survive the fold.
    assert "beacon-ai.dev" not in marker
    assert "WEBUI_URL" not in marker and "DESKTOP_LAUNCHED" not in marker


def test_view_reports_failure_when_child_dies(tmp_path, monkeypatch):
    """Child exits before printing a URL -> explicit failure, not fake success.

    We must not print a success marker just because the spawn call itself did
    not raise.
    """
    monkeypatch.chdir(tmp_path)
    log = tmp_path / "view.log"
    monkeypatch.setattr(
        BOARD, "_spawn", _fake_spawn_writing(None, rc_seq=(1, 1)),
    )
    marker = BOARD.launch_and_observe(
        "/bin/beacon", str(log), wait_seconds=0.05, poll_interval=0.01
    )
    assert marker.startswith("VIEWER_LAUNCH_FAILED=exited-1")
    assert "log:" in marker


def test_view_failure_when_url_present_but_child_died_badly(tmp_path, monkeypatch):
    """A URL in the log does NOT excuse a **non-zero** exit (AX748-1).

    Narrowed in ms-170 e-7147: the original claim was "a child that prints a URL
    and then exits is a failure, full stop". Reuse made that false — the viewer
    now prints the serving line of an already-running board and exits 0 on
    purpose. What stays true is this case: a child that exits non-zero failed,
    whatever it managed to print on the way out.
    """
    monkeypatch.chdir(tmp_path)
    log = tmp_path / "view.log"
    monkeypatch.setattr(
        BOARD, "_spawn",
        _fake_spawn_writing("盤を開きました: http://127.0.0.1:8973/\n", rc_seq=(1,)),
    )
    marker = BOARD.launch_and_observe(
        "/bin/beacon", str(log), wait_seconds=0.05, poll_interval=0.01
    )
    assert marker.startswith("VIEWER_LAUNCH_FAILED=exited-1")
    assert not marker.startswith("VIEWER_URL")


def test_view_reports_url_when_child_exits_zero_after_announcing(
        tmp_path, monkeypatch):
    """Exit 0 **plus** a serving line is success: the board was reused.

    ms-170 e-7147: when a board for the same project is already up, the viewer
    prints that board's serving line and exits 0 instead of starting a second
    one. Reading that as a failure reports red for the path that works —
    measured 2026-11-02, four of five opens came back as ``exited-0`` while the
    board was serving fine.
    """
    monkeypatch.chdir(tmp_path)
    log = tmp_path / "view.log"
    monkeypatch.setattr(
        BOARD, "_spawn",
        _fake_spawn_writing("盤を開きました: http://127.0.0.1:7377/\n", rc_seq=(0,)),
    )
    marker = BOARD.launch_and_observe(
        "/bin/beacon", str(log), wait_seconds=0.05, poll_interval=0.01
    )
    assert marker == "VIEWER_URL=http://127.0.0.1:7377/", marker


def test_view_failure_when_child_exits_zero_without_announcing(
        tmp_path, monkeypatch):
    """Exit 0 **without** a serving line is still a failure.

    Exit code alone must not be read as success — a child that left without
    saying where the board is did not give the caller anything to open. Both
    facts are required (this is the half that keeps the rule from going slack).
    """
    monkeypatch.chdir(tmp_path)
    log = tmp_path / "view.log"
    monkeypatch.setattr(
        BOARD, "_spawn", _fake_spawn_writing(None, rc_seq=(0,)),
    )
    marker = BOARD.launch_and_observe(
        "/bin/beacon", str(log), wait_seconds=0.05, poll_interval=0.01
    )
    assert marker.startswith("VIEWER_LAUNCH_FAILED=exited-0"), marker


def test_view_unconfirmed_when_alive_but_no_url(tmp_path, monkeypatch):
    """Alive but no URL within the wait -> unconfirmed, never a success claim."""
    monkeypatch.chdir(tmp_path)
    log = tmp_path / "view.log"
    monkeypatch.setattr(
        BOARD, "_spawn", _fake_spawn_writing(None, rc_seq=(None, None, None)),
    )
    marker = BOARD.launch_and_observe(
        "/bin/beacon", str(log), wait_seconds=0.05, poll_interval=0.01
    )
    # KEY=VALUE grammar, same family as the others (AX748-3 / M748-3 consensus).
    assert marker.startswith("VIEWER_LAUNCH_UNCONFIRMED=alive")
    assert "log:" in marker
    assert "=" in marker.split(" ", 1)[0]  # first token is KEY=VALUE
    # crucially, not a success marker
    assert not marker.startswith("VIEWER_URL")


def test_cloud_container_does_not_try_to_open_a_board(monkeypatch, capsys):
    """クラウドの Claude Code では盤を開いても見られないので、起動を試さない (e-7599)。"""
    monkeypatch.setenv("CLAUDE_CODE_REMOTE", "true")
    monkeypatch.setattr(BOARD, "launch_and_observe", lambda *_a: pytest.fail("起動を試した"))
    assert BOARD.main() == 0
    assert capsys.readouterr().out == "VIEWER_SKIPPED=cloud\n"


def test_view_reports_spawn_failure_inline(tmp_path, monkeypatch, capsys):
    """Can't even spawn -> inline VIEWER_LAUNCH_FAILED=spawn, not silence.

    AX748-2: silence must not collapse "beacon view couldn't start" together
    with "the launcher script itself never ran". A spawn failure names its
    reason inline (there is no log to point at).
    """
    monkeypatch.chdir(tmp_path)

    def _boom(beacon_bin, log_fd):
        raise OSError("no such binary")

    monkeypatch.setattr(BOARD, "_spawn", _boom)
    monkeypatch.delenv("CLAUDE_CODE_REMOTE", raising=False)
    rc = BOARD.main()
    assert rc == 0
    out = capsys.readouterr().out.strip()
    assert out.startswith("VIEWER_LAUNCH_FAILED=spawn (")
    assert "OSError" in out


def test_beacon_bin_prefers_install_sibling():
    """Resolve the CLI belonging to this install (bin/beacon sibling), not PATH.

    Guards against a shadowing `beacon` earlier on PATH launching a different
    viewer than the one that started the session.
    """
    resolved = BOARD._beacon_bin()
    assert resolved == str(REPO / "bin" / "beacon")
    assert os.path.isfile(resolved)


def test_spawn_is_detached_and_streams_to_log(monkeypatch, tmp_path):
    """Drift guard on the actual spawn: argv is `<bin> view`, detached, logged.

    `beacon view` runs a foreground server; if we ever stop detaching or start
    waiting on it, session-start would hang. stdout+stderr go to the log file
    (not a pipe) so the child can't block, and stderr is preserved for
    diagnosing a non-opening board.
    """
    calls = {}

    def fake_popen(argv, **kw):
        calls["argv"] = argv
        calls["kw"] = kw
        return object()

    monkeypatch.setattr(BOARD.subprocess, "Popen", fake_popen)
    log_fd = (tmp_path / "log").open("w")
    BOARD._spawn("/some/where/bin/beacon", log_fd)
    assert calls["argv"] == ["/some/where/bin/beacon", "view"]
    assert calls["kw"].get("start_new_session") is True
    assert calls["kw"].get("stdout") is log_fd
    assert calls["kw"].get("stderr") == BOARD.subprocess.STDOUT
    assert calls["kw"].get("stdin") == BOARD.subprocess.DEVNULL


# --- launcher <-> `beacon view` stdout contract (PR #748 review, high) --------
# The launcher reads the board URL out of beacon view's log. That is a stringly
# cross-process seam: if either producer's serving line changes wording, the
# launcher silently mis-parses (wrong URL) or degrades to UNCONFIRMED. These
# tests pin the seam against BOTH language sources so a change to either side
# fails here instead of in the field.

SERVING_PREFIX = "盤を開きました: "


def test_scan_url_anchors_to_serving_line(tmp_path):
    """_scan_url extracts ONLY the URL on beacon view's serving line, not any
    other http string that reached the merged stdout+stderr log first."""
    log = tmp_path / "view.log"
    log.write_text(
        # An unrelated URL (e.g. an error/help line) printed BEFORE the board is
        # up must not be mistaken for the board URL.
        "参考: https://github.com/kurogin23mech-source/beacon (help)\n"
        f"{SERVING_PREFIX}http://127.0.0.1:8973/\n"
        "  取得元: ローカル\n"
    )
    assert BOARD._scan_url(str(log)) == "http://127.0.0.1:8973/"


def test_scan_url_ignores_non_serving_urls(tmp_path):
    """A log with URLs but no serving line yields no URL (→ UNCONFIRMED)."""
    log = tmp_path / "view.log"
    log.write_text("エラー: https://example.com/oops was unreachable\n")
    assert BOARD._scan_url(str(log)) == ""


def test_launcher_anchor_matches_the_serving_format():
    """The launcher extracts the URL from the fixed serving-line format.

    After Go 一本化 (ms-170 e-6518) the Python serve() is gone, so the serving
    line's sole producer is the Go viewer (viewer/main.go). That Go-side pin
    lives in viewer/serving_line_test.go; here we pin the launcher half — its
    anchor regex must match a line in the canonical `盤を開きました: <url>` form.
    """
    m = BOARD._URL_RE.search("盤を開きました: http://127.0.0.1:8080/")
    assert m and m.group(1) == "http://127.0.0.1:8080/"


def test_open_webui_py_stays_deleted():
    """open-webui.py was renamed to open-board.py (PR #748). Guard against a
    revert/merge resurrecting the old file, which would give two launchers."""
    assert not (REPO / "scripts" / "open-webui.py").exists()
    assert (REPO / "scripts" / "open-board.py").exists()


# ---------------------------------------------------------------------------
# Step 1n-2: user-scoped DM catch-up filter + format (lib/dm_pending)
# ---------------------------------------------------------------------------

import dm_pending  # noqa: E402


def _ev(eid, ruid, rsid, text="hi", sender="sv-sender", created="2026-07-10T12:00:00Z",
        opened=""):
    return {
        "event_id": eid,
        "sender_session_id": sender,
        "created_at": created,
        "opened_at": opened,
        "payload": {
            "recipient_user_id": ruid,
            "recipient_session_id": rsid,
            "text": text,
        },
    }


def test_catchup_filter_keeps_only_user_scoped_self():
    events = [
        _ev("a", "u1", ""),          # keep: user-scoped, mine
        _ev("b", "u1", "sv-live"),   # drop: session-scoped
        _ev("c", "u2", ""),          # drop: another user
    ]
    rows = dm_pending.filter_user_scoped_catchup(events, "u1")
    assert [r["event_id"] for r in rows] == ["a"]


def test_catchup_filter_ignores_bad_payload():
    events = [{"event_id": "x", "payload": None},
              {"event_id": "y", "payload": "notdict"}]
    assert dm_pending.filter_user_scoped_catchup(events, "u1") == []


def test_catchup_format_empty_collapses():
    assert dm_pending.format_user_scoped_catchup([]) == ""
    assert dm_pending.format_user_scoped_catchup(None) == ""


def test_catchup_format_matches_inline_shape():
    rows = dm_pending.filter_user_scoped_catchup(
        [_ev("aaaaaaaaaaaaaa", "u1", "", text="hello there",
             sender="sv-bbbbbbbbbbbb")],
        "u1",
    )
    out = dm_pending.format_user_scoped_catchup(rows)
    lines = out.splitlines()
    assert lines[0] == "留守中に届いた DM (user-scoped catch-up):"
    assert lines[1] == "  [aaaaaaaaaaaa] from sv-bbbbbbbbb at 2026-07-10T12:00:00"
    assert lines[2] == "    hello there..."


def test_catchup_format_opened_flag_and_overflow():
    events = [_ev(f"e{i:012d}", "u1", "", opened=("t" if i == 0 else ""))
              for i in range(7)]
    rows = dm_pending.filter_user_scoped_catchup(events, "u1")
    out = dm_pending.format_user_scoped_catchup(rows)
    assert "(既読)" in out.splitlines()[1]
    assert "… 他 2 件 (`beacon bus receive --channel dm` で全文)" in out


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-v"]))
