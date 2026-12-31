import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import cmd_view
import view_model


def _project():
    return {
        "name": "Beacon",
        "objective": "AI 開発の進捗を透明化する",
        "summary": "直近: 手元ビューワーに着手",
        "profession": "dev",
        "milestones": [
            {"id": "ms-1", "status": "done", "label": "ms-1", "entries": []},
            {"id": "ms-2", "status": "in_progress", "label": "ms-2",
             "entries": [{"id": "e-1", "type": "task", "status": "todo",
                          "description": "e-1"}]},
        ],
    }


class _FakeStore:
    def __init__(self, *, cloud=False, docs=None):
        self._cloud = cloud
        self._docs = docs if docs is not None else []
        self.project_id = "beacon-test" if cloud else ""

    def load_project(self):
        return _project()

    def is_cloud(self):
        return self._cloud

    def list_documents(self):
        return self._docs


def test_build_view_is_the_view_schema():
    board = cmd_view.build_view(_FakeStore(), sessions=[])
    assert board["schema_version"] == view_model.SCHEMA_VERSION
    assert board["project"]["name"] == "Beacon"
    assert [t["id"] for t in board["targets"]] == ["ms-1", "ms-2"]
    assert board["progress"] == {"total": 2, "done": 1, "open": 1}


def test_board_carries_no_source_trace_outside_source():
    board = cmd_view.build_view(_FakeStore(cloud=True), sessions=[])
    rest = {k: v for k, v in board.items() if k != "source"}
    blob = repr(rest)
    assert "beacon-test" not in blob
    assert "cloud" not in blob


def test_local_and_cloud_produce_the_same_board():
    local = cmd_view.build_view(_FakeStore(cloud=False), sessions=[])
    cloud = cmd_view.build_view(_FakeStore(cloud=True), sessions=[])
    assert {k: v for k, v in local.items() if k != "source"} \
        == {k: v for k, v in cloud.items() if k != "source"}


def test_documents_failure_does_not_break_the_board():
    class _BrokenDocs(_FakeStore):
        def list_documents(self):
            raise RuntimeError("読めません")

    view = cmd_view.build_view(_BrokenDocs(), sessions=[])
    assert view["documents"] == []
    assert len(view["targets"]) == 2


def test_local_store_has_no_session_roster():
    view = cmd_view.build_view(_FakeStore(cloud=False))
    assert view["sessions"] == []


def test_sessions_can_be_injected_so_the_board_does_not_reach_the_network():
    given = [{
        "session_id": "sv-1", "actor": {"email": "a@example.com"},
        "agent": {"kind": "claude-code"}, "live": True,
    }]
    view = cmd_view.build_view(_FakeStore(cloud=True), sessions=given)
    assert [s["id"] for s in view["sessions"]] == ["sv-1"]


def test_python_simple_board_is_removed():
    for gone in ("serve", "PAGE", "_handler_class", "_pick_port",
                 "_is_loopback"):
        assert not hasattr(cmd_view, gone), \
            f"撤去したはずの Python 素朴盤 {gone} が cmd_view に復活している"


class _FakeProc:
    def __init__(self, returncode=0, stdout=""):
        self.returncode = returncode
        self.stdout = stdout


class TestViewerHandshake:
    def test_matching_version_passes(self):
        ok, detail = cmd_view.viewer_handshake(
            "/x/beacon-view", "0.63.4",
            run=lambda argv: _FakeProc(0, "beacon-view 0.63.4\n"))
        assert ok and detail == "0.63.4"

    def test_dev_build_passes_and_is_named(self):
        ok, detail = cmd_view.viewer_handshake(
            "/x/beacon-view", "0.63.4",
            run=lambda argv: _FakeProc(0, "beacon-view dev\n"))
        assert ok and detail == "dev"

    def test_version_mismatch_is_refused(self):
        ok, detail = cmd_view.viewer_handshake(
            "/x/beacon-view", "0.63.4",
            run=lambda argv: _FakeProc(0, "beacon-view 0.60.0\n"))
        assert not ok
        assert "0.60.0" in detail and "0.63.4" in detail

    def test_pre_handshake_binary_is_refused(self):
        ok, detail = cmd_view.viewer_handshake(
            "/x/beacon-view", "0.63.4",
            run=lambda argv: _FakeProc(2, ""))
        assert not ok and "応答しません" in detail

    def test_unrunnable_binary_is_refused(self):
        def _boom(argv):
            raise OSError("exec format error")
        ok, detail = cmd_view.viewer_handshake("/x/beacon-view", "0.63.4", run=_boom)
        assert not ok and "実行できません" in detail

    def test_garbage_output_is_refused(self):
        ok, detail = cmd_view.viewer_handshake(
            "/x/beacon-view", "0.63.4",
            run=lambda argv: _FakeProc(0, "something else\n"))
        assert not ok


class TestNonstandardProjectFileGuard:
    def test_unset_is_fine(self, monkeypatch):
        monkeypatch.delenv("BEACON_PROJECT_FILE", raising=False)
        assert cmd_view.nonstandard_project_file_notice() is None

    def test_standard_layout_is_fine(self, monkeypatch):
        monkeypatch.setenv("BEACON_PROJECT_FILE", "/Users/x/p/.beacon/project.json")
        assert cmd_view.nonstandard_project_file_notice() is None

    def test_nonstandard_path_is_refused_with_guidance(self, monkeypatch):
        monkeypatch.setenv("BEACON_PROJECT_FILE", "/tmp/sandbox/custom.json")
        notice = cmd_view.nonstandard_project_file_notice()
        assert notice is not None
        assert "--json" in notice and "/tmp/sandbox/custom.json" in notice

    def test_nonstandard_dirname_is_refused(self, monkeypatch):
        monkeypatch.setenv("BEACON_PROJECT_FILE", "/tmp/s/beacon2/project.json")
        assert cmd_view.nonstandard_project_file_notice() is not None
