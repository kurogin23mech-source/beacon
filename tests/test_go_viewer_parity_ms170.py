import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

import pytest

REPO = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(REPO, "lib"))

VIEWER_DIR = os.path.join(REPO, "viewer")
PROJECT_JSON = os.path.join(REPO, ".beacon", "project.json")

FIXTURE_DIR = os.path.join(REPO, "tests", "fixtures", "viewer_parity")
FIXTURE_JSON = os.path.join(FIXTURE_DIR, "project.json")
GOLDEN_JSON = os.path.join(FIXTURE_DIR, "board.golden.json")


def _go_binary():
    for name in ("viewer.exe", "viewer"):
        path = os.path.join(VIEWER_DIR, name)
        if os.path.exists(path):
            return path
    go = shutil.which("go")
    if not go:
        return None
    out = os.path.join(VIEWER_DIR, "viewer.exe" if os.name == "nt" else "viewer")
    proc = subprocess.run([go, "build", "-o", out, "./..."],
                          cwd=VIEWER_DIR, capture_output=True)
    return out if proc.returncode == 0 else None


BINARY = _go_binary()

needs_go_only = pytest.mark.skipif(
    BINARY is None,
    reason="Go 版ビューワーが無い環境",
)

needs_go = pytest.mark.skipif(
    BINARY is None or not os.path.exists(PROJECT_JSON),
    reason="Go 版ビューワー、またはローカルのプロジェクトデータが無い環境",
)


def _go_board(path):
    proc = subprocess.run([BINARY, "--path", path, "--json"],
                          capture_output=True)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    board = json.loads(proc.stdout.decode("utf-8"))
    board.pop("unsupported", None)
    board.pop("local_sessions", None)
    return board


def _python_board(project_json):
    import store_local
    import view_model
    data = store_local.LocalStore(project_json).load_project()
    return view_model.build_board_view(data, source=view_model.SOURCE_LOCAL)


def test_python_board_matches_golden():
    with open(GOLDEN_JSON, encoding="utf-8") as f:
        golden = json.load(f)
    assert _python_board(FIXTURE_JSON) == golden


@needs_go_only
def test_go_board_matches_golden():
    with open(GOLDEN_JSON, encoding="utf-8") as f:
        golden = json.load(f)
    assert _go_board(FIXTURE_DIR) == golden


@needs_go_only
def test_go_and_python_produce_the_same_board_from_json():
    go = _go_board(FIXTURE_DIR)
    py = _python_board(FIXTURE_JSON)
    assert go == py


@needs_go_only
def test_go_reads_sqlite_and_json_identically():
    import store_local
    import store_sqlite

    tmp = tempfile.mkdtemp()
    try:
        project_json = os.path.join(tmp, "project.json")
        shutil.copy(FIXTURE_JSON, project_json)
        data = store_local.LocalStore(project_json).load_project()
        store_sqlite.SqliteStore(project_json).populate_if_empty(data)
        assert os.path.exists(os.path.join(tmp, "project.db")), "SQLite が作られていない"

        from_sqlite = _go_board(tmp)
        from_json = _go_board(FIXTURE_DIR)
        assert from_sqlite == from_json
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@needs_go_only
def test_target_order_is_numeric_not_lexicographic():
    ids = [t["id"] for t in _go_board(FIXTURE_DIR)["targets"]]
    numeric = [int(i.split("-")[1]) for i in ids
               if i.startswith("ms-") and i.split("-")[1].isdigit()]
    assert numeric == sorted(numeric), "対象の並びが数の順になっていない"


@needs_go
def test_unsupported_target_classes_are_announced_not_hidden():
    proc = subprocess.run([BINARY, "--path", os.path.join(REPO, "."), "--json"],
                          capture_output=True)
    board = json.loads(proc.stdout.decode("utf-8"))
    unsupported = board.get("unsupported")
    assert unsupported is not None, "未対応クラスがあるのに通知されていない"
    assert unsupported["target_class_count"] >= 1
    assert unsupported["target_class_names"], "何が未対応なのか名前が出ていない"


@needs_go
def test_viewer_does_not_modify_the_data():
    import store_local
    import store_sqlite

    tmp = tempfile.mkdtemp()
    try:
        project_json = os.path.join(tmp, "project.json")
        shutil.copy(PROJECT_JSON, project_json)
        data = store_local.LocalStore(project_json).load_project()
        store_sqlite.SqliteStore(project_json).populate_if_empty(data)

        data_files = ("project.db", "project.json")

        def snapshot():
            out = {}
            for name in data_files:
                path = os.path.join(tmp, name)
                if os.path.exists(path):
                    with open(path, "rb") as f:
                        out[name] = hashlib.sha256(f.read()).hexdigest()
            return out

        before = snapshot()
        _go_board(tmp)
        after = snapshot()

        assert before == after, "ビューワーがデータを書き換えている"
        assert before, "確かめる対象のデータが無い (試験の前提が崩れている)"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@needs_go
def test_finds_beacon_from_a_subdirectory():
    proc = subprocess.run([BINARY, "--json"], cwd=VIEWER_DIR, capture_output=True)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    board = json.loads(proc.stdout.decode("utf-8"))
    assert board["targets"], "上にさかのぼって .beacon を見つけられていない"


@needs_go
def test_missing_project_explains_what_to_do():
    tmp = tempfile.mkdtemp()
    try:
        proc = subprocess.run([BINARY, "--path", tmp, "--json"],
                              capture_output=True)
        assert proc.returncode != 0, "見つからないのに成功として終わっている"
        msg = proc.stderr.decode("utf-8", "replace")
        assert "見つかりません" in msg
        assert "--path" in msg, "次に何をすればよいかが書かれていない"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@needs_go
def test_starts_and_offers_a_choice_when_no_project_is_found():
    import socket
    import time
    import urllib.error
    import urllib.request

    tmp = tempfile.mkdtemp()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    proc = subprocess.Popen(
        [BINARY, "--path", tmp, "--no-open", "--port", str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/api/state", timeout=1)
                break
            except Exception:
                time.sleep(0.1)

        state = json.loads(
            urllib.request.urlopen(base + "/api/state", timeout=5).read())
        assert state["has_project"] is False
        assert state["cwd"], "どこを探したのかが伝わらない"
        assert state["cloud_available"] is True
        assert "cloud_signed_in" in state

        try:
            urllib.request.urlopen(base + "/api/board", timeout=5)
            raise AssertionError("プロジェクト未選択なのに盤が返っている")
        except urllib.error.HTTPError as e:
            assert e.code == 404
            assert "選ばれていません" in e.read().decode("utf-8")

        body = json.dumps({"path": os.path.abspath(REPO)}).encode("utf-8")
        req = urllib.request.Request(
            base + "/api/open", data=body,
            headers={"Content-Type": "application/json"})
        assert json.loads(urllib.request.urlopen(req, timeout=10).read())["ok"]

        board = json.loads(
            urllib.request.urlopen(base + "/api/board", timeout=10).read())
        assert board["targets"], "開いた後も盤が空のまま"
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        shutil.rmtree(tmp, ignore_errors=True)


@needs_go
def test_bad_path_is_refused_with_a_reason():
    import socket
    import time
    import urllib.error
    import urllib.request

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    proc = subprocess.Popen(
        [BINARY, "--path", REPO, "--no-open", "--port", str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/api/board", timeout=1)
                break
            except Exception:
                time.sleep(0.1)

        body = json.dumps({"path": "Z:/存在しない場所"}).encode("utf-8")
        req = urllib.request.Request(
            base + "/api/open", data=body,
            headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=5)
            raise AssertionError("開けない場所が受け入れられている")
        except urllib.error.HTTPError as e:
            assert e.code == 400
            assert "見つかりません" in e.read().decode("utf-8")

        board = json.loads(
            urllib.request.urlopen(base + "/api/board", timeout=10).read())
        assert board["targets"], "失敗した切り替えで元の盤が壊れている"
    finally:
        proc.terminate()
        proc.wait(timeout=10)


@needs_go
def test_can_switch_projects_while_one_is_open():
    import socket
    import time
    import urllib.request

    import store_local
    import store_sqlite

    other = tempfile.mkdtemp()
    beacon_dir = os.path.join(other, ".beacon")
    os.makedirs(beacon_dir)
    with open(os.path.join(beacon_dir, "project.json"), "w", encoding="utf-8") as f:
        json.dump({
            "name": "別のプロジェクト", "objective": "切り替えの確認",
            "profession": "dev",
            "milestones": [{"id": "ms-1", "label": "最初の一歩",
                            "status": "in_progress", "entries": []}],
        }, f, ensure_ascii=False)

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    proc = subprocess.Popen(
        [BINARY, "--path", REPO, "--no-open", "--port", str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/api/board", timeout=1)
                break
            except Exception:
                time.sleep(0.1)

        first = json.loads(
            urllib.request.urlopen(base + "/api/board", timeout=10).read())
        assert first["project"]["name"] == "Beacon"

        state = json.loads(
            urllib.request.urlopen(base + "/api/state", timeout=5).read())
        assert state["has_project"] is True
        assert state["path"], "開いている場所が分からない"

        body = json.dumps({"path": other}).encode("utf-8")
        req = urllib.request.Request(
            base + "/api/open", data=body,
            headers={"Content-Type": "application/json"})
        assert json.loads(urllib.request.urlopen(req, timeout=10).read())["ok"]

        second = json.loads(
            urllib.request.urlopen(base + "/api/board", timeout=10).read())
        assert second["project"]["name"] == "別のプロジェクト"
        assert [t["id"] for t in second["targets"]] == ["ms-1"]

        body = json.dumps({"path": os.path.abspath(REPO)}).encode("utf-8")
        req = urllib.request.Request(
            base + "/api/open", data=body,
            headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10)
        back = json.loads(
            urllib.request.urlopen(base + "/api/board", timeout=10).read())
        assert back["project"]["name"] == "Beacon"
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        shutil.rmtree(other, ignore_errors=True)


@needs_go
def test_local_sessions_survive_switching_to_cloud():
    import socket
    import time
    import urllib.error
    import urllib.request

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    proc = subprocess.Popen(
        [BINARY, "--path", REPO, "--no-open", "--port", str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/api/board", timeout=1)
                break
            except Exception:
                time.sleep(0.1)

        local = json.loads(
            urllib.request.urlopen(base + "/api/board", timeout=30).read())
        if not local.get("local_sessions"):
            pytest.skip("このマシンで観測できるセッションが無い環境")

        try:
            projects = json.loads(urllib.request.urlopen(
                base + "/api/cloud/projects", timeout=30).read())
        except urllib.error.HTTPError:
            pytest.skip("クラウドにログインしていない環境")
        except Exception:
            pytest.skip("クラウドに繋げない環境")
        if not projects:
            pytest.skip("参加しているクラウドのプロジェクトが無い")

        body = json.dumps({"project_id": projects[0]["id"]}).encode("utf-8")
        req = urllib.request.Request(
            base + "/api/cloud/open", data=body,
            headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=120)

        cloud = json.loads(
            urllib.request.urlopen(base + "/api/board", timeout=120).read())
        assert cloud["source"]["kind"] == "cloud"
        assert cloud.get("local_sessions"),             "クラウドに切り替えたら、このマシンのセッションが消えた"
    finally:
        proc.terminate()
        proc.wait(timeout=10)


@needs_go
def test_roster_is_fetched_for_a_cloud_linked_local_project():
    import socket
    import time
    import urllib.error
    import urllib.request

    cloud_json = os.path.join(REPO, ".beacon", "cloud.json")
    if not os.path.exists(cloud_json):
        pytest.skip("クラウドに結び付いていないプロジェクト")

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    proc = subprocess.Popen(
        [BINARY, "--path", REPO, "--no-open", "--port", str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/api/board", timeout=1)
                break
            except Exception:
                time.sleep(0.1)

        try:
            urllib.request.urlopen(base + "/api/cloud/projects", timeout=30)
        except Exception:
            pytest.skip("クラウドにログインしていない環境")

        board = json.loads(
            urllib.request.urlopen(base + "/api/board", timeout=60).read())
        assert board["source"]["kind"] == "local"
        assert "sessions" in board
    finally:
        proc.terminate()
        proc.wait(timeout=10)
