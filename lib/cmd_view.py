from __future__ import annotations

import json
import os
import platform
import shutil
import sys

import store as store_mod
import view_model

DEFAULT_PORT = 7377
LOOPBACK = "127.0.0.1"


def _collect_sessions(store) -> list:
    if not store.is_cloud():
        return []
    try:
        from commands import _get_api_client
        client, config = _get_api_client()
        return client.list_sessions(
            config.get("project_id", ""), live_only=True) or []
    except Exception:
        return []


def build_view(store=None, *, sessions=None) -> dict:
    store = store or store_mod.get_store()
    documents = []
    try:
        documents = store.list_documents() or []
    except Exception:
        documents = []
    if sessions is None:
        sessions = _collect_sessions(store)
    return view_model.board_view_from_store(
        store, documents=documents, sessions=sessions)


FALLBACK_NOTICE = (
    "Error: 運用室 (セッション一覧・状態・端末ジャンプ) は Go 版ビューワー beacon-view で"
    "見られますが、この端末には beacon-view が見つかりません。\n"
    "  beacon-view は beacon の配布 (pipx / brew) に同梱されています。最新版に更新すると"
    "入ります:\n"
    "    pipx upgrade beacon-ai   (pip なら pip install --upgrade beacon-ai)\n"
    "    brew upgrade beacon\n"
    "  dev clone では viewer/build.sh でビルドして beacon-view を PATH に置いてください。\n"
    "  盤の中身だけなら beacon view --json で取得できます (画面は出ません)。"
)


def exec_failed_notice(binary: str, error: object) -> str:
    return (
        f"Error: beacon-view ({binary}) を起動できませんでした: {error}\n"
        "  このファイルが壊れているか、この端末とは別のプラットフォーム向けの"
        "可能性があります。\n"
        "  削除するか、この端末に合う beacon-view に差し替えてください "
        "(配布版を入れ直すなら pipx upgrade beacon-ai / brew upgrade beacon)。\n"
        "  盤の中身だけなら beacon view --json で取得できます (画面は出ません)。"
    )


def _go_os_arch(system: str, machine: str) -> tuple[str, str]:
    goos = {"darwin": "darwin", "windows": "windows", "linux": "linux"}.get(
        system.lower(), system.lower())
    goarch = {
        "x86_64": "amd64", "amd64": "amd64",
        "arm64": "arm64", "aarch64": "arm64",
    }.get(machine.lower(), machine.lower())
    return goos, goarch


def _bundled_viewer_candidates(install_root: str, system: str,
                               machine: str) -> list:
    goos, goarch = _go_os_arch(system, machine)
    ext = ".exe" if goos == "windows" else ""
    name = "beacon-view" + ext
    dist_name = f"beacon-view-{goos}-{goarch}{ext}"
    return [
        os.path.join(install_root, "viewer", "dist", dist_name),
        os.path.join(install_root, "bin", name),
        os.path.join(install_root, "viewer", name),
    ]


def resolve_viewer_binary(*, which=None, install_root=None, system=None,
                          machine=None, is_exec=None):
    which = which or shutil.which
    install_root = install_root if install_root is not None else _install_root()
    system = system if system is not None else platform.system()
    machine = machine if machine is not None else platform.machine()
    is_exec = is_exec or (
        lambda p: os.path.isfile(p) and os.access(p, os.X_OK))

    on_path = which("beacon-view")
    if on_path:
        return on_path
    for cand in _bundled_viewer_candidates(install_root, system, machine):
        if is_exec(cand):
            return cand
    return None


def _install_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def handshake_failed_notice(binary: str, detail: str) -> str:
    return (
        f"Error: beacon-view ({binary}) との版握手に失敗しました: {detail}\n"
        "  古い beacon-view に委譲すると、新しい欄 (状態・担当・context% 等) が"
        "黙って欠けた運用室が出ます。\n"
        "  配布版を更新してください: pipx upgrade beacon-ai / brew upgrade beacon\n"
        "  dev clone では viewer/build.sh で作り直して PATH の beacon-view を"
        "差し替えてください。\n"
        "  盤の中身だけなら beacon view --json で取得できます (画面は出ません)。\n"
        "  この握手を意図して飛ばすには BEACON_VIEW_SKIP_HANDSHAKE=1 を指定します。"
    )


def viewer_handshake(binary: str, expected_version: str, *, run=None):
    import subprocess
    runner = run or (lambda argv: subprocess.run(
        argv, capture_output=True, text=True, timeout=10))
    try:
        proc = runner([binary, "--version"])
    except Exception as e:
        return False, f"--version を実行できませんでした ({e})"
    if proc.returncode != 0:
        return False, ("--version に応答しません (e-6482 の版握手より古い "
                       "beacon-view です)")
    out = (proc.stdout or "").strip()
    parts = out.split()
    got = parts[1] if len(parts) == 2 and parts[0] == "beacon-view" else ""
    if not got:
        return False, f"--version の応答を解釈できません: '{out}'"
    if got == "dev":
        return True, "dev"
    if got != expected_version:
        return False, (f"版が食い違っています (beacon-view {got} / "
                       f"beacon {expected_version})")
    return True, got


VIEWER_SOURCE_PATTERNS = ("*.go", "page.html", "go.mod", "go.sum")

VIEWER_SOURCE_SKIP_DIRS = ("dist", "testdata", ".git", "node_modules")


def _is_viewer_source(name: str) -> bool:
    import fnmatch
    if name.endswith("_test.go"):
        return False
    return any(fnmatch.fnmatch(name, pat) for pat in VIEWER_SOURCE_PATTERNS)


def newest_viewer_source(viewer_dir: str, *, walk=None, getmtime=None):
    walk = walk or os.walk
    getmtime = getmtime or os.path.getmtime
    newest = None
    for root, dirs, names in walk(viewer_dir):
        dirs[:] = [d for d in dirs if d not in VIEWER_SOURCE_SKIP_DIRS]
        for name in names:
            if not _is_viewer_source(name):
                continue
            full = os.path.join(root, name)
            try:
                mtime = getmtime(full)
            except OSError:
                continue
            rel = os.path.relpath(full, viewer_dir)
            if newest is None or mtime > newest[0]:
                newest = (mtime, rel)
    return newest


def binary_freshness(binary: str, *, viewer_dir=None, install_root=None,
                     getmtime=None, newest_source=None):
    install_root = (install_root if install_root is not None
                    else _install_root())
    viewer_dir = (viewer_dir if viewer_dir is not None
                  else os.path.join(install_root, "viewer"))
    getmtime = getmtime or os.path.getmtime
    newest_source = newest_source or newest_viewer_source
    newest = newest_source(viewer_dir)
    if newest is None:
        return "unknown", "手元に viewer のソースがありません (配布版)"
    try:
        built = getmtime(binary)
    except OSError as e:
        return "unknown", f"実行ファイルの時刻が読めません ({e})"
    src_mtime, src_name = newest
    if src_mtime > built:
        import datetime

        def _fmt(ts):
            return datetime.datetime.fromtimestamp(ts).strftime(
                "%Y-%m-%d %H:%M")
        return "stale", (f"viewer/{src_name} が {_fmt(src_mtime)}、"
                         f"実行ファイルは {_fmt(built)}")
    return "fresh", ""


def stale_binary_notice(binary: str, detail: str) -> str:
    return (
        f"Error: beacon-view ({binary}) が手元のソースより古いです ({detail})。\n"
        "  この実行ファイルには最近の修正が入っていません。版の札は同じままなので"
        "版握手では気づけません (e-7249)。\n"
        "  dev clone での回復は、この順序で行ってください:\n"
        "    1. 動いている盤をすべて終了する (建て直しより先。実行中のファイルへ"
        "上書きすると、出来た実行ファイルが起動できなくなります)\n"
        "    2. viewer/build.sh で建て直す\n"
        "    3. 盤を開き直す\n"
        "  盤の中身だけなら beacon view --json で取得できます (画面は出ません)。\n"
        "  この検査だけを意図して飛ばすには BEACON_VIEW_SKIP_STALENESS_CHECK=1 を"
        "指定します (飛ばしても古い事実は stderr に出ます)。"
    )


def nonstandard_project_file_notice():
    pf = os.environ.get("BEACON_PROJECT_FILE", "")
    if not pf:
        return None
    if (os.path.basename(pf) == "project.json"
            and os.path.basename(os.path.dirname(pf)) == ".beacon"):
        return None
    return (
        f"Error: BEACON_PROJECT_FILE ({pf}) が標準配置"
        " (…/.beacon/project.json) ではありません。\n"
        "  運用室 (Go 版 beacon-view) は場所 (--path) から .beacon/ を自分で読む"
        "ため、この指定は届かず、別のプロジェクトを黙って開く恐れがあります。\n"
        "  盤の中身だけなら beacon view --json が BEACON_PROJECT_FILE を尊重して"
        "返します (画面は出ません)。\n"
        "  画面で見るには、対象プロジェクトのフォルダに cd して beacon view を"
        "実行してください。"
    )


def _project_root() -> str:
    project_file = os.environ.get("BEACON_PROJECT_FILE", ".beacon/project.json")
    beacon_dir = os.path.dirname(project_file) or ".beacon"
    return os.path.dirname(beacon_dir) or "."


def viewer_argv(binary: str, *, project_root: str, port: int, host: str,
                expose: bool, no_open: bool, no_reuse: bool = False,
                idle_timeout: str = "", port_explicit: bool = True) -> list:
    argv = [binary, "--path", project_root]
    if port_explicit:
        argv.extend(["--port", str(port)])
    argv.extend(["--host", host])
    if expose:
        argv.append("--expose")
    if no_open:
        argv.append("--no-open")
    if no_reuse:
        argv.append("--no-reuse")
    if idle_timeout:
        argv.extend(["--idle-timeout", idle_timeout])
    return argv


def cmd_view() -> None:
    raw_port = os.environ.get("BEACON_VIEW_PORT") or ""
    port_explicit = bool(raw_port)
    try:
        port = int(raw_port) if raw_port else DEFAULT_PORT
    except ValueError:
        raise SystemExit(
            f"Error: --port は数値で指定してください (1-65535)。受け取った値: '{raw_port}'")
    if not (1 <= port <= 65535):
        raise SystemExit(
            f"Error: --port は 1-65535 の範囲で指定してください。受け取った値: {port}")
    no_open = os.environ.get("BEACON_VIEW_NO_OPEN") == "1"
    host = os.environ.get("BEACON_VIEW_HOST") or LOOPBACK
    expose = os.environ.get("BEACON_VIEW_EXPOSE") == "1"
    no_reuse = os.environ.get("BEACON_VIEW_NO_REUSE") == "1"
    idle_timeout = os.environ.get("BEACON_VIEW_IDLE_TIMEOUT") or ""
    if os.environ.get("BEACON_JSON") == "1":
        print(json.dumps(build_view(), ensure_ascii=False))
        return
    notice = nonstandard_project_file_notice()
    if notice:
        raise SystemExit(notice)
    binary = resolve_viewer_binary()
    if not binary:
        raise SystemExit(FALLBACK_NOTICE)
    skip_handshake = os.environ.get("BEACON_VIEW_SKIP_HANDSHAKE") == "1"
    skip_staleness = os.environ.get("BEACON_VIEW_SKIP_STALENESS_CHECK") == "1"
    if not skip_handshake:
        from commands import __version__ as _beacon_version
        ok, detail = viewer_handshake(binary, _beacon_version)
        if not ok:
            raise SystemExit(handshake_failed_notice(binary, detail))
        if detail == "dev":
            print("beacon-view は dev ビルドです (版握手は素通し)",
                  file=sys.stderr, flush=True)
    verdict, stale_detail = binary_freshness(binary)
    if verdict == "stale":
        if not skip_staleness:
            raise SystemExit(stale_binary_notice(binary, stale_detail))
        print(f"警告: beacon-view が手元のソースより古いです ({stale_detail})。"
              "BEACON_VIEW_SKIP_STALENESS_CHECK=1 のため起動します",
              file=sys.stderr, flush=True)
    elif verdict == "unknown" and stale_detail and "配布版" not in stale_detail:
        print(f"注意: beacon-view の新しさを判定できませんでした ({stale_detail})",
              file=sys.stderr, flush=True)
    argv = viewer_argv(binary, project_root=_project_root(), port=port,
                       host=host, expose=expose, no_open=no_open,
                       no_reuse=no_reuse, idle_timeout=idle_timeout,
                       port_explicit=port_explicit)
    print(f"運用室 beacon-view に委譲します: {binary}", file=sys.stderr, flush=True)
    try:
        os.execv(binary, argv)
    except OSError as e:
        raise SystemExit(exec_failed_notice(binary, e))
