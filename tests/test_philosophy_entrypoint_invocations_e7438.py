import json
import os
import re
import sys
import pathlib

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import commands
import commands_shared as cs

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC_DOC = "test-e7438-spec-doc"
TARGET = "ms-7438"

_INVOCATION = re.compile(r"/beacon-review-run((?:\s+[-\w./=:<>|#]+)*)")


def _flag_to_env():
    src = (ROOT / "bin" / "lib" / "cmd_review.sh").read_text(encoding="utf-8")
    flag_var = dict(re.findall(r'^\s*(--[a-z-]+)\)\s+([a-z_]+)="\$\{2:-\}"',
                               src, re.M))
    var_env = {v: e for e, v in
               re.findall(r'(BEACON_[A-Z_]+)="\$([a-z_]+)"', src)}
    mapping = {f: var_env[v] for f, v in flag_var.items() if v in var_env}
    assert "--type" in mapping and "--origin-doc" in mapping, mapping
    return mapping


def review_run_invocations(message: str):
    out = []
    for m in _INVOCATION.finditer(message):
        toks = (m.group(1) or "").split()
        flags = {}
        i = 0
        while i < len(toks):
            if toks[i].startswith("--"):
                val = toks[i + 1] if i + 1 < len(toks) and not toks[i + 1].startswith("--") else ""
                flags[toks[i]] = val
                i += 2 if val else 1
            else:
                i += 1
        if flags.get("--type"):
            out.append(flags)
    return out


def philosophy_invocations(message: str):
    out = []
    for m in _INVOCATION.finditer(message):
        toks = (m.group(1) or "").split()
        flags = {}
        i = 0
        while i < len(toks):
            if toks[i].startswith("--"):
                val = toks[i + 1] if i + 1 < len(toks) and not toks[i + 1].startswith("--") else ""
                flags[toks[i]] = val
                i += 2 if val else 1
            else:
                i += 1
        if flags.get("--type") == "philosophy":
            out.append(flags)
    return out


def run_invocation(flags, monkeypatch):
    mapping = _flag_to_env()
    for env in set(mapping.values()):
        monkeypatch.delenv(env, raising=False)
    for flag, val in flags.items():
        env = mapping.get(flag)
        assert env, f"{flag} は bin/lib/cmd_review.sh が受け取らない旗です"
        monkeypatch.setenv(env, val)
    import io
    from contextlib import redirect_stdout
    buf = io.StringIO()
    with redirect_stdout(buf):
        commands.cmd_review_context()
    raw = buf.getvalue().strip()
    assert raw, "bundle が出ていない"
    return json.loads(raw.splitlines()[-1])


@pytest.fixture
def fired(tmp_path, monkeypatch):
    (tmp_path / ".beacon").mkdir()
    proj_file = tmp_path / ".beacon" / "project.json"
    proj_file.write_text(json.dumps({
        "name": "t",
        "milestones": [{"id": TARGET, "title": "テスト target",
                        "status": "in_progress", "entries": []}],
        "operations": [],
    }, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(proj_file))

    class _Store:
        def load_project(self):
            return json.loads(proj_file.read_text(encoding="utf-8"))

        def list_documents(self):
            return [{"doc_id": SPEC_DOC, "scope": "spec", "milestone": TARGET,
                     "updated_at": "2026-11-11T00:00:00"}]

        def get_document(self, doc_id):
            if doc_id != SPEC_DOC:
                return None
            return {"content": "# SPEC\n\n## 設計方針\n\n1. 構造で閉じる。\n"}

    monkeypatch.setattr(cs, "get_store", lambda: _Store())
    monkeypatch.setattr(commands, "get_store", lambda: _Store())

    cs._fire_review_due_trigger(
        TARGET, "milestone", "in_progress", "observing",
        target_title="テスト target", has_spec=True, gated=True)
    path = tmp_path / ".beacon" / "triggers" / f"review-due-{TARGET}.json"
    assert path.exists(), "review-due trigger が発火していない"
    return json.loads(path.read_text(encoding="utf-8"))["message"]


@pytest.fixture
def fired_ungated(tmp_path, monkeypatch):
    (tmp_path / ".beacon").mkdir()
    proj_file = tmp_path / ".beacon" / "project.json"
    proj_file.write_text(json.dumps({
        "name": "t",
        "milestones": [{"id": TARGET, "title": "テスト target",
                        "status": "in_progress", "entries": []}],
        "operations": [],
    }, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(proj_file))

    class _Store:
        def load_project(self):
            return json.loads(proj_file.read_text(encoding="utf-8"))

        def list_documents(self):
            return [{"doc_id": SPEC_DOC, "scope": "spec", "milestone": TARGET,
                     "updated_at": "2026-11-11T00:00:00"}]

        def get_document(self, doc_id):
            if doc_id != SPEC_DOC:
                return None
            return {"content": "# SPEC\n\n## 設計方針\n\n1. 構造で閉じる。\n"}

    monkeypatch.setattr(cs, "get_store", lambda: _Store())
    monkeypatch.setattr(commands, "get_store", lambda: _Store())
    cs._fire_review_due_trigger(
        TARGET, "milestone", "in_progress", "done",
        target_title="テスト target", has_spec=True, gated=False)
    path = tmp_path / ".beacon" / "triggers" / f"review-due-{TARGET}.json"
    assert path.exists(), "review-due trigger が発火していない"
    return json.loads(path.read_text(encoding="utf-8"))["message"]


def test_fired_trigger_spells_a_philosophy_invocation(fired):
    assert len(philosophy_invocations(fired)) == 1, fired


def test_fired_philosophy_invocation_is_executable(fired, monkeypatch):
    flags = philosophy_invocations(fired)[0]
    bundle = run_invocation(flags, monkeypatch)
    assert (bundle.get("origin") or {}).get("id") == SPEC_DOC
    assert bundle.get("mode") == "whole-target"


def test_fired_invocation_carries_the_resolved_doc_id(fired):
    flags = philosophy_invocations(fired)[0]
    assert flags["--origin-doc"] == SPEC_DOC
    assert flags["--target"] == TARGET


def test_harness_rejects_the_pre_fix_invocation(monkeypatch):
    with pytest.raises(SystemExit):
        run_invocation({"--type": "philosophy", "--origin-doc": SPEC_DOC},
                       monkeypatch)
    with pytest.raises(SystemExit):
        run_invocation({"--type": "philosophy", "--target": TARGET},
                       monkeypatch)


def test_hook_close_branch_spells_no_philosophy_invocation_of_its_own():
    src = (ROOT / "bin" / "beacon-post-commit-hook.sh").read_text(encoding="utf-8")
    close_emits = [ln for ln in src.splitlines()
                   if ln.strip().startswith("emit ") and "Target close" in ln]
    assert close_emits, "target-close の emit 行が見つからない"
    for ln in close_emits:
        assert philosophy_invocations(ln) == [], ln


DESCRIPTOR_SPEC_DOC = "test-e7438-descriptor-spec"
DESCRIPTOR_TARGET = "rel-1"


@pytest.fixture
def fired_descriptor(tmp_path, monkeypatch):
    (tmp_path / ".beacon").mkdir()
    proj_file = tmp_path / ".beacon" / "project.json"
    proj_file.write_text(json.dumps({
        "name": "t", "milestones": [], "operations": [],
    }, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(proj_file))

    class _Store:
        def load_project(self):
            return json.loads(proj_file.read_text(encoding="utf-8"))

        def list_documents(self):
            return [{"doc_id": DESCRIPTOR_SPEC_DOC, "scope": "spec",
                     "target": DESCRIPTOR_TARGET,
                     "updated_at": "2026-11-11T00:00:00"}]

        def get_document(self, doc_id):
            if doc_id != DESCRIPTOR_SPEC_DOC:
                return None
            return {"content": "# SPEC\n\n## 設計方針\n\n1. 構造で閉じる。\n"}

    monkeypatch.setattr(cs, "get_store", lambda: _Store())
    monkeypatch.setattr(commands, "get_store", lambda: _Store())
    cs._fire_review_due_trigger(
        DESCRIPTOR_TARGET, "release", "open", "done",
        target_title="テスト release", has_spec=True, is_completion=True)
    path = tmp_path / ".beacon" / "triggers" / f"review-due-{DESCRIPTOR_TARGET}.json"
    assert path.exists(), "descriptor target で review-due が発火していない"
    return json.loads(path.read_text(encoding="utf-8"))["message"]


def _has_placeholder(flags):
    return any(v.startswith("<") for v in flags.values() if v)


def test_descriptor_target_surfaces_the_doc_but_does_not_claim_runnable(fired_descriptor):
    calls = philosophy_invocations(fired_descriptor)
    assert len(calls) == 1, fired_descriptor
    assert calls[0]["--origin-doc"] == DESCRIPTOR_SPEC_DOC, calls[0]
    assert _has_placeholder(calls[0]), calls[0]


@pytest.mark.parametrize("fixture_name,expected_runnable", [
    ("fired", 2),
    ("fired_ungated", 2),
    ("fired_descriptor", 0),
])
def test_every_placeholder_free_invocation_is_executable(fixture_name,
                                                         expected_runnable,
                                                         request, monkeypatch):
    message = request.getfixturevalue(fixture_name)
    runnable = [f for f in review_run_invocations(message)
                if not _has_placeholder(f)]
    assert len(runnable) == expected_runnable, (
        f"穴の無い行の本数が期待と違う (期待 {expected_runnable} / 実際 "
        f"{len(runnable)}): {message}")
    for flags in runnable:
        bundle = run_invocation(flags, monkeypatch)
        assert bundle, flags


def test_the_three_link_field_conventions_all_resolve():
    import cmd_target

    docs = [
        {"doc_id": "d-ms", "scope": "spec", "milestone": "ms-1"},
        {"doc_id": "d-op", "scope": "spec", "operation": "op-1"},
        {"doc_id": "d-desc", "scope": "spec", "target": "rel-1"},
    ]

    class _S:
        def list_documents(self):
            return docs

    import contextlib

    @contextlib.contextmanager
    def _store():
        old_cs, old_ct = cs.get_store, getattr(cmd_target, "get_store", None)
        cs.get_store = lambda: _S()
        cmd_target.get_store = lambda: _S()
        try:
            yield
        finally:
            cs.get_store = old_cs
            if old_ct is not None:
                cmd_target.get_store = old_ct

    with _store():
        assert (cs._spec_doc_for_target("ms-1", "milestone") or {}).get("doc_id") == "d-ms"
        assert (cs._spec_doc_for_target("op-1", "operation") or {}).get("doc_id") == "d-op"
        assert (cs._spec_doc_for_target("rel-1", "release") or {}).get("doc_id") == "d-desc"
        for tid, want in (("ms-1", "d-ms"), ("op-1", "d-op"), ("rel-1", "d-desc")):
            assert (cs._spec_doc_for_target(tid, None) or {}).get("doc_id") == want, tid
        assert cs._spec_exists_for_ms("ms-1") is True
        assert cs._spec_exists_for_op("op-1") is True
        assert cmd_target._spec_exists_for_descriptor_target("rel-1") is True
        assert cs._spec_doc_for_target("ms-1", "release") is None
