from __future__ import annotations

import os
import subprocess
import sys

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER_DIR = os.path.join(REPO_ROOT, "server")

EXCLUDED_MODULES = {
    "_libpath": "lib/ を sys.path に載せる当事者。lib/ の module を import しない",
}

EXCLUDED_SNAPSHOT = frozenset({"_libpath"})


def _discover_server_modules() -> list:
    names = sorted(
        f[:-3] for f in os.listdir(SERVER_DIR)
        if f.endswith(".py") and not f.startswith("__")
    )
    return [n for n in names if n not in EXCLUDED_MODULES]


SCANNED_SERVER_MODULES = _discover_server_modules()


def _import_with_only_server_on_path(module: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-E", "-c", f"import sys; sys.path.insert(0, {SERVER_DIR!r}); import {module}"],
        capture_output=True,
        text=True,
        cwd=SERVER_DIR,
    )


def test_exclusions_cannot_grow_silently() -> None:
    current = frozenset(EXCLUDED_MODULES)
    added = current - EXCLUDED_SNAPSHOT
    removed = EXCLUDED_SNAPSHOT - current
    assert not added, (
        "走査対象から新たに外されたモジュールがある: {0}。"
        "意図的なら EXCLUDED_SNAPSHOT も更新し、なぜ外すのかを "
        "EXCLUDED_MODULES の値に書くこと".format(sorted(added)))
    assert not removed, (
        "除外が消えている: {0}。EXCLUDED_SNAPSHOT を更新すること".format(sorted(removed)))
    for module, reason in EXCLUDED_MODULES.items():
        assert reason and reason.strip(), (
            "{0} の除外理由が空。なぜ外すのかを 1 行書くこと".format(module))


def test_the_scan_actually_found_modules() -> None:
    assert len(SCANNED_SERVER_MODULES) >= 20, (
        "server 配下の走査が {0} 件しか返していない。ディレクトリ解決が壊れている疑い"
        .format(len(SCANNED_SERVER_MODULES)))
    for entry in ("app", "lambda_handler", "store_router", "firestore_client",
                  "dynamodb_client", "mysql_client"):
        assert entry in SCANNED_SERVER_MODULES, entry


@pytest.mark.parametrize("module", SCANNED_SERVER_MODULES)
def test_server_module_imports_without_app_py_bootstrap(module: str) -> None:
    result = _import_with_only_server_on_path(module)

    if result.returncode != 0 and "ModuleNotFoundError" not in result.stderr:
        pytest.skip(f"{module}: 本検査の対象外の失敗 — {result.stderr.strip().splitlines()[-1:]}")

    missing = ""
    for line in result.stderr.splitlines():
        if "ModuleNotFoundError" in line:
            missing = line.strip()

    if missing:
        name = missing.rsplit("'", 2)[-2] if "'" in missing else ""
        if name and not os.path.exists(os.path.join(REPO_ROOT, "lib", f"{name}.py")):
            pytest.skip(f"{module}: 依存ライブラリ {name} が未インストール")

    assert result.returncode == 0, (
        f"server/{module}.py は server/ だけを sys.path に載せた interpreter で import できる必要がある "
        f"(systemd 経路 = PYTHONPATH 無しの uvicorn app:app を再現)。\n"
        f"lib/ の module を import するなら、その行より **上** で `import _libpath` すること。\n"
        f"stderr:\n{result.stderr}"
    )


def test_libpath_is_idempotent_and_points_at_lib() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-E",
            "-c",
            (
                f"import sys; sys.path.insert(0, {SERVER_DIR!r});"
                "import _libpath;"
                "_libpath.ensure(); _libpath.ensure();"
                "print(sys.path.count(_libpath.LIB_DIR), _libpath.LIB_DIR)"
            ),
        ],
        capture_output=True,
        text=True,
        cwd=SERVER_DIR,
    )
    assert result.returncode == 0, result.stderr
    count, lib_dir = result.stdout.split(maxsplit=1)
    assert count == "1", f"sys.path に lib/ が {count} 回入っている (重複挿入)"
    assert os.path.isdir(lib_dir.strip()), f"_libpath.LIB_DIR が実在しない: {lib_dir!r}"


def test_lib_path_single_owner_guard_passes() -> None:
    script = os.path.join(REPO_ROOT, "scripts", "check-lib-path-single-owner.py")
    result = subprocess.run(
        [sys.executable, script, "--strict"], capture_output=True, text=True, cwd=REPO_ROOT
    )
    assert result.returncode == 0, (
        "lib/ を sys.path に載せる箇所が server/_libpath.py の外にあります。\n"
        + result.stdout
        + result.stderr
    )
