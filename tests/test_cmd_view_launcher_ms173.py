import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import cmd_view


def test_path_binary_wins_over_bundled():
    found = cmd_view.resolve_viewer_binary(
        which=lambda name: "/usr/local/bin/beacon-view",
        install_root="/opt/beacon", system="Darwin", machine="arm64",
        is_exec=lambda p: True)
    assert found == "/usr/local/bin/beacon-view"


def test_which_is_queried_for_beacon_view():
    asked = []

    def _which(name):
        asked.append(name)
        return None

    cmd_view.resolve_viewer_binary(
        which=_which, install_root="/opt/beacon", system="Linux",
        machine="x86_64", is_exec=lambda p: False)
    assert asked == ["beacon-view"]


def test_bundled_dist_binary_is_found_when_not_on_path():
    dist = os.path.join(
        "/opt/beacon", "viewer", "dist", "beacon-view-darwin-arm64")
    found = cmd_view.resolve_viewer_binary(
        which=lambda name: None, install_root="/opt/beacon",
        system="Darwin", machine="arm64",
        is_exec=lambda p: p == dist)
    assert found == dist


def test_path_is_the_canonical_delivery_no_bundled_dir_candidate():
    cand = cmd_view._bundled_viewer_candidates("/root", "Darwin", "arm64")
    assert not any("_bundled_viewer" in c for c in cand)
    assert any(c.endswith(os.path.join(
        "viewer", "dist", "beacon-view-darwin-arm64")) for c in cand)


def test_windows_bundled_name_has_exe_suffix():
    exe = os.path.join(
        "C:\\beacon", "viewer", "dist", "beacon-view-windows-amd64.exe")
    found = cmd_view.resolve_viewer_binary(
        which=lambda name: None, install_root="C:\\beacon",
        system="Windows", machine="AMD64",
        is_exec=lambda p: p == exe)
    assert found == exe


def test_returns_none_when_nothing_found():
    found = cmd_view.resolve_viewer_binary(
        which=lambda name: None, install_root="/opt/beacon",
        system="Linux", machine="aarch64", is_exec=lambda p: False)
    assert found is None


def test_non_executable_candidate_is_skipped():
    found = cmd_view.resolve_viewer_binary(
        which=lambda name: None, install_root="/opt/beacon",
        system="Darwin", machine="arm64",
        is_exec=lambda p: False)
    assert found is None


def test_os_arch_mapping_covers_common_hosts():
    assert cmd_view._go_os_arch("Darwin", "arm64") == ("darwin", "arm64")
    assert cmd_view._go_os_arch("Darwin", "x86_64") == ("darwin", "amd64")
    assert cmd_view._go_os_arch("Linux", "aarch64") == ("linux", "arm64")
    assert cmd_view._go_os_arch("Windows", "AMD64") == ("windows", "amd64")


def test_unknown_os_arch_passes_through_lowercased():
    assert cmd_view._go_os_arch("Plan9", "sparc") == ("plan9", "sparc")


def test_viewer_argv_maps_flags():
    argv = cmd_view.viewer_argv(
        "/usr/local/bin/beacon-view", project_root=".", port=7377,
        host="127.0.0.1", expose=False, no_open=False)
    assert argv == ["/usr/local/bin/beacon-view", "--path", ".",
                    "--port", "7377", "--host", "127.0.0.1"]


def test_viewer_argv_carries_expose_and_no_open():
    argv = cmd_view.viewer_argv(
        "/bin/beacon-view", project_root="/proj", port=8000,
        host="0.0.0.0", expose=True, no_open=True)
    assert "--expose" in argv
    assert "--no-open" in argv
    assert argv[argv.index("--host") + 1] == "0.0.0.0"
    assert argv[argv.index("--port") + 1] == "8000"


def test_project_root_defaults_to_cwd(monkeypatch):
    monkeypatch.delenv("BEACON_PROJECT_FILE", raising=False)
    assert cmd_view._project_root() == "."


def test_project_root_follows_beacon_project_file(monkeypatch):
    monkeypatch.setenv(
        "BEACON_PROJECT_FILE", "/home/me/proj/.beacon/project.json")
    assert cmd_view._project_root() == "/home/me/proj"


def test_fallback_notice_advises_upgrade_not_source_build():
    notice = cmd_view.FALLBACK_NOTICE
    assert "beacon-view" in notice
    assert "upgrade" in notice.lower()
    assert "beacon-ai" in notice or "brew upgrade" in notice
    assert "e-6476" not in notice
    assert "暫定" not in notice


def test_fallback_notice_is_encodable_on_windows_legacy_codepage():
    try:
        cmd_view.FALLBACK_NOTICE.encode("cp932")
    except UnicodeEncodeError as e:
        raise AssertionError(f"cp932 で出せない文字が案内にある: {e}")


def test_exec_failed_notice_distinguishes_from_not_found():
    notice = cmd_view.exec_failed_notice("/usr/local/bin/beacon-view",
                                         OSError("Exec format error"))
    assert "/usr/local/bin/beacon-view" in notice
    assert "Exec format error" in notice
    assert "見つからない" not in notice
    assert "起動できませんでした" in notice


def test_exec_failed_notice_is_encodable_on_windows_legacy_codepage():
    try:
        cmd_view.exec_failed_notice("C:\\beacon-view.exe",
                                    OSError("boom")).encode("cp932")
    except UnicodeEncodeError as e:
        raise AssertionError(f"cp932 で出せない文字が案内にある: {e}")


class _ExecCalled(Exception):
    def __init__(self, argv):
        self.argv = argv


def _wire(monkeypatch, *, binary, execv_error=None):
    calls = {"execv": None, "printed": [], "streams": []}

    monkeypatch.setattr(cmd_view, "resolve_viewer_binary",
                        lambda **kw: binary)

    def _fake_execv(path, argv):
        calls["execv"] = (path, argv)
        if execv_error is not None:
            raise execv_error
        raise _ExecCalled(argv)

    monkeypatch.setattr(cmd_view.os, "execv", _fake_execv)
    monkeypatch.setattr(cmd_view, "build_view", lambda *a, **k: {"ok": True})
    monkeypatch.setattr(cmd_view, "_project_root", lambda: ".")
    monkeypatch.setattr(cmd_view, "viewer_handshake",
                        lambda binary, expected, **kw: (True, expected))
    monkeypatch.setattr(cmd_view, "binary_freshness",
                        lambda binary, **kw: ("fresh", ""))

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


def _clear_view_env(monkeypatch):
    for k in ("BEACON_JSON", "BEACON_VIEW_PORT", "BEACON_VIEW_NO_OPEN",
              "BEACON_VIEW_HOST", "BEACON_VIEW_EXPOSE",
              "BEACON_VIEW_SKIP_HANDSHAKE", "BEACON_PROJECT_FILE"):
        monkeypatch.delenv(k, raising=False)


def test_json_mode_does_not_delegate(monkeypatch):
    _clear_view_env(monkeypatch)
    monkeypatch.setenv("BEACON_JSON", "1")
    calls = _wire(monkeypatch, binary="/x/beacon-view")
    cmd_view.cmd_view()
    assert calls["execv"] is None


def test_binary_found_delegates_via_execv(monkeypatch):
    _clear_view_env(monkeypatch)
    calls = _wire(monkeypatch, binary="/x/beacon-view")
    try:
        cmd_view.cmd_view()
    except _ExecCalled as e:
        assert e.argv[0] == "/x/beacon-view"
        assert "--path" in e.argv
    else:
        raise AssertionError("execv に委譲していない")
    assert any("委譲します" in line for line in calls["printed"])


def test_exec_failure_exits_with_notice(monkeypatch):
    import pytest
    _clear_view_env(monkeypatch)
    calls = _wire(monkeypatch, binary="/x/beacon-view",
                  execv_error=OSError("Exec format error"))
    with pytest.raises(SystemExit) as ei:
        cmd_view.cmd_view()
    assert calls["execv"] is not None
    assert "起動できませんでした" in str(ei.value)


def test_failed_handshake_refuses_delegation(monkeypatch):
    import pytest
    _clear_view_env(monkeypatch)
    calls = _wire(monkeypatch, binary="/x/beacon-view")
    monkeypatch.setattr(cmd_view, "viewer_handshake",
                        lambda binary, expected, **kw: (False, "版が食い違っています"))
    with pytest.raises(SystemExit) as ei:
        cmd_view.cmd_view()
    assert calls["execv"] is None
    assert "版握手に失敗" in str(ei.value)


def test_skip_handshake_env_bypasses(monkeypatch):
    _clear_view_env(monkeypatch)
    calls = _wire(monkeypatch, binary="/x/beacon-view")

    def _boom(*a, **kw):
        raise AssertionError("skip 指定時に握手が呼ばれた")

    monkeypatch.setattr(cmd_view, "viewer_handshake", _boom)
    monkeypatch.setenv("BEACON_VIEW_SKIP_HANDSHAKE", "1")
    try:
        cmd_view.cmd_view()
    except _ExecCalled:
        pass
    else:
        raise AssertionError("execv に委譲していない")
    assert calls["execv"] is not None


def test_binary_absent_exits_with_notice(monkeypatch):
    import pytest
    _clear_view_env(monkeypatch)
    calls = _wire(monkeypatch, binary=None)
    with pytest.raises(SystemExit) as ei:
        cmd_view.cmd_view()
    assert calls["execv"] is None
    assert "見つかり" in str(ei.value)


_VIEWER_DIR = os.path.join(os.path.dirname(__file__), "..", "viewer")


def test_bundled_dist_name_matches_build_sh():
    with open(os.path.join(_VIEWER_DIR, "build.sh"), encoding="utf-8") as f:
        build = f.read()
    assert 'NAME="beacon-view"' in build, \
        "build.sh の出力名が変わった。_bundled_viewer_candidates の dist 名も直すこと"
    assert "$NAME-$os-$arch$ext" in build, \
        "build.sh の dist 命名規約が変わった。resolver 側の写しを同期すること"
    cand = cmd_view._bundled_viewer_candidates("/root", "Darwin", "arm64")
    assert any(c.endswith(os.path.join(
        "viewer", "dist", "beacon-view-darwin-arm64")) for c in cand)


def test_viewer_argv_flags_exist_in_go_main():
    with open(os.path.join(_VIEWER_DIR, "main.go"), encoding="utf-8") as f:
        main_go = f.read()
    defined = set(re.findall(r'flag\.\w+\(\s*"([\w-]+)"', main_go))
    assert defined, "main.go から flag 定義を 1 つも抽出できていない (抽出正規表現が古い?)"
    argv = cmd_view.viewer_argv("beacon-view", project_root=".", port=7377,
                                host="127.0.0.1", expose=True, no_open=True)
    flags = {a[2:] for a in argv if a.startswith("--")}
    assert flags, "viewer_argv がフラグを 1 つも組んでいない"
    missing = flags - defined
    assert not missing, (
        f"viewer_argv が渡す {sorted('--' + f for f in missing)} が Go 版 main.go の "
        f"flag 定義に無い (改名 drift)。main.go 定義済み: {sorted(defined)}")
