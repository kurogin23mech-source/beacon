import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands_shared as cs


def _project():
    return {
        "profession": "sales",
        "milestones": [{"id": "ms-1", "status": "in_progress"}],
        "operations": [{"id": "op-1", "status": "open"}],
        "opportunities": [
            {"id": "opp-4", "label": "株式会社abs：AI/業務自動化の提案検討",
             "status": "open", "phase": "初回打診"}],
    }


class _FakeClient:
    def __init__(self, session_doc=None):
        self.intent_calls = []
        self._session_doc = session_doc or {}

    def upsert_session_intent(self, project_id, session_id, **kw):
        self.intent_calls.append((project_id, session_id, kw))
        return {"status": "ok"}

    def get_session(self, project_id, session_id):
        return self._session_doc


def _wire(monkeypatch, client, *, sid="sv-me", api_url="https://api.test"):
    monkeypatch.setattr(cs, "_resolve_session_id", lambda: sid)
    monkeypatch.setattr(cs, "_get_api_client",
                        lambda: (client, {"api_url": api_url,
                                          "project_id": "proj-1"}))
    monkeypatch.setattr(cs, "_resolve_bus_project_id", lambda config: "proj-1")
    import agent
    monkeypatch.setattr(agent, "get_actor", lambda: {"machine": "m", "agent": "a"})


def test_claim_declares_working_target_for_opportunity(monkeypatch):
    client = _FakeClient()
    _wire(monkeypatch, client)
    data = _project()

    assert cs._claim_occupation_for_work(data, "opp-4") is True

    assert len(client.intent_calls) == 1
    pid, sid, kw = client.intent_calls[0]
    assert (pid, sid) == ("proj-1", "sv-me")
    tgt = kw["working_target"]["target"]
    assert tgt["kind"] == "opportunity"
    assert tgt["id"] == "opp-4"
    assert tgt["title"] == "株式会社abs：AI/業務自動化の提案検討"


def test_release_of_own_claim_clears_matching_declaration(monkeypatch):
    session_doc = {"intent": {"working_target": {
        "target": {"kind": "opportunity", "id": "opp-4"}}}}
    client = _FakeClient(session_doc=session_doc)
    _wire(monkeypatch, client)
    data = _project()
    cs._claim_occupation_for_work(data, "opp-4")
    client.intent_calls.clear()

    cs._release_occupation_for_transition(data, "opp-4", reason="phase-advance")

    assert client.intent_calls == [("proj-1", "sv-me", {"working_target": {}})]


def test_release_leaves_declaration_pointing_elsewhere(monkeypatch):
    session_doc = {"intent": {"working_target": {
        "target": {"kind": "operation", "id": "op-1"}}}}
    client = _FakeClient(session_doc=session_doc)
    _wire(monkeypatch, client)
    data = _project()
    cs._claim_occupation_for_work(data, "opp-4")
    client.intent_calls.clear()

    cs._release_occupation_for_transition(data, "opp-4", reason="done")

    assert client.intent_calls == []


def test_release_of_another_sessions_claim_does_not_touch_declaration(monkeypatch):
    client = _FakeClient()
    _wire(monkeypatch, client)
    data = _project()
    import core
    core.claim_occupation(data, "opp-4", session_id="sv-other")

    cs._release_occupation_for_transition(data, "opp-4", reason="takeover")

    assert client.intent_calls == []


def test_prod_write_is_refused_from_test_context(monkeypatch):
    client = _FakeClient()
    _wire(monkeypatch, client, api_url="https://beacon-ai.dev")
    data = _project()

    assert cs._claim_occupation_for_work(data, "opp-4") is True

    assert client.intent_calls == []


def test_local_mode_is_silent_and_claim_still_lands(monkeypatch):
    monkeypatch.setattr(cs, "_resolve_session_id", lambda: "sv-me")

    def _exit():
        raise SystemExit(1)

    monkeypatch.setattr(cs, "_get_api_client", _exit)
    import agent
    monkeypatch.setattr(agent, "get_actor", lambda: {})
    data = _project()

    assert cs._claim_occupation_for_work(data, "opp-4") is True
    assert data["opportunities"][0]["occupation"]["session_id"] == "sv-me"
