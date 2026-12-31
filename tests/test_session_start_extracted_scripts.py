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
    assert band.startswith("⚠ この cwd は「送信専用」の恐れ")
    assert "detail: NO_MCP_JSON" in band
    assert "beacon channel install" in band


def test_mcp_warning_band_empty_for_ok_and_unknown():
    assert MCP.format_warning("OK") == ""
    assert MCP.format_warning("UNKNOWN") == ""


BOARD = _load_script("open-board.py")


def _fake_spawn_writing(url_line, *, rc_seq=(None, None)):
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
    monkeypatch.chdir(tmp_path)
    log = tmp_path / "view.log"
    monkeypatch.setattr(
        BOARD, "_spawn",
        _fake_spawn_writing("盤を開きました: http://127.0.0.1:8973/\n"),
    )
    marker = BOARD.launch_and_observe("/bin/beacon", str(log))
    assert marker == "VIEWER_URL=http://127.0.0.1:8973/"
    assert "beacon-ai.dev" not in marker
    assert "WEBUI_URL" not in marker and "DESKTOP_LAUNCHED" not in marker


def test_view_reports_failure_when_child_dies(tmp_path, monkeypatch):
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
    monkeypatch.chdir(tmp_path)
    log = tmp_path / "view.log"
    monkeypatch.setattr(
        BOARD, "_spawn", _fake_spawn_writing(None, rc_seq=(None, None, None)),
    )
    marker = BOARD.launch_and_observe(
        "/bin/beacon", str(log), wait_seconds=0.05, poll_interval=0.01
    )
    assert marker.startswith("VIEWER_LAUNCH_UNCONFIRMED=alive")
    assert "log:" in marker
    assert "=" in marker.split(" ", 1)[0]
    assert not marker.startswith("VIEWER_URL")


def test_cloud_container_does_not_try_to_open_a_board(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_REMOTE", "true")
    monkeypatch.setattr(BOARD, "launch_and_observe", lambda *_a: pytest.fail("起動を試した"))
    assert BOARD.main() == 0
    assert capsys.readouterr().out == "VIEWER_SKIPPED=cloud\n"


def test_view_reports_spawn_failure_inline(tmp_path, monkeypatch, capsys):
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
    resolved = BOARD._beacon_bin()
    assert resolved == str(REPO / "bin" / "beacon")
    assert os.path.isfile(resolved)


def test_spawn_is_detached_and_streams_to_log(monkeypatch, tmp_path):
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


SERVING_PREFIX = "盤を開きました: "


def test_scan_url_anchors_to_serving_line(tmp_path):
    log = tmp_path / "view.log"
    log.write_text(
        "参考: https://github.com/kurogin23mech-source/beacon (help)\n"
        f"{SERVING_PREFIX}http://127.0.0.1:8973/\n"
        "  取得元: ローカル\n"
    )
    assert BOARD._scan_url(str(log)) == "http://127.0.0.1:8973/"


def test_scan_url_ignores_non_serving_urls(tmp_path):
    log = tmp_path / "view.log"
    log.write_text("エラー: https://example.com/oops was unreachable\n")
    assert BOARD._scan_url(str(log)) == ""


def test_launcher_anchor_matches_the_serving_format():
    m = BOARD._URL_RE.search("盤を開きました: http://127.0.0.1:8080/")
    assert m and m.group(1) == "http://127.0.0.1:8080/"


def test_open_webui_py_stays_deleted():
    assert not (REPO / "scripts" / "open-webui.py").exists()
    assert (REPO / "scripts" / "open-board.py").exists()


import dm_pending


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
        _ev("a", "u1", ""),
        _ev("b", "u1", "sv-live"),
        _ev("c", "u2", ""),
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
