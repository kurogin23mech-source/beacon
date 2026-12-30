from __future__ import annotations

import contextlib
import hashlib
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

_RUN_CACHE_DIR = pathlib.Path(tempfile.mkdtemp(prefix="invert-pycache-"))


def isolated_env() -> dict:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPYCACHEPREFIX"] = str(_RUN_CACHE_DIR)
    return env


def invalidate_bytecode_cache(path: pathlib.Path, repo_root: pathlib.Path) -> None:
    cache_root = pathlib.Path.home() / "Library" / "Caches" / "com.apple.python"
    if cache_root.is_dir():
        mirrored = cache_root / str(path.resolve()).lstrip("/")
        for cached in mirrored.parent.glob(mirrored.stem + ".*.pyc"):
            trash = repo_root / ".trash" / "pycache-invert-harness"
            trash.mkdir(parents=True, exist_ok=True)
            try:
                shutil.move(str(cached), str(trash / cached.name))
            except OSError:
                pass
    try:
        future = time.time() + 2
        os.utime(path, (future, future))
    except OSError:
        pass


def restore(originals: dict, repo_root: pathlib.Path) -> None:
    for p, text in originals.items():
        p.write_text(text, encoding="utf-8")
        invalidate_bytecode_cache(p, repo_root)


def run_pytest(targets, repo_root: pathlib.Path):
    if isinstance(targets, str):
        targets = [targets]
    r = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", *targets, "-q", "--no-header",
         "-p", "no:cacheprovider"],
        cwd=repo_root, capture_output=True, text=True, env=isolated_env())
    tail = (r.stdout + r.stderr).strip().split("\n")[-1]
    return (r.returncode != 0, tail, r)


def check_baseline(targets, repo_root: pathlib.Path) -> bool:
    went_red, tail, r = run_pytest(targets, repo_root)
    if went_red:
        print("BASELINE RED — 壊す前からガードが落ちている。先にそれを直すこと。")
        print((r.stdout + r.stderr)[-2000:])
        return False
    print("baseline: " + tail + "\n")
    return True


def check_not_polluted(targets, repo_root: pathlib.Path) -> bool:
    went_red, tail, r = run_pytest(targets, repo_root)
    if went_red:
        print()
        print("NG: ハーネス実行後にベースラインが緑に戻りません。復元漏れか、")
        print("    バイトコードキャッシュの残留です。環境を汚したまま終わるのは")
        print("    偽の安全そのものなので失敗として扱います。")
        print((r.stdout + r.stderr)[-1500:])
        return False
    print("after: " + tail + "  (= 環境を汚していない)")
    return True


PYTEST_TESTS_FAILED = 1
PYTEST_INVALID_RCS = (2, 3, 4, 5)
_SUMMARY_ERROR_COUNT = re.compile(r"\b\d+ errors?\b")


def classify_pytest_result(r, tail: str):
    rc = r.returncode
    if rc in PYTEST_INVALID_RCS:
        return (False, f"INVALID (pytest rc={rc} — 収集/起動の失敗): {tail}")
    if rc == PYTEST_TESTS_FAILED and _SUMMARY_ERROR_COUNT.search(tail):
        return (False, f"INVALID (要約行が error を数えている): {tail}")
    return (rc != 0, tail)


def run_and_classify(targets, repo_root: pathlib.Path):
    _went_red, tail, r = run_pytest(targets, repo_root)
    return classify_pytest_result(r, tail)


class LockHeld(RuntimeError):
    pass


def parse_cli(argv, usage: str) -> None:
    args = list(argv[1:])
    if not args:
        return
    if args[0] in ("-h", "--help"):
        print(f"使い方: 引数なしで実行する\n\n{(usage or '').strip()}")
        raise SystemExit(0)
    print(f"error: このハーネスは引数を取りません (受け取った: {' '.join(args)})。",
          file=sys.stderr)
    print("       ファイルには触っていません。使い方は --help。", file=sys.stderr)
    raise SystemExit(2)


def lock_path_for(repo_root: pathlib.Path) -> pathlib.Path:
    key = hashlib.sha1(str(pathlib.Path(repo_root).resolve()).encode()).hexdigest()[:12]
    return pathlib.Path(tempfile.gettempdir()) / f"invert-harness-{key}.lock"


@contextlib.contextmanager
def exclusive_lock(repo_root: pathlib.Path):
    path = lock_path_for(repo_root)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            holder = os.read(fd, 64).decode("utf-8", "replace").strip() or "?"
            raise LockHeld(
                f"another invert harness is running (pid {holder}) — "
                f"refusing to mutate shared files under {repo_root} "
                f"(lock: {path})")
        os.ftruncate(fd, 0)
        os.write(fd, str(os.getpid()).encode())
        yield path
    finally:
        os.close(fd)


def guarded_main(run, argv, usage: str, repo_root: pathlib.Path) -> int:
    parse_cli(argv, usage)
    try:
        with exclusive_lock(repo_root):
            return int(run())
    except LockHeld as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
