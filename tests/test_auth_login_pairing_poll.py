from __future__ import annotations

import io
import json
import pathlib
import sys
import types
import urllib.error
import urllib.request

import pytest

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "lib"))

import auth


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def _drive(monkeypatch, tmp_path, poll_script):
    polls = {"n": 0}
    creds = tmp_path / "credentials.json"

    def fake_urlopen(req, timeout=None, context=None):
        url = req if isinstance(req, str) else req.full_url
        if "cli-start" in url:
            return _Resp(json.dumps(
                {"code": "TESTCODE", "url": "https://example.invalid/x"}).encode())
        if "cli-poll" in url:
            i = polls["n"]
            polls["n"] += 1
            kind = poll_script[i] if i < len(poll_script) else poll_script[-1]
            if kind in ("404", "409", "410"):
                raise urllib.error.HTTPError(url, int(kind), "err", {}, None)
            if kind == "pending":
                return _Resp(json.dumps({"status": "pending"}).encode())
            return _Resp(json.dumps({
                "status": "approved", "email": "x@example.com",
                "id_token": "bcli.fake", "token_expiry": 9999999999}).encode())
        raise AssertionError(f"unexpected url: {url}")

    clock = {"t": 1000.0}
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(auth, "time", types.SimpleNamespace(
        time=lambda: clock["t"],
        sleep=lambda s: clock.__setitem__("t", clock["t"] + 40.0)))
    monkeypatch.setattr(auth, "_credentials_path", lambda: creds)
    monkeypatch.setattr(auth, "webbrowser",
                        types.SimpleNamespace(open=lambda _u: None))
    monkeypatch.setattr(auth, "_get_api_url", lambda: "https://example.invalid")

    buf = io.StringIO()
    monkeypatch.setattr(sys, "stdout", buf)
    outcome = "returned"
    try:
        auth.login_web()
    except SystemExit as exc:
        outcome = f"exit {exc.code}"
    monkeypatch.undo()
    return outcome, buf.getvalue(), polls["n"], creds.exists()


def test_a_404_does_not_end_the_login(monkeypatch, tmp_path):
    outcome, out, polls, creds = _drive(
        monkeypatch, tmp_path, ["404", "404", "pending", "404", "approved"])
    assert outcome == "returned", f"404 で終了した: {outcome}\n{out}"
    assert polls >= 5, f"問い合わせを続けていない (polls={polls})"
    assert creds, "承認に到達したのに資格情報が書かれていない"
    assert "Invalid code" not in out
    assert "approved!" in out and "Logged in as" in out


def test_a_code_no_instance_ever_knew_fails_with_the_reason(monkeypatch, tmp_path):
    outcome, out, _polls, creds = _drive(monkeypatch, tmp_path, ["404"])
    assert outcome == "exit 1", outcome
    assert "never recognised it" in out, out
    assert not creds


def test_waiting_for_a_human_is_reported_as_a_timeout(monkeypatch, tmp_path):
    outcome, out, _polls, creds = _drive(monkeypatch, tmp_path, ["pending"])
    assert outcome == "exit 1", outcome
    assert "Timeout" in out, out
    assert "never recognised" not in out
    assert not creds


def test_a_genuinely_expired_code_still_stops_at_once(monkeypatch, tmp_path):
    outcome, out, polls, creds = _drive(monkeypatch, tmp_path, ["410"])
    assert outcome == "exit 1", outcome
    assert "Code expired" in out, out
    assert polls == 1, f"期限切れで待ち続けている (polls={polls})"
    assert not creds


@pytest.mark.parametrize("script,want_contains", [
    (["approved"], "approved!"),
    (["pending", "approved"], "approved!"),
])
def test_the_happy_paths_are_unchanged(monkeypatch, tmp_path, script, want_contains):
    outcome, out, _polls, creds = _drive(monkeypatch, tmp_path, script)
    assert outcome == "returned", f"{outcome}\n{out}"
    assert want_contains in out
    assert creds


def test_an_already_used_code_stops_at_once_and_says_why(monkeypatch, tmp_path):
    outcome, out, polls, creds = _drive(monkeypatch, tmp_path, ["409"])
    assert outcome == "exit 1", outcome
    assert "already used" in out and "beacon auth login" in out, out
    assert "Timeout" not in out
    assert polls == 1, f"受け取り済みで待ち続けている (polls={polls})"
    assert not creds
