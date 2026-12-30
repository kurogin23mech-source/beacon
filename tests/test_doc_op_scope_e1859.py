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

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))


@pytest.fixture
def beacon_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BEACON_SESSION_KIND", raising=False)
    init_in = "e1859-test\nFix e-1859\n5\n1\n"
    subprocess.run(
        [str(BEACON_BIN), "init"],
        input=init_in,
        text=True,
        check=True,
        capture_output=True,
    )
    subprocess.run([str(BEACON_BIN), "milestone", "add", "Test MS", "--untriaged"],
                   check=True, capture_output=True)
    subprocess.run([str(BEACON_BIN), "operation", "open", "Op One"],
                   check=True, capture_output=True)
    subprocess.run([str(BEACON_BIN), "operation", "open", "Op Two"],
                   check=True, capture_output=True)
    return tmp_path


def _list_docs_json(args=None):
    cmd = [str(BEACON_BIN), "doc", "list", "--json"] + list(args or [])
    out = subprocess.run(cmd, check=True, text=True, capture_output=True).stdout
    return json.loads(out.strip())


def _read_frontmatter(project_dir: Path, doc_id: str) -> dict:
    p = project_dir / ".beacon" / "documents" / f"{doc_id}.md"
    text = p.read_text()
    assert text.startswith("---"), f"no frontmatter in {p}"
    end = text.find("\n---", 3)
    header = text[4:end]
    meta = {}
    for line in header.split("\n"):
        line = line.strip()
        if not line or ":" not in line:
            continue
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip()
    return meta


def test_doc_update_op_flag_wires_through(beacon_project):
    subprocess.run(
        [str(BEACON_BIN), "doc", "add", "Op SPEC", "--scope", "spec",
         "--op", "op-1", "--content", "body"],
        check=True, capture_output=True,
    )
    fm = _read_frontmatter(beacon_project, "op-spec")
    assert fm.get("operation") == "op-1"
    assert "milestone" not in fm

    subprocess.run(
        [str(BEACON_BIN), "doc", "update", "op-spec", "--op", "op-2"],
        check=True, capture_output=True,
    )
    fm = _read_frontmatter(beacon_project, "op-spec")
    assert fm.get("operation") == "op-2"
    assert "milestone" not in fm


def test_doc_update_ms_drops_prior_operation(beacon_project):
    subprocess.run(
        [str(BEACON_BIN), "doc", "add", "Op SPEC", "--scope", "spec",
         "--op", "op-1", "--content", "body"],
        check=True, capture_output=True,
    )
    subprocess.run(
        [str(BEACON_BIN), "doc", "update", "op-spec", "--ms", "ms-1"],
        check=True, capture_output=True,
    )
    fm = _read_frontmatter(beacon_project, "op-spec")
    assert fm.get("milestone") == "ms-1"
    assert "operation" not in fm, (
        "e-1859: --ms must remove prior operation, not leave both set"
    )


def test_doc_update_op_drops_prior_milestone(beacon_project):
    subprocess.run(
        [str(BEACON_BIN), "doc", "add", "MS SPEC", "--scope", "spec",
         "--ms", "ms-1", "--content", "body"],
        check=True, capture_output=True,
    )
    subprocess.run(
        [str(BEACON_BIN), "doc", "update", "ms-spec", "--op", "op-1"],
        check=True, capture_output=True,
    )
    fm = _read_frontmatter(beacon_project, "ms-spec")
    assert fm.get("operation") == "op-1"
    assert "milestone" not in fm, (
        "e-1859: --op must remove prior milestone, not leave both set"
    )


def test_doc_update_without_scope_flags_preserves_binding(beacon_project):
    subprocess.run(
        [str(BEACON_BIN), "doc", "add", "Op SPEC", "--scope", "spec",
         "--op", "op-1", "--content", "body v1"],
        check=True, capture_output=True,
    )
    subprocess.run(
        [str(BEACON_BIN), "doc", "update", "op-spec",
         "--content", "body v2"],
        check=True, capture_output=True,
    )
    fm = _read_frontmatter(beacon_project, "op-spec")
    assert fm.get("operation") == "op-1"
    assert "milestone" not in fm


def test_doc_list_json_includes_operation_field(beacon_project):
    subprocess.run(
        [str(BEACON_BIN), "doc", "add", "Op SPEC", "--scope", "spec",
         "--op", "op-1", "--content", "body"],
        check=True, capture_output=True,
    )
    docs = _list_docs_json()
    [doc] = [d for d in docs if d["doc_id"] == "op-spec"]
    assert doc.get("operation") == "op-1"


def test_doc_list_op_filter_returns_matching_docs(beacon_project):
    subprocess.run(
        [str(BEACON_BIN), "doc", "add", "A", "--scope", "spec",
         "--op", "op-1", "--content", "a"],
        check=True, capture_output=True,
    )
    subprocess.run(
        [str(BEACON_BIN), "doc", "add", "B", "--scope", "spec",
         "--op", "op-2", "--content", "b"],
        check=True, capture_output=True,
    )
    subprocess.run(
        [str(BEACON_BIN), "doc", "add", "C", "--scope", "memo",
         "--ms", "ms-1", "--content", "c"],
        check=True, capture_output=True,
    )

    op1 = _list_docs_json(["--op", "op-1"])
    assert {d["doc_id"] for d in op1} == {"a"}

    op2 = _list_docs_json(["--op", "op-2"])
    assert {d["doc_id"] for d in op2} == {"b"}

    op99 = _list_docs_json(["--op", "op-99"])
    assert op99 == []


def test_operation_review_step2_discovery_query(beacon_project):
    subprocess.run(
        [str(BEACON_BIN), "doc", "add", "Op-1 SPEC", "--scope", "spec",
         "--op", "op-1", "--content", "log fetch instructions"],
        check=True, capture_output=True,
    )
    subprocess.run(
        [str(BEACON_BIN), "doc", "add", "Op-1 Memo", "--scope", "memo",
         "--op", "op-1", "--content", "noise"],
        check=True, capture_output=True,
    )
    subprocess.run(
        [str(BEACON_BIN), "doc", "add", "Op-2 SPEC", "--scope", "spec",
         "--op", "op-2", "--content", "noise"],
        check=True, capture_output=True,
    )

    docs = _list_docs_json(["--scope", "spec", "--op", "op-1"])
    assert {d["doc_id"] for d in docs} == {"op-1-spec"}, (
        f"Step 2 discovery should match exactly one doc, got {docs}"
    )


@pytest.fixture
def ddb(monkeypatch):
    monkeypatch.setenv("BEACON_STORE_BACKEND", "dynamodb")
    monkeypatch.setenv("BEACON_ENV", "dev")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")

    moto = pytest.importorskip("moto")
    import boto3

    mock_ctx = moto.mock_aws()
    mock_ctx.start()
    try:
        ddb_res = boto3.resource("dynamodb", region_name="us-east-1")
        for name, sk in [
            ("beacon-dev-documents", "doc_id"),
            ("beacon-dev-document_revisions", "revision_id"),
            ("beacon-dev-retros", "week"),
        ]:
            ddb_res.create_table(
                TableName=name,
                KeySchema=[
                    {"AttributeName": "project_id", "KeyType": "HASH"},
                    {"AttributeName": sk, "KeyType": "RANGE"},
                ],
                AttributeDefinitions=[
                    {"AttributeName": "project_id", "AttributeType": "S"},
                    {"AttributeName": sk, "AttributeType": "S"},
                ],
                BillingMode="PAY_PER_REQUEST",
            )
        sys.modules.pop("dynamodb_client", None)
        import dynamodb_client as _db

        yield _db
    finally:
        mock_ctx.stop()
        sys.modules.pop("dynamodb_client", None)


PID = "proj-e1859"


def test_ddb_save_document_extracts_operation_from_frontmatter(ddb):
    content = "---\nscope: spec\noperation: op-7\n---\nbody\n"
    new_id = ddb.save_document(PID, "", "Op SPEC", content, updated_by="alice")

    got = ddb.get_document(PID, new_id)
    assert got["operation"] == "op-7"
    assert got["scope"] == "spec"
    assert "milestone" not in got


def test_ddb_list_documents_includes_operation_field(ddb):
    content = "---\nscope: spec\noperation: op-7\n---\nbody\n"
    ddb.save_document(PID, "doc-a", "Op SPEC", content)
    ddb.save_document(PID, "doc-b", "Plain", "---\nscope: memo\n---\nx")

    listed = ddb.list_documents(PID)
    by_id = {d["doc_id"]: d for d in listed}
    assert by_id["doc-a"].get("operation") == "op-7"
    assert "operation" not in by_id["doc-b"], (
        "non-op-scoped docs must not get an empty `operation` field"
    )


def test_ddb_list_documents_falls_back_to_frontmatter(ddb):
    ddb._table("documents").put_item(Item={
        "project_id": PID,
        "doc_id": "legacy",
        "title": "Legacy Op Doc",
        "content": "---\nscope: spec\noperation: op-legacy\n---\nbody",
        "scope": "spec",
        "updated_at": "2026-06-01T00:00:00",
    })
    listed = ddb.list_documents(PID)
    [doc] = [d for d in listed if d["doc_id"] == "legacy"]
    assert doc.get("operation") == "op-legacy"


def test_firestore_client_extracts_operation_field():
    src = (REPO / "server" / "firestore_client.py").read_text()
    assert 'operation = data.get("operation")' in src or \
           'operation = _extract_frontmatter_field' in src, (
        "firestore_client.list_documents must surface operation field "
        "(e-1859 cloud-mode parity)"
    )
    assert '_extract_frontmatter_field(content, "operation")' in src, (
        "firestore_client.save_document must extract operation from "
        "frontmatter (e-1859)"
    )
