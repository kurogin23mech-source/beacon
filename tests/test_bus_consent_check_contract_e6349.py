from __future__ import annotations

import io
import json
import os
import sys
from contextlib import redirect_stdout
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

import cmd_bus
import dm_consent

PROMISED_JSON_FIELDS = {
    "recipient_confirmation_required",
    "reason",
    "explanation",
}
CAVEAT_JSON_FIELDS = {
    "identity_uncertain",
    "channel_recognized",
    "carve_outs_not_checked",
    "caveats",
}


def _run(monkeypatch, *, sender="me@example.com", recipient="you@example.com",
         env=None):
    monkeypatch.setattr(cmd_bus, "_resolve_creator_identity",
                        lambda: ("uid", sender, "sid"), raising=False)
    monkeypatch.setattr(cmd_bus, "_resolve_recipient_live",
                        lambda r, c, advise=None: (r, None, recipient),
                        raising=False)
    for k in ("BEACON_BUS_RECIPIENT", "BEACON_BUS_CHANNEL",
              "BEACON_BUS_IN_REPLY_TO", "BEACON_JSON"):
        monkeypatch.delenv(k, raising=False)
    for k, v in (env or {}).items():
        monkeypatch.setenv(k, v)
    buf = io.StringIO()
    code = 0
    try:
        with redirect_stdout(buf):
            cmd_bus.cmd_bus_consent_check()
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 1
    return code, buf.getvalue()


def _json_run(monkeypatch, **kw):
    env = dict(kw.pop("env", {}))
    env.setdefault("BEACON_BUS_RECIPIENT", "sv-target")
    env["BEACON_JSON"] = "1"
    code, out = _run(monkeypatch, env=env, **kw)
    assert code == 0, out
    return json.loads(out.strip().splitlines()[-1])


def test_json_carries_every_field_the_skill_promises(monkeypatch):
    got = _json_run(monkeypatch)
    missing = PROMISED_JSON_FIELDS - set(got)
    assert not missing, f"手順書が説明している field が出力に無い: {sorted(missing)}"


def test_json_carries_the_caveats_too(monkeypatch):
    got = _json_run(monkeypatch)
    missing = CAVEAT_JSON_FIELDS - set(got)
    assert not missing, f"但し書き系 field が JSON から落ちている: {sorted(missing)}"


def test_cross_user_new_send_requires_confirmation(monkeypatch):
    got = _json_run(monkeypatch)
    assert got["recipient_confirmation_required"] is True
    assert got["reason"] == dm_consent.CONSENT_REQUIRED_CROSS_USER
    assert got["explanation"]


def test_same_user_does_not(monkeypatch):
    got = _json_run(monkeypatch, sender="me@example.com", recipient="me@example.com")
    assert got["recipient_confirmation_required"] is False
    assert got["reason"] == dm_consent.CONSENT_SKIP_SAME_USER


def test_reply_lane_does_not(monkeypatch):
    got = _json_run(monkeypatch, env={"BEACON_BUS_IN_REPLY_TO": "evt-1"})
    assert got["recipient_confirmation_required"] is False
    assert got["reason"] == dm_consent.CONSENT_SKIP_REPLY
    assert got["is_reply"] is True


def test_unresolved_identity_is_flagged_in_json(monkeypatch):
    got = _json_run(monkeypatch, recipient="")
    assert got["identity_uncertain"] is True
    assert got["caveats"], "但し書きが空"
    assert any("身元" in c for c in got["caveats"])


def test_a_misspelled_channel_is_flagged_instead_of_silently_answering(monkeypatch):
    got = _json_run(monkeypatch, env={"BEACON_BUS_CHANNEL": "DM"})
    assert got["recipient_confirmation_required"] is False
    assert got["channel_recognized"] is False
    assert any("見覚え" in c for c in got["caveats"])


@pytest.mark.parametrize("channel", ["dm", "operation-trigger"])
def test_known_channels_are_not_flagged(monkeypatch, channel):
    got = _json_run(monkeypatch, env={"BEACON_BUS_CHANNEL": channel})
    assert got["channel_recognized"] is True
    assert not any("見覚え" in c for c in got["caveats"])


@pytest.mark.parametrize("channel", ["trek-trigger", "trek-anything"])
def test_trek_named_channels_are_now_flagged_as_unknown(monkeypatch, channel):
    got = _json_run(monkeypatch, env={"BEACON_BUS_CHANNEL": channel})
    assert got["channel_recognized"] is False
    assert any("見覚え" in c for c in got["caveats"])


def test_unchecked_carve_outs_are_disclosed(monkeypatch):
    got = _json_run(monkeypatch)
    assert set(got["carve_outs_not_checked"]) == {"operation_envelope"}


def test_missing_recipient_is_a_usage_error(monkeypatch):
    code, _ = _run(monkeypatch, env={"BEACON_JSON": "1"})
    assert code == 1


def test_the_answer_never_rides_on_the_exit_code(monkeypatch):
    env = {"BEACON_BUS_RECIPIENT": "sv-target", "BEACON_JSON": "1"}
    code, out = _run(monkeypatch, env=env)
    assert code == 0
    assert json.loads(out.strip().splitlines()[-1])["recipient_confirmation_required"] is True


def test_human_readable_mode_shows_the_same_caveats(monkeypatch):
    code, out = _run(monkeypatch, recipient="",
                     env={"BEACON_BUS_RECIPIENT": "sv-target",
                          "BEACON_BUS_CHANNEL": "DM"})
    assert code == 0
    assert "身元" in out
    assert "見覚え" in out
