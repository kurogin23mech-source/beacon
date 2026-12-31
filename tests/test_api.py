import sys
import os
import copy
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ["BEACON_OPERATIONS_BACKEND"] = "mock"

import firestore_client

_store: dict[str, dict] = {}


def mock_get_project(project_id: str):
    data = _store.get(project_id)
    return copy.deepcopy(data) if data else None


def mock_save_project(project_id: str, data: dict):
    _store[project_id] = copy.deepcopy(data)


def mock_list_projects():
    return [
        {"project_id": pid, "name": data.get("name", ""), "objective": data.get("objective", "")}
        for pid, data in _store.items()
    ]


firestore_client.get_project = mock_get_project
firestore_client.save_project = mock_save_project
firestore_client.list_projects = mock_list_projects

_docs_store: dict[str, list[dict]] = {}


def mock_list_documents(project_id: str):
    return copy.deepcopy(_docs_store.get(project_id, []))


firestore_client.list_documents = mock_list_documents

from fastapi.testclient import TestClient
import app as app_module

_store_router_module = app_module.db
_store_router_module.get_project = mock_get_project
_store_router_module.save_project = mock_save_project
_store_router_module.list_projects = mock_list_projects
_store_router_module.list_documents = mock_list_documents

app_module._auth_enabled = False

app = app_module.app
client = TestClient(app)

PROJECT_ID = "test-project"
SEED_PROJECT = {
    "name": "Test",
    "milestones": [
        {
            "id": "ms-1", "title": "First milestone", "status": "in_progress",
            "progress": 20, "target_date": "2026-06-01", "commits": [],
            "entries": [
                {
                    "id": "e-1", "type": "task", "description": "Task one",
                    "status": "todo", "date": "2026-05-11",
                    "created_at": "2026-05-11", "done_at": None, "meta": {},
                },
            ],
        },
        {
            "id": "ms-2", "title": "Second milestone", "status": "todo",
            "progress": 0, "target_date": "", "commits": [], "entries": [],
        },
    ],
}


@pytest.fixture(autouse=True)
def reset_store():
    firestore_client.get_project = mock_get_project
    firestore_client.save_project = mock_save_project
    firestore_client.list_projects = mock_list_projects
    firestore_client.list_documents = mock_list_documents
    _store_router_module.get_project = mock_get_project
    _store_router_module.save_project = mock_save_project
    _store_router_module.list_projects = mock_list_projects
    _store_router_module.list_documents = mock_list_documents
    _store.clear()
    _store[PROJECT_ID] = copy.deepcopy(SEED_PROJECT)
    _docs_store.clear()
    yield
    _store.clear()
    _docs_store.clear()


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_health_degraded_when_prod_firebase_missing_client_id(monkeypatch):
    monkeypatch.setenv("BEACON_ENV", "prod")
    monkeypatch.setenv("BEACON_AUTH_PROVIDER", "firebase")
    monkeypatch.delenv("BEACON_OAUTH_CLIENT_ID", raising=False)
    r = client.get("/health")
    assert r.status_code == 503
    assert "BEACON_OAUTH_CLIENT_ID" in r.json()["detail"]


def test_health_ok_when_prod_firebase_has_client_id(monkeypatch):
    monkeypatch.setenv("BEACON_ENV", "prod")
    monkeypatch.setenv("BEACON_AUTH_PROVIDER", "firebase")
    monkeypatch.setenv(
        "BEACON_OAUTH_CLIENT_ID", "some-id.apps.googleusercontent.com"
    )
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_health_ok_in_dev_even_without_client_id(monkeypatch):
    monkeypatch.setenv("BEACON_ENV", "dev")
    monkeypatch.setenv("BEACON_AUTH_PROVIDER", "firebase")
    monkeypatch.delenv("BEACON_OAUTH_CLIENT_ID", raising=False)
    r = client.get("/health")
    assert r.status_code == 200


def test_prod_readiness_reports_missing_client_id():
    fails = app_module.evaluate_prod_readiness("prod", "firebase", {})
    assert len(fails) == 1
    assert "BEACON_OAUTH_CLIENT_ID" in fails[0]


def test_prod_readiness_clean_when_client_id_present():
    env = {"BEACON_OAUTH_CLIENT_ID": "some-id.apps.googleusercontent.com"}
    assert app_module.evaluate_prod_readiness("prod", "firebase", env) == []


def test_prod_readiness_lax_outside_prod_firebase():
    assert app_module.evaluate_prod_readiness("dev", "firebase", {}) == []
    assert app_module.evaluate_prod_readiness("prod", "cognito", {}) == []


def test_prod_readiness_is_declarative_new_check_picked_up(monkeypatch):
    extra = {
        "env_var": "BEACON_MADE_UP_REQUIRED",
        "applies": lambda env, provider: env == "prod",
        "detail": "BEACON_MADE_UP_REQUIRED is unset",
    }
    monkeypatch.setattr(
        app_module, "_PROD_READINESS_CHECKS",
        app_module._PROD_READINESS_CHECKS + [extra],
    )
    fails = app_module.evaluate_prod_readiness("prod", "firebase", {})
    assert any("BEACON_MADE_UP_REQUIRED" in f for f in fails)


def test_auth_config_firebase_client_id_comes_from_env_not_hardcode(monkeypatch):
    monkeypatch.setattr(app_module, "_AUTH_PROVIDER", "firebase", raising=False)
    monkeypatch.setenv(
        "BEACON_OAUTH_CLIENT_ID", "explicit.apps.googleusercontent.com"
    )
    r = client.get("/api/auth/config")
    assert r.status_code == 200
    assert r.json()["client_id"] == "explicit.apps.googleusercontent.com"

    monkeypatch.delenv("BEACON_OAUTH_CLIENT_ID", raising=False)
    r2 = client.get("/api/auth/config")
    assert r2.json()["client_id"] == "", (
        "hardcoded default must be gone: empty env → empty client_id"
    )


def test_create_project():
    r = client.post("/api/projects/new-project",
                    json={"name": "New Project", "objective": "Test"})
    assert r.status_code == 200
    assert r.json()["status"] == "created"
    assert "new-project" in _store
    assert _store["new-project"].get("schema_version") == 2


def test_existing_project_remains_legacy_v1():
    assert "schema_version" not in _store[PROJECT_ID]
    ms_id = _store[PROJECT_ID]["milestones"][0]["id"]
    r = client.patch(
        f"/api/projects/{PROJECT_ID}/milestones/{ms_id}",
        json={"title": "still v1"},
    )
    assert r.status_code == 200
    assert _store[PROJECT_ID]["milestones"][0]["title"] == "still v1"
    assert "schema_version" not in _store[PROJECT_ID]


def test_create_project_duplicate():
    r = client.post(f"/api/projects/{PROJECT_ID}",
                    json={"name": "Dupe"})
    assert r.status_code == 409


def test_get_project():
    r = client.get(f"/api/projects/{PROJECT_ID}")
    assert r.status_code == 200
    assert r.json()["name"] == "Test"
    assert len(r.json()["milestones"]) == 2


def test_get_project_enriches_task_counts():
    r = client.get(f"/api/projects/{PROJECT_ID}")
    assert r.status_code == 200
    ms_by_id = {m["id"]: m for m in r.json()["milestones"]}
    assert ms_by_id["ms-1"]["total_tasks"] == 1
    assert ms_by_id["ms-1"]["done_tasks"] == 0
    assert ms_by_id["ms-2"]["total_tasks"] == 0
    assert ms_by_id["ms-2"]["done_tasks"] == 0


def test_get_project_not_found():
    r = client.get("/api/projects/nonexistent")
    assert r.status_code == 404


def test_get_project_slim_drops_entries(client_for_slim=None):
    r = client.get(f"/api/projects/{PROJECT_ID}?slim=true")
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "Test"
    for ms in body["milestones"]:
        assert "entries" not in ms, f"milestone {ms['id']} leaked entries in slim mode"
        assert "total_tasks" in ms
        assert "done_tasks" in ms


def test_get_project_slim_drops_tab_scoped_arrays():
    r = client.get(f"/api/projects/{PROJECT_ID}?slim=true")
    assert r.status_code == 200
    body = r.json()
    for tab_scoped in ("pushes", "deployments", "worktree_sessions"):
        assert tab_scoped not in body, (
            f"slim leaked tab-scoped array '{tab_scoped}' "
            f"(WS frame will be inflated for projects that have any history)"
        )


def test_get_project_pushes_endpoint():
    r = client.get(f"/api/projects/{PROJECT_ID}/pushes")
    assert r.status_code == 200
    body = r.json()
    assert "pushes" in body
    assert isinstance(body["pushes"], list)


def test_get_project_deployments_endpoint():
    r = client.get(f"/api/projects/{PROJECT_ID}/deployments")
    assert r.status_code == 200
    body = r.json()
    assert "deployments" in body
    assert isinstance(body["deployments"], list)


def test_get_project_worktree_sessions_endpoint():
    r = client.get(f"/api/projects/{PROJECT_ID}/worktree-sessions")
    assert r.status_code == 200
    body = r.json()
    assert "worktree_sessions" in body
    assert isinstance(body["worktree_sessions"], list)


def test_get_milestone_entries_returns_full_tree():
    r = client.get(f"/api/projects/{PROJECT_ID}/milestones/ms-1/entries")
    assert r.status_code == 200
    body = r.json()
    assert body["milestone_id"] == "ms-1"
    assert isinstance(body["entries"], list)
    assert len(body["entries"]) >= 1


def test_get_milestone_entries_missing_milestone():
    r = client.get(f"/api/projects/{PROJECT_ID}/milestones/ms-nonexistent/entries")
    assert r.status_code == 404


def test_put_project():
    new_data = {"name": "Updated", "milestones": []}
    r = client.put(f"/api/projects/{PROJECT_ID}", json=new_data)
    assert r.status_code == 200
    assert _store[PROJECT_ID]["name"] == "Updated"


def test_put_project_invalid():
    r = client.put(f"/api/projects/{PROJECT_ID}", json={"bad": "data"})
    assert r.status_code == 400


def test_create_milestone():
    r = client.post(f"/api/projects/{PROJECT_ID}/milestones",
                    json={"title": "New MS", "target_date": "2026-12-31", "priority": "medium"})
    assert r.status_code == 200
    assert r.json()["ms_id"] == "ms-3"
    assert len(_store[PROJECT_ID]["milestones"]) == 3


def test_create_milestone_with_description():
    r = client.post(f"/api/projects/{PROJECT_ID}/milestones",
                    json={"title": "Desc MS", "description": "A goal", "priority": "medium"})
    assert r.status_code == 200
    ms_id = r.json()["ms_id"]
    ms = next(m for m in _store[PROJECT_ID]["milestones"] if m["id"] == ms_id)
    assert ms["description"] == "A goal"


def test_get_milestone():
    r = client.get(f"/api/projects/{PROJECT_ID}/milestones/ms-1")
    assert r.status_code == 200
    assert r.json()["title"] == "First milestone"
    assert r.json()["total_tasks"] == 1


def test_get_milestone_not_found():
    r = client.get(f"/api/projects/{PROJECT_ID}/milestones/ms-99")
    assert r.status_code == 404


def test_update_milestone():
    r = client.patch(f"/api/projects/{PROJECT_ID}/milestones/ms-1",
                     json={"title": "Updated title", "progress": "50"})
    assert r.status_code == 200
    assert r.json()["title"] == "Updated title"
    assert r.json()["progress"] == 50


def test_update_milestone_description():
    r = client.patch(f"/api/projects/{PROJECT_ID}/milestones/ms-1",
                     json={"description": "Updated desc"})
    assert r.status_code == 200
    ms = _store[PROJECT_ID]["milestones"][0]
    assert ms["description"] == "Updated desc"


def test_update_milestone_invalid_status():
    r = client.patch(f"/api/projects/{PROJECT_ID}/milestones/ms-1",
                     json={"status": "bogus"})
    assert r.status_code == 400


def test_done_milestone():
    r = client.post(f"/api/projects/{PROJECT_ID}/milestones/ms-1/done")
    assert r.status_code == 200
    assert r.json()["status"] == "done"


def test_delete_milestone():
    r = client.delete(f"/api/projects/{PROJECT_ID}/milestones/ms-1")
    assert r.status_code == 200
    assert r.json()["status"] == "cancelled"


def test_create_entry():
    r = client.post(f"/api/projects/{PROJECT_ID}/milestones/ms-1/entries",
                    json={"description": "New task", "date": "2026-05-11", "priority": "medium"})
    assert r.status_code == 200
    assert r.json()["entry_id"] == "e-2"


def test_create_entry_with_detail():
    r = client.post(f"/api/projects/{PROJECT_ID}/milestones/ms-1/entries",
                    json={"description": "Detailed task", "detail": "Some details", "priority": "medium"})
    assert r.status_code == 200
    entries = _store[PROJECT_ID]["milestones"][0]["entries"]
    assert entries[-1]["detail"] == "Some details"


def test_update_entry():
    r = client.patch(f"/api/projects/{PROJECT_ID}/entries/e-1",
                     json={"description": "Updated task"})
    assert r.status_code == 200
    assert r.json()["description"] == "Updated task"


def test_update_entry_not_found():
    r = client.patch(f"/api/projects/{PROJECT_ID}/entries/e-99",
                     json={"description": "nope"})
    assert r.status_code == 400


def test_done_entry():
    r = client.post(f"/api/projects/{PROJECT_ID}/entries/e-1/done"
                    "?reason=AC を照合して完了と判断")
    assert r.status_code == 200
    assert r.json()["status"] == "done"


def test_done_entry_records_decision_arm_event(monkeypatch):
    captured = []
    monkeypatch.setattr(_store_router_module, "append_decision_event",
                        lambda pid, rec: captured.append((pid, rec)))
    r = client.post(f"/api/projects/{PROJECT_ID}/entries/e-1/done"
                    "?reason=AC を照合して完了と判断")
    assert r.status_code == 200
    arm = [rec for (_pid, rec) in captured if rec.get("kind") == "task-done"]
    assert len(arm) == 1
    rec = arm[0]
    assert rec["decision"] == "done"
    assert rec["rationale"] == "AC を照合して完了と判断"
    assert rec["decided_by"] == "autonomous-AI"
    assert rec["evidence"] == []
    assert rec["related"]["task_id"] == "e-1"


def test_done_entry_respects_decided_by_override(monkeypatch):
    captured = []
    monkeypatch.setattr(_store_router_module, "append_decision_event",
                        lambda pid, rec: captured.append(rec))
    r = client.post(
        f"/api/projects/{PROJECT_ID}/entries/e-1/done?decided_by=human-delegated"
        "&reason=人が完了と判断")
    assert r.status_code == 200
    assert captured[0]["decided_by"] == "human-delegated"


def test_done_entry_rejects_bad_decided_by(monkeypatch):
    captured = []
    monkeypatch.setattr(_store_router_module, "append_decision_event",
                        lambda pid, rec: captured.append(rec))
    r = client.post(
        f"/api/projects/{PROJECT_ID}/entries/e-1/done?decided_by=the-vibes"
        "&reason=x")
    assert r.status_code == 400
    assert "decided_by" in r.json()["detail"]
    assert captured == []


def test_done_milestone_rejects_bad_decided_by(monkeypatch):
    captured = []
    monkeypatch.setattr(_store_router_module, "append_decision_event",
                        lambda pid, rec: captured.append(rec))
    r = client.post(
        f"/api/projects/{PROJECT_ID}/milestones/ms-1/done?decided_by=the-vibes")
    assert r.status_code == 400
    assert "decided_by" in r.json()["detail"]
    assert captured == []


def test_done_milestone_records_completion_verdict(monkeypatch):
    captured = []
    monkeypatch.setattr(_store_router_module, "append_decision_event",
                        lambda pid, rec: captured.append(rec))
    r = client.post(f"/api/projects/{PROJECT_ID}/milestones/ms-1/done")
    assert r.status_code == 200
    arm = [rec for rec in captured if rec.get("kind") == "completion-verdict"]
    assert len(arm) == 1
    assert arm[0]["decision"] == "done"
    assert arm[0]["decided_by"] == "AI-proposed-human-chose"
    assert arm[0]["evidence"] == []
    assert arm[0]["related"]["target_id"] == "ms-1"


def test_delete_entry():
    r = client.request(
        "DELETE", f"/api/projects/{PROJECT_ID}/entries/e-1",
        json={"reason": "重複起票だったため"})
    assert r.status_code == 200
    assert r.json()["status"] == "cancelled"


def test_delete_entry_refuses_without_an_audit_entry():
    r = client.delete(f"/api/projects/{PROJECT_ID}/entries/e-1")
    assert r.status_code == 400
    assert "audit entry" in r.json()["detail"]


def test_delete_entry_accepts_an_explicit_waiver():
    r = client.request(
        "DELETE", f"/api/projects/{PROJECT_ID}/entries/e-1",
        json={"acknowledge": True})
    assert r.status_code == 200


def test_record_decision_appends_to_stream(monkeypatch):
    captured = []
    monkeypatch.setattr(_store_router_module, "append_decision_event",
                        lambda pid, rec: (captured.append((pid, rec)) or "dec-x"))
    r = client.post(
        f"/api/projects/{PROJECT_ID}/decisions",
        json={
            "kind": "review-adjudication", "decision": "approve",
            "rationale": "指摘 2 件を精査し受容",
            "decided_by": "autonomous-AI",
            "evidence": ["pr:e-42", "finding:N+1"],
            "related": {"task_id": "e-42"},
        },
        headers={"X-Beacon-Session": "sv-abc"},
    )
    assert r.status_code == 200
    assert r.json()["kind"] == "review-adjudication"
    assert len(captured) == 1
    _pid, rec = captured[0]
    assert rec["decision"] == "approve"
    assert rec["decided_by"] == "autonomous-AI"
    assert rec["evidence"] == ["pr:e-42", "finding:N+1"]
    assert rec["who"]["session_id"] == "sv-abc"
    assert rec["related"]["task_id"] == "e-42"


def test_record_decision_accepts_decided_by_with_empty_evidence(monkeypatch):
    captured = []
    monkeypatch.setattr(_store_router_module, "append_decision_event",
                        lambda pid, rec: (captured.append(rec) or "dec-y"))
    r = client.post(
        f"/api/projects/{PROJECT_ID}/decisions",
        json={"kind": "review-adjudication", "decision": "approve",
              "decided_by": "autonomous-AI"},
    )
    assert r.status_code == 200
    assert len(captured) == 1
    assert captured[0]["decided_by"] == "autonomous-AI"
    assert captured[0]["evidence"] == []


def test_record_decision_rejects_unknown_related_key(monkeypatch):
    captured = []
    monkeypatch.setattr(_store_router_module, "append_decision_event",
                        lambda pid, rec: (captured.append(rec) or "dec-z"))
    r = client.post(
        f"/api/projects/{PROJECT_ID}/decisions",
        json={"kind": "review-adjudication", "decision": "approve",
              "related": {"task_id": "e-42", "pr_number": "710"}},
    )
    assert r.status_code == 400
    assert "pr_number" in r.json().get("detail", "")
    assert captured == []


def test_record_decision_rejects_empty_kind():
    r = client.post(
        f"/api/projects/{PROJECT_ID}/decisions",
        json={"kind": "", "decision": "approve"})
    assert r.status_code == 400


def test_record_decision_unknown_project_404():
    r = client.post(
        "/api/projects/no-such-project/decisions",
        json={"kind": "log-backstop", "decision": "noted"})
    assert r.status_code == 404


def test_list_decisions_reads_stream(monkeypatch):
    rows = [
        {"decision_id": "dec-1", "kind": "task-done", "decision": "done",
         "decided_by": "autonomous-AI", "evidence": ["task:e-1"], "rationale": "AC met"},
        {"decision_id": "dec-2", "kind": "review-adjudication", "decision": "approve",
         "decided_by": "autonomous-AI", "evidence": ["pr:e-2"]},
    ]
    monkeypatch.setattr(_store_router_module, "list_decision_events",
                        lambda pid, kind="", limit=100, since="", session="",
                        target="", exclude_kinds=None: list(rows))
    r = client.get(f"/api/projects/{PROJECT_ID}/decisions")
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 2
    assert [d["decision_id"] for d in body["decisions"]] == ["dec-1", "dec-2"]


def test_list_decisions_filters_by_kind(monkeypatch):
    rows = [
        {"decision_id": "dec-1", "kind": "task-done", "decision": "done"},
        {"decision_id": "dec-2", "kind": "review-adjudication", "decision": "approve"},
    ]
    def _fake(pid, kind="", limit=100, since="", session="", target="",
              exclude_kinds=None):
        return [r for r in rows if not kind or r.get("kind") == kind]
    monkeypatch.setattr(_store_router_module, "list_decision_events", _fake)
    r = client.get(f"/api/projects/{PROJECT_ID}/decisions?kind=task-done")
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 1
    assert body["decisions"][0]["kind"] == "task-done"


def test_list_decisions_forwards_session_and_target(monkeypatch):
    seen = {}

    def _fake(pid, kind="", limit=100, since="", session="", target="",
              exclude_kinds=None):
        seen["session"] = session
        seen["target"] = target
        return []
    monkeypatch.setattr(_store_router_module, "list_decision_events", _fake)
    r = client.get(
        f"/api/projects/{PROJECT_ID}/decisions?session=sv-abc&target=ms-9")
    assert r.status_code == 200
    assert seen == {"session": "sv-abc", "target": "ms-9"}


def test_list_decisions_excludes_non_decision_kinds_by_default(monkeypatch):
    seen = {}

    def _fake(pid, kind="", limit=100, since="", session="", target="",
              exclude_kinds=None):
        seen["kind"] = kind
        seen["exclude_kinds"] = (sorted(exclude_kinds) if exclude_kinds else None)
        return []
    monkeypatch.setattr(_store_router_module, "list_decision_events", _fake)

    r = client.get(f"/api/projects/{PROJECT_ID}/decisions")
    assert r.status_code == 200
    assert seen["exclude_kinds"] == ["dm-send"]
    assert r.json()["excluded_kinds"] == ["dm-send"]


def test_list_decisions_explicit_kind_disables_the_default_exclusion(monkeypatch):
    seen = {}

    def _fake(pid, kind="", limit=100, since="", session="", target="",
              exclude_kinds=None):
        seen["kind"] = kind
        seen["exclude_kinds"] = exclude_kinds
        return []
    monkeypatch.setattr(_store_router_module, "list_decision_events", _fake)

    r = client.get(f"/api/projects/{PROJECT_ID}/decisions?kind=dm-send")
    assert r.status_code == 200
    assert seen["kind"] == "dm-send"
    assert seen["exclude_kinds"] is None
    assert r.json()["excluded_kinds"] == []


def test_list_decisions_unknown_project_404():
    r = client.get("/api/projects/no-such-project/decisions")
    assert r.status_code == 404


import deliverable_resolve as _dr_mod


def test_list_deliverables_wraps_resolver(monkeypatch):
    rows = [
        {"target_class": "milestone", "kind": "feature-map", "label": "機能",
         "projector": "changelog", "ref": "",
         "resolved": {"strategy": "changelog", "found": True,
                      "count_active": 3,
                      "categories": [{"category": "A1", "count": 2},
                                     {"category": "A2", "count": 1}]}},
    ]
    monkeypatch.setattr(_dr_mod, "resolve_project_deliverables",
                        lambda data: list(rows))
    r = client.get(f"/api/projects/{PROJECT_ID}/deliverables")
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 1
    assert body["all_resolved"] is True
    assert body["unresolved"] == []
    d = body["deliverables"][0]
    assert d["label"] == "機能"
    assert d["resolved"]["count_active"] == 3
    assert [c["category"] for c in d["resolved"]["categories"]] == ["A1", "A2"]


def test_list_deliverables_reports_unresolved(monkeypatch):
    rows = [
        {"target_class": "milestone", "kind": "feature-map", "label": "機能",
         "projector": "changelog", "ref": "map:app",
         "resolved": {"strategy": "changelog", "found": False,
                      "error": "changelog missing"}},
    ]
    monkeypatch.setattr(_dr_mod, "resolve_project_deliverables",
                        lambda data: list(rows))
    r = client.get(f"/api/projects/{PROJECT_ID}/deliverables")
    assert r.status_code == 200
    body = r.json()
    assert body["all_resolved"] is False
    assert body["unresolved"] == ["map:app"]


def test_list_deliverables_unknown_project_404():
    r = client.get("/api/projects/no-such-project/deliverables")
    assert r.status_code == 404


def test_log_commit():
    r = client.post(f"/api/projects/{PROJECT_ID}/log", json={
        "hash": "abc1234", "message": "Fix bug",
        "date": "2026-05-11", "ms_id": "ms-1",
    })
    assert r.status_code == 200
    assert r.json()["status"] == "logged"


def test_log_duplicate():
    client.post(f"/api/projects/{PROJECT_ID}/log", json={
        "hash": "abc1234", "message": "Fix bug",
        "date": "2026-05-11", "ms_id": "ms-1",
    })
    r = client.post(f"/api/projects/{PROJECT_ID}/log", json={
        "hash": "abc1234", "message": "Fix bug",
        "date": "2026-05-11", "ms_id": "ms-1",
    })
    assert r.json()["status"] == "duplicate"


def test_log_with_progress():
    r = client.post(f"/api/projects/{PROJECT_ID}/log", json={
        "hash": "abc1234", "message": "Fix bug",
        "date": "2026-05-11", "ms_id": "ms-1", "progress": "40",
    })
    assert r.status_code == 200
    assert _store[PROJECT_ID]["milestones"][0]["progress"] == 40


def test_update_summary_is_deprecated_no_op():
    _store[PROJECT_ID]["summary"] = "previous value"

    r = client.patch(f"/api/projects/{PROJECT_ID}/summary",
                     json={"text": "would-be new summary"})

    assert r.status_code == 200
    body = r.json()
    assert body["summary"] == "previous value"
    assert body.get("write_ignored") is True
    assert body.get("deprecated_since") == "e-1040"
    assert r.headers.get("Deprecation") == "true"
    assert "Sunset" in r.headers
    assert _store[PROJECT_ID]["summary"] == "previous value"


def test_auth_required_when_enabled():
    original = app_module._auth_enabled
    try:
        app_module._auth_enabled = True
        r = client.get("/api/projects")
        assert r.status_code == 401
    finally:
        app_module._auth_enabled = original


def test_auth_invalid_token():
    original = app_module._auth_enabled
    try:
        app_module._auth_enabled = True
        r = client.get("/api/projects",
                       headers={"Authorization": "Bearer invalid-token"})
        assert r.status_code == 401
    finally:
        app_module._auth_enabled = original


def test_health_no_auth():
    original = app_module._auth_enabled
    try:
        app_module._auth_enabled = True
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"
    finally:
        app_module._auth_enabled = original


def test_search_endpoint_returns_unified_results():
    _docs_store[PROJECT_ID] = [
        {"doc_id": "spec-1", "title": "First milestone SPEC",
         "scope": "spec", "milestone": "ms-1",
         "content": "Design doc for first milestone.",
         "updated_at": "2026-05-11T00:00:00Z"},
    ]

    r = client.get(f"/api/projects/{PROJECT_ID}/search", params={"q": "first"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "results" in body
    assert "facets" in body
    assert "total" in body

    types = {r["entity_type"] for r in body["results"]}
    assert "milestone" in types, types
    assert "document" in types, types


def test_search_endpoint_type_filter():
    _docs_store[PROJECT_ID] = [
        {"doc_id": "spec-1", "title": "Auth SPEC",
         "scope": "spec", "milestone": "ms-1",
         "content": "Auth design", "updated_at": "2026-05-11T00:00:00Z"},
    ]
    r = client.get(f"/api/projects/{PROJECT_ID}/search",
                   params={"q": "auth", "type": "document"})
    assert r.status_code == 200, r.text
    body = r.json()
    types = {x["entity_type"] for x in body["results"]}
    assert types <= {"document"}, types


def test_search_endpoint_empty_query_returns_recent():
    r = client.get(f"/api/projects/{PROJECT_ID}/search")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] >= 0
    assert isinstance(body["results"], list)


def test_search_endpoint_facets_present():
    r = client.get(f"/api/projects/{PROJECT_ID}/search", params={"q": "milestone"})
    assert r.status_code == 200
    body = r.json()
    assert "type" in body["facets"]
    assert "status" in body["facets"]


def test_search_endpoint_scope_filter_documents():
    _docs_store[PROJECT_ID] = [
        {"doc_id": "core-1", "title": "Memory layer principle",
         "scope": "core", "content": "Memory layer is passive",
         "updated_at": "2026-05-01T00:00:00Z"},
        {"doc_id": "spec-1", "title": "Auth SPEC",
         "scope": "spec", "milestone": "ms-1",
         "content": "Auth design", "updated_at": "2026-05-11T00:00:00Z"},
    ]
    r = client.get(f"/api/projects/{PROJECT_ID}/search",
                   params={"type": "document", "scope": "spec"})
    assert r.status_code == 200, r.text
    body = r.json()
    scopes = {x.get("scope") for x in body["results"]}
    assert scopes == {"spec"}, scopes
