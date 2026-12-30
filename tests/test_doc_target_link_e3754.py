from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
BEACON_BIN = REPO / "bin" / "beacon"

sys.path.insert(0, str(REPO / "lib"))
import work_model


def test_target_kind_derives_class_from_prefix():
    assert work_model.target_kind("acc-1") == "account"
    assert work_model.target_kind("opp-3") == "opportunity"
    assert work_model.target_kind("op-2") == "operation"
    assert work_model.target_kind("ms-5") == "milestone"
    assert work_model.target_kind("tk-abc123") == "trek"
    assert work_model.target_kind("op-9") != work_model.target_kind("opp-9")
    assert work_model.target_kind("") == ""
    assert work_model.target_kind("weird-1") == ""


def test_doc_target_reads_canonical_first_then_legacy():
    assert work_model.doc_target({"target": "acc-1"}) == "acc-1"
    assert work_model.doc_target({"milestone": "ms-5"}) == "ms-5"
    assert work_model.doc_target({"operation": "op-2"}) == "op-2"
    assert work_model.doc_target({"trek_id": "tk-x"}) == "tk-x"
    assert work_model.doc_target({"target": "acc-1", "milestone": "ms-5"}) == "acc-1"
    assert work_model.doc_target({}) == ""


def test_legacy_link_key_for_dual_write():
    assert work_model.legacy_link_key_for("ms-5") == "milestone"
    assert work_model.legacy_link_key_for("op-2") == "operation"
    assert work_model.legacy_link_key_for("tk-x") == "trek_id"
    assert work_model.legacy_link_key_for("acc-1") == ""
    assert work_model.legacy_link_key_for("opp-3") == ""


@pytest.fixture
def beacon_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    env = {**os.environ, "BEACON_PROFESSION": "sales"}
    subprocess.run(
        [str(BEACON_BIN), "init"],
        input="e3754-test\nFix e3754\n5\n1\n",
        text=True, check=True, capture_output=True, env=env,
    )
    subprocess.run([str(BEACON_BIN), "account", "add", "Acme Corp"],
                   check=True, capture_output=True)
    subprocess.run([str(BEACON_BIN), "opportunity", "add", "Acme deal",
                    "--account", "acc-1"],
                   check=True, capture_output=True)
    return tmp_path


@pytest.fixture
def dev_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BEACON_SESSION_KIND", raising=False)
    subprocess.run(
        [str(BEACON_BIN), "init"],
        input="e3754-dev\nFix e3754\n5\n1\n",
        text=True, check=True, capture_output=True,
    )
    subprocess.run([str(BEACON_BIN), "milestone", "add", "Test MS", "--untriaged"],
                   check=True, capture_output=True)
    return tmp_path


def _run(*args, check=True):
    return subprocess.run([str(BEACON_BIN), *args], text=True,
                          check=check, capture_output=True)


def _list_docs_json(args=None):
    out = _run("doc", "list", "--json", *(args or [])).stdout
    return json.loads(out.strip())


def _read_frontmatter(project_dir: Path, doc_id: str) -> dict:
    p = project_dir / ".beacon" / "documents" / f"{doc_id}.md"
    text = p.read_text()
    assert text.startswith("---"), f"no frontmatter in {p}"
    end = text.find("\n---", 3)
    meta = {}
    for line in text[4:end].split("\n"):
        line = line.strip()
        if not line or ":" not in line:
            continue
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip()
    return meta


def test_doc_add_account_writes_target_only(beacon_project):
    _run("doc", "add", "Acme dossier", "--scope", "spec",
         "--account", "acc-1", "--content", "顧客について分かったこと")
    fm = _read_frontmatter(beacon_project, "acme-dossier")
    assert fm.get("target") == "acc-1"
    assert "milestone" not in fm
    assert "operation" not in fm


def test_doc_list_account_filter(beacon_project):
    _run("doc", "add", "Acme dossier", "--scope", "spec",
         "--account", "acc-1", "--content", "body")
    _run("doc", "add", "Unrelated", "--scope", "spec",
         "--opportunity", "opp-1", "--content", "body")
    ids = {d["doc_id"] for d in _list_docs_json(["--account", "acc-1"])}
    assert "acme-dossier" in ids
    assert "unrelated" not in ids


def test_doc_list_json_includes_target(beacon_project):
    _run("doc", "add", "Acme dossier", "--scope", "spec",
         "--account", "acc-1", "--content", "body")
    [doc] = [d for d in _list_docs_json() if d["doc_id"] == "acme-dossier"]
    assert doc.get("target") == "acc-1"


def test_doc_add_unknown_account_errors(beacon_project):
    r = _run("doc", "add", "bad", "--scope", "spec",
             "--account", "acc-999", "--content", "x", check=False)
    assert r.returncode != 0
    assert "not found" in (r.stdout + r.stderr)


def test_doc_add_opportunity_writes_target(beacon_project):
    _run("doc", "add", "Deal notes", "--scope", "spec",
         "--opportunity", "opp-1", "--content", "body")
    fm = _read_frontmatter(beacon_project, "deal-notes")
    assert fm.get("target") == "opp-1"
    ids = {d["doc_id"] for d in _list_docs_json(["--opportunity", "opp-1"])}
    assert "deal-notes" in ids


def test_doc_add_ms_dual_writes_target_and_milestone(dev_project):
    _run("doc", "add", "MS spec", "--scope", "spec",
         "--ms", "ms-1", "--content", "body")
    fm = _read_frontmatter(dev_project, "ms-spec")
    assert fm.get("target") == "ms-1"
    assert fm.get("milestone") == "ms-1"
    assert {d["doc_id"] for d in _list_docs_json(["--ms", "ms-1"])} >= {"ms-spec"}
    assert {d["doc_id"] for d in _list_docs_json(["--target", "ms-1"])} >= {"ms-spec"}


def test_tolerant_read_of_legacy_milestone_only_doc(beacon_project):
    docs_dir = beacon_project / ".beacon" / "documents"
    docs_dir.mkdir(parents=True, exist_ok=True)
    (docs_dir / "legacy-doc.md").write_text(
        "---\nscope: spec\nmilestone: ms-1\n---\n\n# Legacy doc\nbody\n"
    )
    ids = {d["doc_id"] for d in _list_docs_json(["--target", "ms-1"])}
    assert "legacy-doc" in ids
