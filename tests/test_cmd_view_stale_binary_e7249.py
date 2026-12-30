import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import cmd_view


def test_go_sources_and_build_inputs_are_watched():
    for name in ("main.go", "jump.go", "page.html", "go.mod", "go.sum"):
        assert cmd_view._is_viewer_source(name), name


def test_test_sources_are_not_watched():
    for name in ("jump_test.go", "send_test.go", "cloud_test.go"):
        assert not cmd_view._is_viewer_source(name), name


def test_unrelated_files_are_not_watched():
    for name in ("README.md", "build.sh", "dist", "beacon-view"):
        assert not cmd_view._is_viewer_source(name), name


def _dir_with(tmp_path, files):
    d = tmp_path / "viewer"
    d.mkdir(exist_ok=True)
    for name, mtime in files.items():
        f = d / name
        f.write_text("x", encoding="utf-8")
        os.utime(f, (mtime, mtime))
    return str(d)


def test_newest_source_picks_the_latest(tmp_path):
    d = _dir_with(tmp_path, {"main.go": 1000, "jump.go": 3000,
                             "page.html": 2000})
    assert cmd_view.newest_viewer_source(d) == (3000, "jump.go")


def test_newest_source_ignores_test_files(tmp_path):
    d = _dir_with(tmp_path, {"main.go": 1000, "jump_test.go": 9999})
    assert cmd_view.newest_viewer_source(d) == (1000, "main.go")


def test_newest_source_is_none_without_sources(tmp_path):
    d = _dir_with(tmp_path, {"README.md": 1000})
    assert cmd_view.newest_viewer_source(d) is None


def test_newest_source_is_none_without_directory(tmp_path):
    assert cmd_view.newest_viewer_source(str(tmp_path / "nope")) is None


def test_newest_source_reaches_into_subdirectories(tmp_path):
    d = _dir_with(tmp_path, {"main.go": 1000})
    sub = tmp_path / "viewer" / "internal"
    sub.mkdir(parents=True, exist_ok=True)
    f = sub / "extra.go"
    f.write_text("x", encoding="utf-8")
    os.utime(f, (5000, 5000))
    newest = cmd_view.newest_viewer_source(d)
    assert newest is not None
    assert newest[0] == 5000
    assert "extra.go" in newest[1]
    assert "internal" in newest[1]


def test_nested_source_newer_than_binary_is_stale(tmp_path):
    d = _dir_with(tmp_path, {"main.go": 1000})
    sub = tmp_path / "viewer" / "internal"
    sub.mkdir(parents=True, exist_ok=True)
    f = sub / "extra.go"
    f.write_text("x", encoding="utf-8")
    os.utime(f, (5000, 5000))
    verdict, detail = cmd_view.binary_freshness(_binary(tmp_path, 2000),
                                                viewer_dir=d)
    assert verdict == "stale"
    assert "extra.go" in detail


def test_testdata_go_files_are_not_sources(tmp_path):
    d = _dir_with(tmp_path, {"main.go": 1000})
    td = tmp_path / "viewer" / "testdata"
    td.mkdir(parents=True, exist_ok=True)
    f = td / "fixture.go"
    f.write_text("x", encoding="utf-8")
    os.utime(f, (9999, 9999))
    assert cmd_view.newest_viewer_source(d) == (1000, "main.go")
    assert cmd_view.binary_freshness(_binary(tmp_path, 2000),
                                     viewer_dir=d)[0] == "fresh"


def test_built_binary_is_not_a_source_by_name(tmp_path):
    d = _dir_with(tmp_path, {"main.go": 1000})
    stray = tmp_path / "viewer" / "beacon-view-darwin-arm64"
    stray.write_text("x", encoding="utf-8")
    os.utime(stray, (9999, 9999))
    assert cmd_view.newest_viewer_source(d) == (1000, "main.go")


def _binary(tmp_path, mtime):
    b = tmp_path / "beacon-view"
    b.write_text("x", encoding="utf-8")
    os.utime(b, (mtime, mtime))
    return str(b)


def test_source_newer_than_binary_is_stale(tmp_path):
    d = _dir_with(tmp_path, {"jump.go": 5000})
    verdict, detail = cmd_view.binary_freshness(_binary(tmp_path, 1000),
                                                viewer_dir=d)
    assert verdict == "stale"
    assert "jump.go" in detail


def test_binary_newer_than_source_is_fresh(tmp_path):
    d = _dir_with(tmp_path, {"jump.go": 1000})
    assert cmd_view.binary_freshness(_binary(tmp_path, 5000),
                                     viewer_dir=d)[0] == "fresh"


def test_equal_mtime_is_fresh(tmp_path):
    d = _dir_with(tmp_path, {"jump.go": 1000})
    assert cmd_view.binary_freshness(_binary(tmp_path, 1000),
                                     viewer_dir=d)[0] == "fresh"


def test_missing_sources_is_unknown_not_fresh(tmp_path):
    d = _dir_with(tmp_path, {"README.md": 1000})
    verdict, detail = cmd_view.binary_freshness(_binary(tmp_path, 1000),
                                                viewer_dir=d)
    assert verdict == "unknown"
    assert "配布版" in detail


def test_unreadable_binary_is_unknown(tmp_path):
    d = _dir_with(tmp_path, {"jump.go": 5000})
    verdict, _ = cmd_view.binary_freshness(str(tmp_path / "nope"),
                                           viewer_dir=d)
    assert verdict == "unknown"


def test_version_handshake_passes_on_same_version_staleness():
    ok, detail = cmd_view.viewer_handshake(
        "/x/beacon-view", "0.65.0",
        run=lambda argv: type("P", (), {
            "returncode": 0, "stdout": "beacon-view 0.65.0", "stderr": ""})())
    assert ok is True
    assert detail == "0.65.0"
    verdict, _ = cmd_view.binary_freshness(
        "/x/beacon-view",
        viewer_dir="/x/viewer",
        newest_source=lambda d: (5000.0, "jump.go"),
        getmtime=lambda p: 1000.0)
    assert verdict == "stale"


def test_notice_names_both_rebuild_and_process_replacement():
    text = cmd_view.stale_binary_notice("/x/beacon-view", "detail")
    assert "build.sh" in text
    assert "終了" in text
    assert "BEACON_VIEW_SKIP_STALENESS_CHECK" in text
    assert "BEACON_VIEW_SKIP_HANDSHAKE=1" not in text
    assert "e-7249" in text


def test_notice_puts_stopping_before_rebuilding():
    text = cmd_view.stale_binary_notice("/x/beacon-view", "detail")
    assert text.index("終了") < text.index("build.sh"), (
        "止める手順が建て直しより後にある (従うと実行ファイルが壊れる)")


def test_notice_is_encodable_on_windows_legacy_codepage():
    try:
        cmd_view.stale_binary_notice("C:/x/beacon-view.exe",
                                     "detail").encode("cp932")
    except UnicodeEncodeError as e:
        raise AssertionError(f"cp932 で出せない文字が案内にある: {e}")


class _ExecCalled(Exception):
    def __init__(self, argv):
        self.argv = argv


def _wire(monkeypatch, *, freshness):
    calls = {"execv": None, "printed": [], "streams": []}
    for k in ("BEACON_JSON", "BEACON_VIEW_PORT", "BEACON_VIEW_NO_OPEN",
              "BEACON_VIEW_HOST", "BEACON_VIEW_EXPOSE",
              "BEACON_VIEW_SKIP_HANDSHAKE", "BEACON_PROJECT_FILE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(cmd_view, "resolve_viewer_binary",
                        lambda **kw: "/x/beacon-view")
    monkeypatch.setattr(cmd_view, "_project_root", lambda: ".")
    monkeypatch.setattr(cmd_view, "viewer_handshake",
                        lambda binary, expected, **kw: (True, expected))
    monkeypatch.setattr(cmd_view, "binary_freshness",
                        lambda binary, **kw: freshness)

    def _fake_execv(path, argv):
        calls["execv"] = (path, argv)
        raise _ExecCalled(argv)

    monkeypatch.setattr(cmd_view.os, "execv", _fake_execv)
    import builtins
    real_print = builtins.print

    def _record_print(*a, **k):
        if not a:
            return real_print(*a, **k)
        text = " ".join(str(x) for x in a)
        target = k.get("file")
        if target is sys.stderr:
            stream = "stderr"
        elif target is None or target is sys.stdout:
            stream = "stdout"
        else:
            stream = getattr(target, "name", repr(target))
        calls["printed"].append(text)
        calls["streams"].append((stream, text))

    monkeypatch.setattr(builtins, "print", _record_print)
    return calls


def test_stale_binary_refuses_delegation(monkeypatch):
    calls = _wire(monkeypatch, freshness=("stale", "jump.go が新しい"))
    with pytest.raises(SystemExit) as ei:
        cmd_view.cmd_view()
    assert calls["execv"] is None
    assert "手元のソースより古い" in str(ei.value)
    assert "jump.go が新しい" in str(ei.value)


def test_fresh_binary_delegates(monkeypatch):
    calls = _wire(monkeypatch, freshness=("fresh", ""))
    with pytest.raises(_ExecCalled):
        cmd_view.cmd_view()
    assert calls["execv"] is not None


def test_unknown_freshness_delegates(monkeypatch):
    calls = _wire(monkeypatch, freshness=("unknown", "配布版"))
    with pytest.raises(_ExecCalled):
        cmd_view.cmd_view()
    assert calls["execv"] is not None


def test_skip_env_still_reports_staleness(monkeypatch):
    calls = _wire(monkeypatch, freshness=("stale", "jump.go が新しい"))
    monkeypatch.setenv("BEACON_VIEW_SKIP_STALENESS_CHECK", "1")
    with pytest.raises(_ExecCalled):
        cmd_view.cmd_view()
    assert calls["execv"] is not None
    assert any("古いです" in line for line in calls["printed"])


def test_staleness_warning_goes_to_stderr_not_stdout(monkeypatch):
    calls = _wire(monkeypatch, freshness=("stale", "jump.go が新しい"))
    monkeypatch.setenv("BEACON_VIEW_SKIP_STALENESS_CHECK", "1")
    with pytest.raises(_ExecCalled):
        cmd_view.cmd_view()
    on_stderr = [t for s, t in calls["streams"] if s == "stderr"]
    on_stdout = [t for s, t in calls["streams"] if s == "stdout"]
    assert any("古いです" in t for t in on_stderr), (
        f"古い事実が stderr に出ていない: {calls['streams']}")
    assert not any("古いです" in t for t in on_stdout), (
        f"診断が stdout に漏れている: {on_stdout}")


def test_version_handshake_skip_does_not_downgrade_staleness(monkeypatch):
    calls = _wire(monkeypatch, freshness=("stale", "jump.go が新しい"))
    monkeypatch.setenv("BEACON_VIEW_SKIP_HANDSHAKE", "1")
    with pytest.raises(SystemExit) as ei:
        cmd_view.cmd_view()
    assert calls["execv"] is None
    assert "手元のソースより古い" in str(ei.value)


def test_skip_env_does_not_silence_freshness_check(monkeypatch):
    seen = []
    calls = _wire(monkeypatch, freshness=("fresh", ""))
    monkeypatch.setattr(cmd_view, "binary_freshness",
                        lambda binary, **kw: (seen.append(binary),
                                              ("fresh", ""))[1])
    monkeypatch.setenv("BEACON_VIEW_SKIP_STALENESS_CHECK", "1")
    with pytest.raises(_ExecCalled):
        cmd_view.cmd_view()
    assert seen == ["/x/beacon-view"]
    assert calls["execv"] is not None


def test_inversion_harness_is_wired():
    import subprocess

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    script = os.path.join(root, "scripts",
                          "invert-stale-viewer-guard-e7249.py")
    assert os.path.isfile(script), f"反転ハーネスがありません: {script}"
    proc = subprocess.run([sys.executable, script], cwd=root,
                          capture_output=True, text=True, timeout=900)
    assert proc.returncode == 0, (
        "機構を外してもどのテストも赤くならない箇所があります:\n"
        f"{proc.stdout[-4000:]}\n{proc.stderr[-2000:]}")
