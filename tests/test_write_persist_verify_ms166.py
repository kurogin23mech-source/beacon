from __future__ import annotations

import os
import sys

import pytest

_LIB = os.path.join(os.path.dirname(__file__), "..", "lib")
sys.path.insert(0, _LIB)

import commands_shared as cs


def _ms_present(ms_id):
    return lambda d: any(m.get("id") == ms_id for m in d.get("milestones", []))


def test_readback_missing_is_detected_not_silent(monkeypatch):
    monkeypatch.setattr(cs, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(cs, "load_project", lambda: {"milestones": []})
    with pytest.raises(SystemExit) as ei:
        cs.verify_cloud_write_persisted(_ms_present("ms-167"), what="milestone ms-167")
    assert ei.value.code == 1


def test_readback_present_passes(monkeypatch):
    monkeypatch.setattr(cs, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(cs, "load_project",
                        lambda: {"milestones": [{"id": "ms-167"}]})
    cs.verify_cloud_write_persisted(_ms_present("ms-167"), what="milestone ms-167")


def test_local_mode_is_noop_no_readback(monkeypatch):
    monkeypatch.setattr(cs, "_is_cloud_mode", lambda: False)
    read_calls = []
    monkeypatch.setattr(cs, "load_project",
                        lambda: read_calls.append(1) or {"milestones": []})

    def _predicate_that_would_fail(_d):
        raise AssertionError("predicate must not be evaluated in local mode")

    cs.verify_cloud_write_persisted(_predicate_that_would_fail, what="x")
    assert read_calls == []


def test_unverifiable_readback_is_not_silent_success(monkeypatch):
    monkeypatch.setattr(cs, "_is_cloud_mode", lambda: True)

    def _boom():
        raise ConnectionError("offline")

    monkeypatch.setattr(cs, "load_project", _boom)
    with pytest.raises(SystemExit) as ei:
        cs.verify_cloud_write_persisted(lambda _d: True, what="milestone ms-167")
    assert ei.value.code == 1


def test_custom_reader_present_passes(monkeypatch):
    monkeypatch.setattr(cs, "_is_cloud_mode", lambda: True)
    docs = [{"doc_id": "d1"}, {"doc_id": "d2"}]
    cs.verify_cloud_write_persisted(
        lambda ds: any(d.get("doc_id") == "d2" for d in ds),
        what="document d2", reader=lambda: docs)


def test_custom_reader_missing_is_detected(monkeypatch):
    monkeypatch.setattr(cs, "_is_cloud_mode", lambda: True)
    with pytest.raises(SystemExit) as ei:
        cs.verify_cloud_write_persisted(
            lambda ds: any(d.get("doc_id") == "d9" for d in ds),
            what="document d9", reader=lambda: [{"doc_id": "d1"}])
    assert ei.value.code == 1


def test_systemexit_from_readback_propagates(monkeypatch):
    monkeypatch.setattr(cs, "_is_cloud_mode", lambda: True)

    def _exit():
        raise SystemExit(3)

    monkeypatch.setattr(cs, "load_project", _exit)
    with pytest.raises(SystemExit) as ei:
        cs.verify_cloud_write_persisted(lambda _d: True, what="x")
    assert ei.value.code == 3
