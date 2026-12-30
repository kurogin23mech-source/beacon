from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import idempotency as idem

_ROOT = os.path.join(os.path.dirname(__file__), "..")


def test_the_formatter_carries_both_the_canonical_and_the_legacy_name():
    out = idem.disclose({"x": 1}, no_op=True, legacy="deduplicated")
    assert out["idempotent_no_op"] is True
    assert out["deduplicated"] is True, "従来名が落ちています (既存の読み手が壊れる)"
    assert out["x"] == 1, "元の payload を保たない"


def test_the_flag_is_always_present_not_only_when_true():
    out = idem.disclose({}, no_op=False, legacy="already_set")
    assert out["idempotent_no_op"] is False
    assert out["already_set"] is False
    assert "idempotent_no_op" in out and "already_set" in out


def test_an_unregistered_flag_name_is_refused():
    import pytest as _pytest
    with _pytest.raises(ValueError) as ei:
        idem.disclose({}, no_op=True, legacy="already_recorded")
    assert "未登録" in str(ei.value)
    assert "LEGACY_FLAGS" in str(ei.value), "どこに足せばよいかを言っていない"


def test_one_read_port_covers_every_name():
    assert idem.was_no_op({"idempotent_no_op": True})
    for legacy in idem.LEGACY_FLAGS:
        assert idem.was_no_op({legacy: True}), legacy
    assert not idem.was_no_op({"idempotent_no_op": False})
    assert not idem.was_no_op({}) and not idem.was_no_op(None)


def test_the_canonical_flag_wins_over_a_stale_legacy_value():
    assert not idem.was_no_op({"idempotent_no_op": False, "deduplicated": True})
    assert idem.was_no_op({"idempotent_no_op": True, "deduplicated": False})


def test_every_disclosure_site_goes_through_the_formatter():
    sites = {
        "server/firestore_client.py": "already_set",
        "server/app.py": "idempotent_replay",
        "server/routers_projects.py": "deduplicated",
    }
    for rel, legacy in sites.items():
        src = open(os.path.join(_ROOT, rel), encoding="utf-8").read()
        assert f'legacy="{legacy}"' in src, (
            f"{rel} が整形口を通っていません (従来名 {legacy} を直書きしたまま)")
        assert "_idem.disclose(" in src, rel + " で disclose を呼んでいません"


def test_no_site_writes_a_disclosure_flag_as_a_bare_dict_key():
    offenders = []
    for rel in ("server/firestore_client.py", "server/app.py",
                "server/routers_projects.py"):
        src = open(os.path.join(_ROOT, rel), encoding="utf-8").read()
        for legacy in idem.LEGACY_FLAGS:
            if re.search(rf'"{legacy}"\s*:', src):
                offenders.append(f"{rel}:{legacy}")
    assert not offenders, (
        "従来名を辞書キーに直書きしている箇所があります (整形口を通してください): "
        + repr(offenders))


def test_the_readers_use_the_shared_read_port():
    for rel in ("lib/cmd_decision.py", "lib/commands_shared.py"):
        src = open(os.path.join(_ROOT, rel), encoding="utf-8").read()
        assert "_idem.was_no_op(" in src, rel + " が共有の読み口を通っていません"
        assert 'result.get("deduplicated")' not in src, (
            rel + " が従来名を直接読んでいます (3 つ覚える状態に戻ります)")


def test_the_three_mechanisms_are_documented_in_one_place():
    doc = open(os.path.join(_ROOT, "lib", "idempotency.py"),
               encoding="utf-8").read()
    for name in idem.LEGACY_FLAGS:
        assert name in doc, name + " が表に無い"
    for key in ("event_id, stage", "client_event_id", "内容"):
        assert key in doc, "重複の鍵 " + key + " が書かれていない"
    assert len(idem.LEGACY_FLAGS) == 3, (
        "機構が増減しています。表とこの試験を同時に更新してください: "
        + repr(sorted(idem.LEGACY_FLAGS)))


def test_the_shared_module_is_imported_as_a_real_statement_everywhere():
    import ast
    for rel in ("server/routers_projects.py", "server/app.py",
                "server/firestore_client.py",
                "lib/cmd_decision.py", "lib/commands_shared.py"):
        tree = ast.parse(open(os.path.join(_ROOT, rel), encoding="utf-8").read())
        real = any(isinstance(n, ast.Import)
                   and any(a.name == "idempotency" for a in n.names)
                   for n in tree.body)
        assert real, (
            f"{rel} の idempotency の import がトップレベルの文になっていません "
            f"(docstring の中に書かれている可能性があります — 実行時に NameError)")
