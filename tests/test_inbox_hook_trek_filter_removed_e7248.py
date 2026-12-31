import importlib.util
import io
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(ROOT, "bin", "beacon-bus-inbox-hook.py")
sys.path.insert(0, os.path.join(ROOT, "lib"))


@pytest.fixture(scope="module")
def hook_module():
    spec = importlib.util.spec_from_file_location("bus_inbox_hook_e7248", HOOK)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["bus_inbox_hook_e7248"] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("name", [
    "_is_trek_scheduler_event",
    "_lookup_trek_status",
    "_filter_archived_trek_events",
    "_format_trek_retired_block",
    "_TREK_SCHEDULER_CHANNELS",
    "TREK_RETIRED_CHANNELS",
])
def test_removed_symbols_are_really_gone(hook_module, name):
    assert not hasattr(hook_module, name), (
        f"{name} がフックに戻っています。産出者 (trek scheduler) は e-7070 で撤去済み "
        f"なのでこの判定は相手が居ません。退役 channel の集合の正本は "
        f"lib/bus_delivery.RETIRED_PROVENANCE_CHANNELS です"
    )


def test_decision_layer_downgrades_a_retired_channel_with_a_reason_tag():
    import bus_delivery

    ev = {
        "channel": "trek-trigger",
        "payload": {"trek_id": "tk-1"},
        "delivery": "auto-execute",
        "envelope": {"tier": "T2", "scope": "trek:tk-1", "signature": "x"},
    }
    delivery, downgraded_from, reason = bus_delivery.classify_auto_execute(
        ev, allowlist=frozenset({"trek-trigger"}))
    assert delivery == "propose-to-ai", delivery
    assert downgraded_from == "auto-execute", downgraded_from
    assert reason == "retired-provenance-channel", reason


def test_hook_surfaces_the_retired_channel_advice_end_to_end(
        hook_module, tmp_path, monkeypatch, capsys):
    import json as _json

    root = tmp_path / "proj-retired"
    (root / ".beacon").mkdir(parents=True, exist_ok=True)
    (root / ".beacon" / "project.json").write_text(
        _json.dumps({"bus_auto_execute_channels": ["trek-trigger"]}))
    (root / ".beacon" / "session.json").write_text(
        _json.dumps({"session_id": "sess-X"}))
    (root / ".beacon" / "cloud.json").write_text(
        _json.dumps({"api_url": "https://api.test", "project_id": "proj-1"}))

    ev = {
        "event_id": "ev-retired-1",
        "channel": "trek-trigger",
        "sender_session_id": "sv-other",
        "created_at": "2026-11-10T00:00:00Z",
        "payload": {"trek_id": "tk-1"},
        "delivery": "auto-execute",
    }

    monkeypatch.setattr(hook_module, "_load_id_token", lambda: "fake-token")
    monkeypatch.setattr(hook_module, "_list_unread", lambda *a, **kw: [ev])
    monkeypatch.setattr(hook_module, "_ack_cursor", lambda *a, **kw: None)
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(_json.dumps({"cwd": str(root), "session_id": "sess-X",
                                 "hook_event_name": "UserPromptSubmit"})))
    hook_module.main()
    out = capsys.readouterr().out

    assert "ev-retired-1" in out, (
        "退役 channel の event が出力から消えています。扱いは「落とす」ではなく "
        "「開示する」(e-7079)"
    )
    assert "downgraded from" in out, (
        "降格の印が出ていません (フック側の `if downgraded_from:` の配線)"
    )

    import bus_delivery as _bd

    retired_text = _bd.downgrade_advice(_bd.DOWNGRADE_RETIRED_CHANNEL, "trek-trigger")
    generic_text = _bd.downgrade_advice("", "trek-trigger")
    if generic_text != retired_text:
        assert generic_text not in out, (
            "退役した channel に、許可リスト漏れの既定文が出ています = 理由タグが "
            "落ちて案内が退行しています"
        )

    sentinel = "SENTINEL-ADVICE-e7396 (試験中だけ差し替えた値)"
    monkeypatch.setattr(_bd, "downgrade_advice", lambda *a, **kw: sentinel)
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(_json.dumps({"cwd": str(root), "session_id": "sess-X",
                                 "hook_event_name": "UserPromptSubmit"})))
    hook_module.main()
    out_sentinel = capsys.readouterr().out
    assert sentinel in out_sentinel, (
        "共有層 (lib/bus_delivery.downgrade_advice) を差し替えても、フックの出力が "
        "追随しません = フックが独自の文面を持っています (委譲が切れている)。"
        "今日の文面と一致するかでは、凍結した瞬間を検知できません"
    )


def test_hook_still_parses():
    import ast
    with open(HOOK, encoding="utf-8") as f:
        ast.parse(f.read())

def test_the_per_event_loop_has_no_direct_network_call():
    import ast

    with open(HOOK, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    main_fn = next(n for n in ast.walk(tree)
                   if isinstance(n, ast.FunctionDef) and n.name == "main")
    loops = [n for n in ast.walk(main_fn)
             if isinstance(n, ast.For) and "unread" in ast.unparse(n.iter)]
    assert loops, (
        "main に `for ... in unread:` のループが見つかりません。"
        "この検査はそのループを対象にしているので、形が変わったら検査も見直してください"
    )
    io_names = ("_api_get", "urlopen", "urlretrieve", "Request")
    offenders = []
    for loop in loops:
        for call in (n for n in ast.walk(loop) if isinstance(n, ast.Call)):
            name = ast.unparse(call.func)
            if any(tok in name for tok in io_names):
                offenders.append(name)
    assert not offenders, (
        f"event ごとのループの中で直接ネットワークを叩いています: {offenders}。"
        f"撤去した archived-trek フィルタの実害はこの形 (event 1 件ごとの往復) でした"
    )
