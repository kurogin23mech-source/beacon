import json
import os
import subprocess

import pytest

REPO = os.path.join(os.path.dirname(__file__), "..")
BEACON = os.path.join(REPO, "bin", "beacon")

_SALES_PROJECT = {
    "name": "SalesDocRegression",
    "profession": "sales",
    "milestones": [],
    "opportunities": [{"id": "opp-1", "label": "Acme 商談", "phase": "商談準備",
                       "status": "open", "account_id": "acc-1", "activities": []}],
    "accounts": [{"id": "acc-1", "name": "Acme", "label": "Acme",
                  "phase": "リード", "contacts": []}],
    "documents": [],
}


@pytest.fixture()
def sales_project(tmp_path):
    beacon_dir = tmp_path / ".beacon"
    beacon_dir.mkdir()
    (beacon_dir / "project.json").write_text(
        json.dumps(_SALES_PROJECT, ensure_ascii=False), encoding="utf-8")
    return tmp_path


def _run(cwd, *args):
    return subprocess.run([BEACON, *args], cwd=str(cwd),
                          capture_output=True, text=True)


def test_doc_add_no_target_succeeds_in_sales(sales_project):
    r = _run(sales_project, "doc", "add", "顧客メモ", "--scope", "memo",
             "--content", "初回接触の所感")
    assert r.returncode == 0, r.stderr


def test_doc_add_linked_to_account_succeeds_and_resolves(sales_project):
    r = _run(sales_project, "doc", "add", "Acme dossier", "--scope", "memo",
             "--account", "acc-1", "--content", "組織図メモ")
    assert r.returncode == 0, r.stderr
    lst = _run(sales_project, "doc", "list", "--account", "acc-1", "--json")
    assert lst.returncode == 0, lst.stderr
    docs = json.loads(lst.stdout)
    assert len(docs) == 1 and docs[0].get("target") == "acc-1"


def test_doc_update_succeeds_in_sales(sales_project):
    _run(sales_project, "doc", "add", "Acme dossier", "--scope", "memo",
         "--account", "acc-1", "--content", "v1")
    r = _run(sales_project, "doc", "update", "acme-dossier", "--content", "v2")
    assert r.returncode == 0, r.stderr


def test_doc_delete_succeeds_in_sales(sales_project):
    _run(sales_project, "doc", "add", "捨てるメモ", "--scope", "memo",
         "--content", "x")
    r = _run(sales_project, "doc", "delete", "捨てるメモ", "--reason", "cleanup")
    assert r.returncode == 0, r.stderr
