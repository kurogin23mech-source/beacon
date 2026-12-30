from __future__ import annotations

import json
import os

import pytest

import cmd_recap
import date_window as dw


_ENV_KEYS = ("BEACON_SINCE", "BEACON_FROM", "BEACON_TO", "BEACON_LIMIT",
             "BEACON_EVIDENCE", "BEACON_JSON", "BEACON_RECAP_PROJECT")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in _ENV_KEYS:
        monkeypatch.delenv(k, raising=False)


@pytest.fixture(scope="module", autouse=True)
def _no_env_leak():
    before = {k: v for k, v in os.environ.items() if k.startswith("BEACON_")}
    yield
    after = {k: v for k, v in os.environ.items() if k.startswith("BEACON_")}
    added = {k: after[k] for k in set(after) - set(before)}
    changed = {k: (before[k], after[k]) for k in set(after) & set(before)
               if before[k] != after[k]}
    assert not added and not changed, (
        f"this module leaked env state (added={added}, changed={changed}). "
        "Use monkeypatch.setenv, never a raw os.environ write — a raw write "
        "survives teardown and reaches every later test in the process.")


@pytest.fixture(autouse=True)
def _no_real_store(monkeypatch):
    import store as _store

    def _refuse(*_a, **_k):
        raise AssertionError(
            "a test in this file reached the REAL store (store.get_store). "
            "Stub the dependency — a cmd_recap unit test must not touch the "
            "live project store, which resolves/creates a session file and "
            "then gets attributed to an unrelated test.")

    monkeypatch.setattr(_store, "get_store", _refuse)


_YESTERDAY_FROM, _YESTERDAY_TO = dw.parse_since("yesterday")


def _project(pid="p-test", *, commit_at=None):
    commit_at = _YESTERDAY_FROM if commit_at is None else commit_at
    return {
        "project_id": pid, "name": pid.upper(),
        "milestones": [{
            "id": "ms-1", "title": "the work", "status": "in_progress",
            "created_at": "2026-01-01T00:00:00Z",
            "entries": [{"id": "e-1", "type": "commit", "description": "did a thing",
                         "created_at": commit_at}],
        }],
    }


def _stub_store(monkeypatch, documents=()):
    import store as _store

    class _S:
        def list_documents(self):
            return list(documents)

    monkeypatch.setattr(_store, "get_store", lambda *a, **k: _S())


@pytest.fixture
def local(monkeypatch):
    monkeypatch.setattr(cmd_recap, "_is_cloud_mode", lambda: False)
    monkeypatch.setattr(cmd_recap, "load_project", lambda: _project())
    _stub_store(monkeypatch)
    return _project()


def _run(handler, capsys, monkeypatch, **env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("BEACON_JSON", "1")
    handler()
    return json.loads(capsys.readouterr().out)


def test_since_and_from_to_together_is_refused(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_SINCE", "yesterday")
    monkeypatch.setenv("BEACON_FROM", "2026-10-14")
    monkeypatch.setenv("BEACON_TO", "2026-10-14")
    with pytest.raises(SystemExit) as exc:
        cmd_recap._resolve_window()
    assert exc.value.code == 1
    assert "mutually exclusive" in capsys.readouterr().err


@pytest.mark.parametrize("given,missing", [
    ({"BEACON_TO": "2026-10-14"}, "--from"),
    ({"BEACON_FROM": "2026-10-14"}, "--to"),
])
def test_one_sided_explicit_range_is_refused(monkeypatch, capsys, given, missing):
    for k, v in given.items():
        monkeypatch.setenv(k, v)
    with pytest.raises(SystemExit) as exc:
        cmd_recap._resolve_window()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert missing in err
    assert "--since" in err, "the error must name the flag that DOES take an open period"


def test_inverted_explicit_range_is_refused(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_FROM", "2026-10-20")
    monkeypatch.setenv("BEACON_TO", "2026-10-14")
    with pytest.raises(SystemExit) as exc:
        cmd_recap._resolve_window()
    assert exc.value.code == 1
    assert "is after" in capsys.readouterr().err


def test_default_period_is_applied_and_labelled_as_default(monkeypatch):
    lo, hi, label = cmd_recap._resolve_window()
    assert (lo, hi) == dw.parse_since(cmd_recap.DEFAULT_SINCE)
    assert "default" in label, \
        "an unstated period must say it was defaulted, not look like a choice"


def test_bad_period_refuses_instead_of_defaulting(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_SINCE", "lastweek")
    with pytest.raises(SystemExit) as exc:
        cmd_recap._resolve_window()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "unparseable period" in err
    assert "last-week" in err, "the error must list the accepted spellings"


@pytest.mark.parametrize("raw", ["-1", "-5"])
def test_negative_count_is_refused_not_read_as_all(monkeypatch, capsys, raw):
    monkeypatch.setenv("BEACON_EVIDENCE", raw)
    with pytest.raises(SystemExit) as exc:
        cmd_recap._int_env("BEACON_EVIDENCE", 5)
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "--evidence" in err and "0 or more" in err


def test_zero_count_still_means_no_cap(monkeypatch):
    monkeypatch.setenv("BEACON_EVIDENCE", "0")
    assert cmd_recap._int_env("BEACON_EVIDENCE", 5) == 0


def test_non_integer_count_is_refused(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_LIMIT", "abc")
    with pytest.raises(SystemExit):
        cmd_recap._int_env("BEACON_LIMIT", 0)
    assert "--limit" in capsys.readouterr().err


def test_targets_reports_the_window_the_project_and_the_movement(local, capsys, monkeypatch):
    out = _run(cmd_recap.cmd_recap_targets, capsys, monkeypatch, BEACON_SINCE="yesterday")
    assert out["window"]["from"] == out["window"]["to"]
    assert out["window"]["spec"] == "yesterday"
    assert out["project_id"] == "p-test"
    assert [t["target_id"] for t in out["targets"]] == ["ms-1"]


def test_targets_evidence_cap_does_not_lower_the_count(monkeypatch, capsys):
    project = {"project_id": "p", "name": "P", "milestones": [{
        "id": "ms-1", "title": "m", "status": "todo",
        "created_at": "2026-01-01T00:00:00Z",
        "entries": [{"id": f"e-{i}", "type": "commit", "description": f"c{i}",
                     "created_at": _YESTERDAY_FROM} for i in range(8)]}]}
    monkeypatch.setattr(cmd_recap, "_is_cloud_mode", lambda: False)
    monkeypatch.setattr(cmd_recap, "load_project", lambda: project)
    _stub_store(monkeypatch)
    out = _run(cmd_recap.cmd_recap_targets, capsys, monkeypatch,
               BEACON_SINCE="yesterday", BEACON_EVIDENCE="3")
    t = out["targets"][0]
    assert len(t["evidence"]) == 3
    assert t["evidence_count"] == 8


def test_named_project_in_local_mode_refuses_rather_than_reading_this_one(
        monkeypatch, capsys):
    monkeypatch.setattr(cmd_recap, "_is_cloud_mode", lambda: False)
    monkeypatch.setenv("BEACON_RECAP_PROJECT", "some-other-project")
    monkeypatch.setenv("BEACON_SINCE", "yesterday")
    with pytest.raises(SystemExit) as exc:
        cmd_recap.cmd_recap_targets()
    assert exc.value.code == 1
    assert "cloud mode" in capsys.readouterr().err


def test_projects_in_local_mode_says_it_saw_only_one(local, capsys, monkeypatch):
    out = _run(cmd_recap.cmd_recap_projects, capsys, monkeypatch, BEACON_SINCE="yesterday")
    assert out["source"] == "local"
    assert out["projects_scanned"] == 1, \
        "a one-project answer must not be rendered as a 12-project sweep"


def test_projects_prefers_the_server_sweep(monkeypatch, capsys):
    served = {"projects": [{"project_id": "p1", "name": "P1", "target_count": 1,
                            "evidence_count": 2, "last_evidence_at": "2026-10-14",
                            "targets": []}],
              "project_count": 1, "unavailable": [], "projects_scanned": 3,
              "source": "server"}

    class _C:
        def me_recap(self, **kw):
            return dict(served)

    monkeypatch.setattr(cmd_recap, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(cmd_recap, "_get_api_client", lambda: (_C(), {}))
    out = _run(cmd_recap.cmd_recap_projects, capsys, monkeypatch, BEACON_SINCE="yesterday")
    assert out["source"] == "server"
    assert "fallback_reason" not in out
    assert out["projects_scanned"] == 3


def test_projects_falls_back_and_carries_the_reason_it_observed(
        monkeypatch, capsys):
    class _C:
        def me_recap(self, **kw):
            raise RuntimeError("API error 404: Not Found")

    monkeypatch.setattr(cmd_recap, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(cmd_recap, "_get_api_client", lambda: (_C(), {}))
    monkeypatch.setattr(cmd_recap, "_scan_owned_projects",
                        lambda lo, hi: ([], 7, "cloud"))
    out = _run(cmd_recap.cmd_recap_projects, capsys, monkeypatch, BEACON_SINCE="yesterday")
    assert out["source"] == "cloud"
    assert "404" in out["fallback_reason"], \
        "the reason must be the one observed, not a guessed cause"
    assert out["projects_scanned"] == 7


def test_fallback_reason_does_not_leak_between_calls(monkeypatch, capsys):
    reasons = iter([RuntimeError("API error 404: Not Found"),
                    TimeoutError("read timed out")])

    class _C:
        def me_recap(self, **kw):
            raise next(reasons)

    monkeypatch.setattr(cmd_recap, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(cmd_recap, "_get_api_client", lambda: (_C(), {}))
    monkeypatch.setattr(cmd_recap, "_scan_owned_projects",
                        lambda lo, hi: ([], 1, "cloud"))

    first = _run(cmd_recap.cmd_recap_projects, capsys, monkeypatch, BEACON_SINCE="yesterday")
    second = _run(cmd_recap.cmd_recap_projects, capsys, monkeypatch, BEACON_SINCE="yesterday")
    assert "404" in first["fallback_reason"]
    assert "timed out" in second["fallback_reason"], (
        f"second call reported the first call's reason: "
        f"{second.get('fallback_reason')!r}")


def test_projects_limit_truncates_the_list_but_not_the_count(monkeypatch, capsys):
    def _rows(lo, hi):
        rows = []
        for i in range(4):
            rows.append({"project_id": f"p{i}", "name": f"P{i}", "result": {
                "moved": True, "target_count": 1, "evidence_count": 1,
                "last_evidence_at": f"{_YESTERDAY_FROM}T0{i}:00:00Z", "targets": [],
                "undated": {"count": 0, "by_kind": {}},
                "sources_unavailable": []}})
        return rows, 4, "cloud"

    monkeypatch.setattr(cmd_recap, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(cmd_recap, "_server_recap", lambda lo, hi: (None, "no endpoint"))
    monkeypatch.setattr(cmd_recap, "_scan_owned_projects", _rows)
    out = _run(cmd_recap.cmd_recap_projects, capsys, monkeypatch,
               BEACON_SINCE="yesterday", BEACON_LIMIT="2")
    assert len(out["projects"]) == 2
    assert out["project_count"] == 4, "a display cap must not lower the count"


def test_document_read_failure_is_not_reported_as_zero(monkeypatch):
    import store as _store

    monkeypatch.setattr(cmd_recap, "_is_cloud_mode", lambda: False)
    monkeypatch.setattr(cmd_recap, "load_project", lambda: _project())

    def _boom(*_a, **_k):
        raise RuntimeError("store down")

    monkeypatch.setattr(_store, "get_store", _boom)
    _pid, _name, _data, documents, _dec = cmd_recap._read_current_project()
    assert documents is None, \
        "a failed read must be None (not consulted), never [] (zero records)"

    class _Empty:
        def list_documents(self):
            return []

    monkeypatch.setattr(_store, "get_store", lambda *a, **k: _Empty())
    _pid, _name, _data, documents, _dec = cmd_recap._read_current_project()
    assert documents == [], "an empty-but-successful read is zero, not unknown"


def _shipping_only_project():
    return {
        "project_id": "p", "name": "P",
        "milestones": [{"id": "ms-1", "title": "m", "status": "todo",
                        "created_at": "2026-01-01T00:00:00Z", "entries": []}],
        "deployments": [{"id": "deploy-9", "description": "本番に出した",
                         "milestones": [],
                         "date": _YESTERDAY_FROM + "T12:00:00Z"}],
    }


def test_text_output_does_not_contradict_itself_on_a_shipping_only_day(
        monkeypatch, capsys):
    monkeypatch.setattr(cmd_recap, "_is_cloud_mode", lambda: False)
    monkeypatch.setattr(cmd_recap, "load_project", _shipping_only_project)
    _stub_store(monkeypatch)
    monkeypatch.setenv("BEACON_SINCE", "yesterday")
    cmd_recap.cmd_recap_targets()
    out = capsys.readouterr().out

    assert "進んだ対象はありません" not in out, \
        "a day that shipped must not be announced as nothing having progressed"
    assert "出荷の証跡" in out, "it must say what DID happen"
    assert "対象が特定できていない出荷" in out, \
        "the unattributed rows themselves must be listed"
    assert "deploy-9" in out


def test_text_output_still_says_nothing_when_nothing_happened(
        monkeypatch, capsys):
    monkeypatch.setattr(cmd_recap, "_is_cloud_mode", lambda: False)
    monkeypatch.setattr(cmd_recap, "load_project", _shipping_only_project)
    _stub_store(monkeypatch)
    monkeypatch.setenv("BEACON_FROM", "2020-01-01")
    monkeypatch.setenv("BEACON_TO", "2020-01-02")
    cmd_recap.cmd_recap_targets()
    out = capsys.readouterr().out
    assert "進んだ対象はありません" in out
    assert "出荷の証跡" not in out


def test_breadth_view_says_how_much_movement_names_no_target(
        monkeypatch, capsys):
    def _rows(lo, hi):
        import progress_window as pw
        res = pw.derive(_shipping_only_project(), from_date=lo, to_date=hi,
                        documents=[], decisions=[], evidence_limit=0)
        return [{"project_id": "p", "name": "P", "result": res}], 1, "cloud"

    monkeypatch.setattr(cmd_recap, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(cmd_recap, "_server_recap",
                        lambda lo, hi: (None, "no endpoint"))
    monkeypatch.setattr(cmd_recap, "_scan_owned_projects", _rows)
    monkeypatch.setenv("BEACON_SINCE", "yesterday")
    cmd_recap.cmd_recap_projects()
    out = capsys.readouterr().out
    assert "動いたプロジェクト 1 件" in out, \
        "a project that moved only by shipping must be listed"
    assert "対象未特定の出荷 1 件" in out
    assert "どの対象の記録か分からない出荷" in out


def test_text_output_states_what_could_not_be_judged(monkeypatch, capsys):
    project = {"project_id": "p", "name": "P", "milestones": [{
        "id": "ms-1", "title": "m", "status": "done", "created_at": "",
        "entries": [{"id": "e-1", "type": "commit", "description": "undated",
                     "created_at": ""}]}]}
    monkeypatch.setattr(cmd_recap, "_is_cloud_mode", lambda: False)
    monkeypatch.setattr(cmd_recap, "load_project", lambda: project)
    _stub_store(monkeypatch)
    monkeypatch.setenv("BEACON_SINCE", "yesterday")
    cmd_recap.cmd_recap_targets()
    out = capsys.readouterr().out
    assert "進んだ対象はありません" in out
    assert "判定できなかった" in out, \
        "a zero answer that hides an unjudgeable record is the bug this MS is about"
