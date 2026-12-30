from __future__ import annotations

import os
import pathlib
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "lib"))
sys.path.insert(0, str(REPO / "server"))


def test_no_creation_route_on_the_server():
    import app as app_module
    paths = app_module.app.openapi().get("paths", {})
    methods = {m.lower() for m in paths.get("/api/treks", {})}
    assert "post" not in methods, (
        "POST /api/treks is routed again — the creation entrance is back, so "
        "every 'nothing can create a trek any more' claim in this repo is now "
        "false (lib/cmd_pr.py, the CLI notice, the RETIRING banners)."
    )
    read_methods = {m.lower() for m in paths.get("/api/treks/{trek_id}", {})}
    assert "get" in read_methods, (
        "GET /api/treks/{trek_id} disappeared — existing records must stay "
        "readable; removing the read path is e-7070's call, not a side effect. "
        f"(routed methods: {sorted(read_methods)})"
    )


def _run(argv: list[str]) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["BEACON_SKIP_AUTO_UPDATE"] = "1"
    return subprocess.run(argv, cwd=REPO, capture_output=True, text=True,
                          env=env, timeout=120)


def test_both_cli_frontends_refuse_the_verb_with_a_reason():
    bash = _run(["bash", str(REPO / "bin" / "beacon"), "trek", "list"])
    py = _run([sys.executable, "-c",
               "import sys; from beacon_cli.main import main; sys.exit(main(['trek', 'list']))"])
    for label, r in (("bin/beacon", bash), ("beacon_cli", py)):
        out = r.stdout + r.stderr
        assert r.returncode != 0, f"{label}: exited 0 for a removed verb\n{out}"
        assert "was removed" in out, (
            f"{label}: refused without saying the verb was removed — "
            f'indistinguishable from a typo.\n{out}')
        assert "ms-185" in out, f"{label}: no reference to why.\n{out}"


def test_tagging_a_new_doc_to_a_trek_is_refused():
    import cmd_doc
    assert hasattr(cmd_doc, "_refuse_trek_write"), (
        "_refuse_trek_write is gone — writing new trek references would be "
        "accepted again while nothing can create or verify a trek id."
    )
    try:
        cmd_doc._refuse_trek_write("doc add", "tk-does-not-exist")
    except SystemExit as exc:
        assert exc.code == 2, f"expected exit 2, got {exc.code}"
    else:
        raise AssertionError("_refuse_trek_write did not exit")


UI_COPIES = ("server/static/index.html", "desktop/dist/index.html")
UI_ENTRANCES = (
    "case 'open-trek'",
    "case 'menu-open-trek'",
    'data-action="open-trek"',
    'data-action="menu-open-trek"',
)


def test_no_ui_entrance_in_either_copy():
    for rel in UI_COPIES:
        text = (REPO / rel).read_text(encoding="utf-8")
        for needle in UI_ENTRANCES:
            assert needle not in text, (
                f"{rel}: {needle!r} is back — the screen can open a trek "
                "again, so every 'nothing can create or open one' claim in "
                "this repo is now false for the UI axis."
            )


UI_COPIES = (
    pathlib.Path("server/static/index.html"),
    pathlib.Path("desktop/dist/index.html"),
)


def test_the_dead_toast_helper_stays_removed_in_both_copies():
    for path in UI_COPIES:
        src = (REPO / path).read_text(encoding="utf-8")
        for marker in ("function _beaconShowToast", "_beaconToastTimer",
                       ".beacon-toast {", "id = 'beacon-toast'"):
            assert marker not in src, (
                f"{path} に {marker!r} が戻っています。呼び出し元ゼロで落とした"
                f"配線なので、戻すなら**呼び出し元と一緒に**戻すこと "
                f"(e-7325 では『使われ続けている』と誤って書いて残していた)")


def test_the_list_treks_rationale_has_exactly_one_owner():
    OWNER = pathlib.Path("lib/store.py")
    REFS = (pathlib.Path("lib/store_api.py"),
            pathlib.Path("lib/store_local.py"),
            pathlib.Path("lib/store_sqlite.py"))
    MARKER = "LIST-TREKS-RATIONALE-OWNER"

    owner_src = (REPO / OWNER).read_text(encoding="utf-8")
    assert owner_src.count(MARKER) == 1, (
        f"{OWNER} の正本の目印が {owner_src.count(MARKER)} 個です (1 個であるべき)。"
        f"消えたなら参照している 3 ファイルの『lib/store.py を見よ』が宙に浮きます")

    for path in REFS:
        src = (REPO / path).read_text(encoding="utf-8")
        assert "lib/store.py" in src, (
            f"{path} が正本 ({OWNER}) を指していません")
        assert MARKER not in src, (
            f"{path} に正本の目印が在ります — 経緯の本文が再び写されています")

    FALSE_CLAIM = "still reaches it for the send-budget"
    for path in (OWNER,) + REFS:
        src = (REPO / path).read_text(encoding="utf-8")
        assert FALSE_CLAIM not in src, (
            f"{path} に『cmd_bus がまだ到達する』という偽の根拠が在ります。"
            f"cmd_bus には store. の使用が 1 つもありません (実測)。"
            f"引用するなら、誤りだったと分かる枠付けで書くこと")
