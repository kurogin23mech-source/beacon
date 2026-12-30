import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))

import claims


def test_new_trek_claim_is_refused():
    with pytest.raises(ValueError) as ei:
        claims.build_claim_payload(
            claim_kind="request", from_session_id="sv-1",
            target_kind="trek", target_id="tk-abc123",
        )
    msg = str(ei.value)
    assert "trek" not in msg.split("got")[0], msg


def test_write_vocabulary_excludes_trek():
    assert "trek" not in claims.valid_target_kinds()


def test_read_vocabulary_still_recognises_trek():
    assert "trek" in claims.readable_target_kinds()


def test_read_set_is_exactly_write_set_plus_trek():
    assert claims.readable_target_kinds() - claims.valid_target_kinds() == frozenset({"trek"})


def test_pre_ms185_trek_claim_still_parses():
    event = {
        "channel": claims.CLAIM_CHANNEL,
        "payload": {
            "kind": claims.PAYLOAD_KIND_CLAIM,
            "claim_kind": "claim",
            "claim_id": "cl-1750000000-abc",
            "target": {"kind": "trek", "id": "tk-abc123"},
            "from_session_id": "sv-old",
        },
    }
    parsed = claims.parse_claim_event(event)
    assert parsed is not None, "pre-ms-185 の trek claim が読めなくなっている"
    assert parsed["target"]["kind"] == "trek"


def test_help_surfaces_list_exactly_the_write_vocabulary():
    expected = set(claims.valid_target_kinds())
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for rel, needle, after in (
        ("README.md", "beacon claim request", None),
        ("bin/beacon", "target kind:", "beacon claim view"),
        ("lib/commands.py", "Announce intent to take a target", None),
    ):
        path = os.path.join(root, rel)
        found = None
        armed = after is None
        with open(path, encoding="utf-8") as f:
            for line in f:
                if not armed:
                    armed = after in line
                    continue
                if needle not in line:
                    continue
                kinds = set(re.findall(
                    r"\b(" + "|".join(re.escape(k) for k in claims.readable_target_kinds())
                    + r")\b(?!-\d)", line))
                if kinds:
                    found = kinds
                    break
        assert found is not None, f"{rel}: 案内の行 ({needle!r}) が見つからない"
        assert found == expected, (
            f"{rel} の案内が {sorted(found)} を挙げていますが、作成できる種別は "
            f"{sorted(expected)} です"
        )


def test_cmd_claim_error_text_matches_the_write_vocabulary(monkeypatch, capsys):
    import sys as _sys
    _sys.path.insert(0, os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
    import cmd_claim

    monkeypatch.delenv("BEACON_CLAIM_TARGET_KIND", raising=False)
    monkeypatch.delenv("BEACON_CLAIM_TARGET_ID", raising=False)
    with pytest.raises(SystemExit):
        cmd_claim._claim_parse_target_env()
    err = capsys.readouterr().err
    listed = set(re.findall(
        r"\b(" + "|".join(re.escape(k) for k in claims.readable_target_kinds())
        + r")\b", err))
    assert listed == set(claims.valid_target_kinds()), (
        f"エラー文が {sorted(listed)} を挙げていますが、作成できる種別は "
        f"{sorted(claims.valid_target_kinds())} です。出力: {err!r}"
    )
