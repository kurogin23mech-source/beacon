from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

mysql_client = pytest.importorskip("mysql_client")


def test_list_documents_uses_sk_as_doc_id(monkeypatch):
    fake_rows = [
        ("sk-migrated-abc", {"title": "Old SPEC", "scope": "spec",
                             "updated_at": "2026-01-01T00:00:00Z"}),
        ("sk-new-xyz", {"doc_id": "sk-new-xyz", "title": "New Doc", "scope": "memo",
                        "updated_at": "2026-02-01T00:00:00Z"}),
        ("sk-deleted", {"deleted": True, "title": "gone"}),
    ]
    monkeypatch.setattr(mysql_client, "_query_rows", lambda entity, pk: fake_rows)

    docs = mysql_client.list_documents("proj")
    by_title = {d["title"]: d for d in docs}

    assert by_title["Old SPEC"]["doc_id"] == "sk-migrated-abc"
    assert by_title["New Doc"]["doc_id"] == "sk-new-xyz"
    assert "gone" not in by_title
    assert all(d["doc_id"] for d in docs)


def test_list_documents_prefers_payload_doc_id_when_present(monkeypatch):
    monkeypatch.setattr(
        mysql_client, "_query_rows",
        lambda entity, pk: [("sk-x", {"doc_id": "payload-id", "title": "T",
                                      "updated_at": "2026-01-01"})],
    )
    docs = mysql_client.list_documents("proj")
    assert docs[0]["doc_id"] == "payload-id"
