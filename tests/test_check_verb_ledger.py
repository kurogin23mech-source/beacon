import importlib.util
import os

import pytest

REPO = os.path.join(os.path.dirname(__file__), "..")
SCRIPT = os.path.join(REPO, "scripts", "check-verb-ledger.py")


def _load_script():
    spec = importlib.util.spec_from_file_location("check_verb_ledger", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _patch_reconcile(monkeypatch, fn):
    import sys
    sys.path.insert(0, os.path.join(REPO, "lib"))
    import verb_ledger as vl
    monkeypatch.setattr(vl, "reconcile", fn)


def test_clean_surface_exits_zero(monkeypatch):
    _patch_reconcile(monkeypatch, lambda: {"unclassified": [], "stale": []})
    assert _load_script().main() == 0


def test_unclassified_verb_blocks(monkeypatch, capsys):
    _patch_reconcile(monkeypatch, lambda: {"unclassified": ["attention"], "stale": []})
    rc = _load_script().main()
    out = capsys.readouterr().out
    assert rc == 1
    assert "attention" in out
    assert "verb_ledger_data" in out


def test_stale_entry_blocks(monkeypatch, capsys):
    _patch_reconcile(monkeypatch, lambda: {"unclassified": [], "stale": ["gone_verb"]})
    rc = _load_script().main()
    assert rc == 1
    assert "gone_verb" in capsys.readouterr().out


def test_tooling_failure_is_fail_safe(monkeypatch, capsys):
    def boom():
        raise RuntimeError("simulated reconcile failure")
    _patch_reconcile(monkeypatch, boom)
    rc = _load_script().main()
    out = capsys.readouterr().out
    assert rc == 0
    assert "[skip]" in out


@pytest.mark.parametrize("bad", [None, {}, {"other": []}, [1, 2, 3], "nope"])
def test_malformed_reconcile_shape_is_fail_safe(monkeypatch, capsys, bad):
    _patch_reconcile(monkeypatch, lambda: bad)
    rc = _load_script().main()
    out = capsys.readouterr().out
    assert rc == 0
    assert "[skip]" in out


def test_live_ledger_is_actually_clean():
    assert _load_script().main() == 0
