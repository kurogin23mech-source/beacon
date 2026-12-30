import sys

import pytest

import commands_shared


class _Boom(Exception):
    pass


def _stub_discovery(monkeypatch, raiser):
    import importlib
    for var in ("BEACON_BUS_NO_LIVE_CHECK", "BEACON_BUS_NO_AUTO_SWAP",
                "BEACON_BUS_REFUSE_STALE", "BEACON_DISCOVERY_SOURCE"):
        monkeypatch.delenv(var, raising=False)
    helpers = importlib.import_module("beacon_cli.skills_helpers.dm_discover")
    monkeypatch.setattr(helpers, "discover_and_aggregate", raiser)
    assert importlib.import_module(
        "beacon_cli.skills_helpers.dm_discover").discover_and_aggregate is raiser


def test_sys_exit_from_discovery_is_absorbed(monkeypatch):
    def _exits(**_kw):
        print("Not logged in. Run: beacon auth login", file=sys.stderr)
        sys.exit(1)

    _stub_discovery(monkeypatch, _exits)
    monkeypatch.setattr(commands_shared,
                        "_resolve_recipient_email_via_self_sessions",
                        lambda sid: "")
    notices = []
    out = commands_shared._resolve_recipient_live(
        "sv-bob", "dm", advise=lambda m, **k: notices.append(m))

    assert out == ("sv-bob", None, ""), (
        f"迂回して宛先をそのまま返すはずが {out!r} を返した")
    assert notices, "生存確認を省いたことが利用者に伝わっていない (黙って挙動が変わる)"
    assert "生存確認を省きました" in notices[0], notices


def test_ordinary_exception_from_discovery_stays_silent(monkeypatch):
    def _raises(**_kw):
        raise _Boom("network down")

    _stub_discovery(monkeypatch, _raises)
    monkeypatch.setattr(commands_shared,
                        "_resolve_recipient_email_via_self_sessions",
                        lambda sid: "")
    notices = []
    out = commands_shared._resolve_recipient_live(
        "sv-bob", "dm", advise=lambda m, **k: notices.append(m))
    assert out == ("sv-bob", None, "")
    assert notices == [], f"普通の例外で騒いでいる: {notices}"


def test_keyboard_interrupt_is_not_swallowed(monkeypatch):
    def _interrupt(**_kw):
        raise KeyboardInterrupt

    _stub_discovery(monkeypatch, _interrupt)
    with pytest.raises(KeyboardInterrupt):
        commands_shared._resolve_recipient_live(
            "sv-bob", "dm", advise=lambda m, **k: None)


def test_absorbed_bypass_leaves_both_streams_clean(monkeypatch, capsys):
    def _exits(**_kw):
        print("Not logged in. Run: beacon auth login")
        sys.exit(1)

    _stub_discovery(monkeypatch, _exits)
    monkeypatch.setattr(commands_shared,
                        "_resolve_recipient_email_via_self_sessions",
                        lambda sid: "")
    notices = []
    out = commands_shared._resolve_recipient_live(
        "sv-bob", "dm", advise=lambda m, **k: notices.append(m))

    assert out == ("sv-bob", None, "")
    cap = capsys.readouterr()
    assert cap.out == "", f"stdout を汚している: {cap.out!r}"
    assert cap.err == "", f"stderr を汚している: {cap.err!r}"
    assert notices, "理由がどこにも届いていない (黙って迂回している)"
    assert "Not logged in" in notices[0], (
        f"飲み込んだ診断が注記に載っていない: {notices[0]!r}")
