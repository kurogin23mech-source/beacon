from __future__ import annotations

import ast
import glob
import importlib.util
import os
import textwrap

import capability_ledger as cl

import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
import decision_event as de

_REPO = os.path.join(os.path.dirname(__file__), "..")
_LIB_DIR = os.path.join(_REPO, "lib")
_SERVER_DIR = os.path.join(_REPO, "server")
_CHK_PATH = os.path.join(_REPO, "scripts", "check-capability-scope.py")
_spec = importlib.util.spec_from_file_location("check_capability_scope", _CHK_PATH)
chk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(chk)


def _all_defined_functions_broad() -> set:
    names: set = set()
    for pat in ("lib/*.py", "server/*.py"):
        for path in glob.glob(os.path.join(_REPO, pat)):
            try:
                tree = ast.parse(open(path, encoding="utf-8").read())
            except (OSError, SyntaxError):
                continue
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    names.add(node.name)
    return names


def test_decision_capture_producers_resolve_to_real_functions():
    defined = _all_defined_functions_broad()
    declared = set()
    for producers in cl.DECISION_CAPTURE_PRODUCERS.values():
        declared |= set(producers)
    missing = sorted(p for p in declared if p not in defined)
    assert not missing, (
        "DECISION_CAPTURE_PRODUCERS names a function that does not exist "
        f"(rename → registry rot): {missing}")


def test_decision_capture_covers_known_kinds():
    covered = set(cl.DECISION_CAPTURE_PRODUCERS) | set(cl.DECISION_CAPTURE_BOUNDARY)
    uncovered = sorted(k for k in de.KNOWN_DECISION_KINDS if k not in covered)
    assert not uncovered, (
        "KNOWN_DECISION_KIND(s) with neither a wired producer nor a boundary declaration "
        f"(wire a producer in DECISION_CAPTURE_PRODUCERS, or declare seam-less in "
        f"DECISION_CAPTURE_BOUNDARY): {uncovered}")


def test_decision_capture_no_orphan_producers():
    allowed = set(de.KNOWN_DECISION_KINDS) | set(cl.DECISION_CAPTURE_DERIVED_KINDS)
    orphans = sorted(k for k in cl.DECISION_CAPTURE_PRODUCERS if k not in allowed)
    assert not orphans, (
        "DECISION_CAPTURE_PRODUCERS key that is neither a KNOWN_DECISION_KIND nor a declared "
        f"derived kind (a vocabulary kind was removed/renamed — drop or reclassify the row): "
        f"{orphans}")


def test_decision_capture_derived_kinds_are_outside_vocabulary():
    leaked = sorted(k for k in cl.DECISION_CAPTURE_DERIVED_KINDS
                    if k in de.KNOWN_DECISION_KINDS)
    assert not leaked, (
        "DECISION_CAPTURE_DERIVED_KINDS lists a kind now IN KNOWN_DECISION_KINDS "
        f"(it is no longer a derived exception — drop the row): {leaked}")


def test_decision_capture_producers_and_boundary_disjoint():
    both = sorted(set(cl.DECISION_CAPTURE_PRODUCERS) & set(cl.DECISION_CAPTURE_BOUNDARY))
    assert not both, f"kind declared BOTH produced and seam-less: {both}"


def test_decision_capture_clean_on_real_code():
    assert chk.find_decision_capture_gaps() == []
    result = chk.run()
    assert result["new_decision_capture"] == []
    assert result["pending_decision_capture"] == []


def test_decision_capture_detects_unwired_kind_synthetically(monkeypatch):
    monkeypatch.setattr(cl, "DECISION_CAPTURE_PRODUCERS",
                        {**cl.DECISION_CAPTURE_PRODUCERS,
                         "phantom-seam": frozenset({"produce_phantom_decision_nonexistent"})})
    gaps = chk.find_decision_capture_gaps()
    assert [g["kind"] for g in gaps] == ["phantom-seam"]
    assert gaps[0]["status"] == "new_violation"
    assert chk.run()["ok"] is False


def test_fresh_decision_capture_gap_is_new_not_pending(monkeypatch):
    monkeypatch.setattr(cl, "KNOWN_DECISION_CAPTURE_GAP", frozenset())
    monkeypatch.setattr(cl, "DECISION_CAPTURE_PRODUCERS",
                        {**cl.DECISION_CAPTURE_PRODUCERS,
                         "unlisted-seam": frozenset({"produce_unlisted_nonexistent"})})
    gaps = {g["kind"]: g["status"] for g in chk.find_decision_capture_gaps()}
    assert gaps.get("unlisted-seam") == "new_violation"


def test_allowlisted_gap_is_pending_not_failing(monkeypatch):
    monkeypatch.setattr(cl, "DECISION_CAPTURE_PRODUCERS",
                        {**cl.DECISION_CAPTURE_PRODUCERS,
                         "temp-seam": frozenset({"produce_temp_nonexistent"})})
    monkeypatch.setattr(cl, "KNOWN_DECISION_CAPTURE_GAP", frozenset({"temp-seam"}))
    gaps = {g["kind"]: g["status"] for g in chk.find_decision_capture_gaps()}
    assert gaps.get("temp-seam") == "pending_debt"
    result = chk.run()
    assert any(g["kind"] == "temp-seam" for g in result["pending_decision_capture"])
    assert all(g["kind"] != "temp-seam" for g in result["new_decision_capture"])


def test_no_stale_decision_capture_gap():
    real_gap_kinds = {g["kind"] for g in chk.find_decision_capture_gaps()}
    stale = sorted(k for k in cl.KNOWN_DECISION_CAPTURE_GAP if k not in real_gap_kinds)
    assert not stale, (
        "KNOWN_DECISION_CAPTURE_GAP lists a kind that is no longer an unwired gap "
        f"(producer got wired — drop the row): {stale}")


_PAYLOAD_REQUIRED_KEYS = frozenset({"kind", "decision"})
_PAYLOAD_MARKER_KEYS = frozenset({"rationale", "decided_by", "related"})
_KIND_KWARG_CALLEES = frozenset({"build_decision_event"})

_RUNTIME_NAMED_KIND_SITES = {
    "cmd_decision.py": "BEACON_DECISION_KIND が任意の文字列を kind にする汎用の記録口",
    "decision_event.py": "halt / resume は resumed フラグで kind を切り替える + builder 内部",
    "routers_projects.py": "HTTP の body が運ぶ kind をそのまま通す汎用 route",
    "root_target.py": "arm マッピングの kind (判断記録ではない) が添字で決まる",
}


def _module_level_str_const(path: str, name: str):
    try:
        tree = ast.parse(open(path, encoding="utf-8").read())
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for t in node.targets:
            if (isinstance(t, ast.Name) and t.id == name
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)):
                return node.value.value
    return None


def _resolve_kind_value(value: ast.AST, path: str):
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return value.value, "literal"
    if isinstance(value, ast.Name):
        got = _module_level_str_const(path, value.id)
        return (got, "const " + value.id) if got else (None, "name " + value.id)
    if isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name):
        for root in (_LIB_DIR, _SERVER_DIR, os.path.dirname(path)):
            candidate = os.path.join(root, value.value.id + ".py")
            if os.path.exists(candidate):
                got = _module_level_str_const(candidate, value.attr)
                if got:
                    return got, "const " + value.value.id + "." + value.attr
        return None, "attribute " + value.value.id + "." + value.attr
    return None, type(value).__name__.lower()


def _literal_keys(d: ast.Dict) -> set:
    return {k.value for k in d.keys
            if isinstance(k, ast.Constant) and isinstance(k.value, str)}


def _is_decision_payload(d: ast.Dict) -> bool:
    keys = _literal_keys(d)
    return bool(_PAYLOAD_REQUIRED_KEYS <= keys and (_PAYLOAD_MARKER_KEYS & keys))


def kind_sites_in(path: str):
    try:
        tree = ast.parse(open(path, encoding="utf-8").read())
    except (OSError, SyntaxError):
        return {}, []
    resolved: dict = {}
    unresolved: list = []
    base = os.path.basename(path)
    for d in [n for n in ast.walk(tree) if isinstance(n, ast.Dict)]:
        if not _is_decision_payload(d):
            continue
        for k, v in zip(d.keys, d.values):
            if not (isinstance(k, ast.Constant) and k.value == "kind"):
                continue
            kind, how = _resolve_kind_value(v, path)
            if kind:
                resolved.setdefault(kind, set()).add(
                    base + ":" + str(d.lineno) + " (" + how + ")")
            else:
                unresolved.append((base, d.lineno, how))
    for call in [n for n in ast.walk(tree) if isinstance(n, ast.Call)]:
        f = call.func
        callee = f.id if isinstance(f, ast.Name) else getattr(f, "attr", "")
        if callee not in _KIND_KWARG_CALLEES:
            continue
        for kw in call.keywords:
            if kw.arg != "kind":
                continue
            kind, how = _resolve_kind_value(kw.value, path)
            if kind:
                resolved.setdefault(kind, set()).add(
                    base + ":" + str(call.lineno) + " (kwarg " + how + ")")
            else:
                unresolved.append((base, call.lineno, "kwarg " + how))
    return resolved, unresolved


def _declared_kinds() -> set:
    return (set(de.KNOWN_DECISION_KINDS)
            | set(cl.DECISION_CAPTURE_PRODUCERS)
            | set(cl.DECISION_CAPTURE_BOUNDARY)
            | set(cl.DECISION_CAPTURE_DERIVED_KINDS)
            | set(cl.DECISION_CAPTURE_ADHOC_KINDS))


def _scan_all():
    resolved: dict = {}
    unresolved: list = []
    for root in (_LIB_DIR, _SERVER_DIR):
        for name in sorted(os.listdir(root)):
            if not name.endswith(".py"):
                continue
            r, u = kind_sites_in(os.path.join(root, name))
            for k, sites in r.items():
                resolved.setdefault(k, set()).update(sites)
            unresolved += u
    return resolved, unresolved


def kinds_written_in_code() -> dict:
    return _scan_all()[0]


def test_every_kind_written_in_code_is_declared_in_the_ledger():
    declared = _declared_kinds()
    written = kinds_written_in_code()
    undeclared = {k: sorted(v) for k, v in written.items() if k not in declared}
    assert not undeclared, (
        "判断記録を書いているのに語彙にも台帳にも載っていない kind があります "
        "(ms-166 e-6756 — 被覆検査が素通りし、配線が外れても気づけない): "
        + repr(undeclared) + "。"
        "専用 seam があるなら KNOWN_DECISION_KINDS に文書化して "
        "DECISION_CAPTURE_PRODUCERS に producer を足す。seam に届かない会話判断なら "
        "DECISION_CAPTURE_BOUNDARY、既存成果物からの導出なら "
        "DECISION_CAPTURE_DERIVED_KINDS、実行時に名付けられるなら "
        "DECISION_CAPTURE_ADHOC_KINDS に理由付きで宣言してください。")


def test_unresolved_kind_sites_are_all_declared():
    _, unresolved = _scan_all()
    undeclared = sorted({(f, line, how) for f, line, how in unresolved
                         if f not in _RUNTIME_NAMED_KIND_SITES})
    assert not undeclared, (
        "kind を解けない判断記録の書き込み地点が宣言されていません "
        "(実行時に kind が決まるなら _RUNTIME_NAMED_KIND_SITES に理由付きで "
        "足してください): " + repr(undeclared))


def test_extractor_finds_the_outbox_staging_site_not_a_filename_convention():
    sites = kinds_written_in_code().get("gate-judgement") or set()
    assert any("sales_entities.py" in s for s in sites), (
        "gate-judgement を実際の書き込み地点で拾えていません: " + repr(sorted(sites)))
    assert any("decision_outbox.GATE_JUDGEMENT_KIND" in s for s in sites), (
        "定数参照を解けていません: " + repr(sorted(sites)))


def test_extractor_finds_a_kind_that_only_a_builder_carries():
    sites = kinds_written_in_code().get("pr-intent") or set()
    assert any("decision_derive.py" in s for s in sites), repr(sorted(sites))


def test_guard_fails_on_a_new_kind_staged_through_the_outbox(tmp_path):
    src = (
        "import decision_outbox\n"
        "\n"
        "def stage_new_class_judgement(target, outcome, reason, actor):\n"
        "    payload = {\n"
        '        "kind": "brand-new-judgement",\n'
        '        "decision": outcome,\n'
        '        "rationale": reason or None,\n'
        '        "decided_by": actor,\n'
        '        "related": {"target_id": target},\n'
        "    }\n"
        "    return decision_outbox.stage(payload, verify=None)\n"
    )
    p = tmp_path / "new_class_entities.py"
    p.write_text(src, encoding="utf-8")
    resolved, _ = kind_sites_in(str(p))
    assert "brand-new-judgement" in resolved, (
        "新しい積み経路を見逃しました: " + repr(resolved))
    assert "brand-new-judgement" not in _declared_kinds()


def test_extractor_resolves_a_constant_reference(tmp_path):
    (tmp_path / "some_kinds.py").write_text(
        'OTHER_KIND = "cross-module"\n', encoding="utf-8")
    src = (
        "import some_kinds\n"
        '\nLOCAL_KIND = "same-module"\n'
        "\n"
        "def write_local(client, pid, outcome):\n"
        "    client.record_decision(pid, {\n"
        '        "kind": LOCAL_KIND,\n'
        '        "decision": outcome,\n'
        '        "decided_by": "autonomous-AI",\n'
        "    })\n"
        "\n"
        "def write_cross(client, pid, outcome):\n"
        "    client.record_decision(pid, {\n"
        '        "kind": some_kinds.OTHER_KIND,\n'
        '        "decision": outcome,\n'
        '        "decided_by": "autonomous-AI",\n'
        "    })\n"
    )
    p = tmp_path / "cmd_y.py"
    p.write_text(src, encoding="utf-8")
    resolved, unresolved = kind_sites_in(str(p))
    assert "same-module" in resolved, repr(resolved)
    assert "cross-module" in resolved, (
        "<module>.定数 を解けていません: " + repr((resolved, unresolved)))


def test_extractor_ignores_dicts_that_are_not_decision_payloads(tmp_path):
    src = (
        "def arms():\n"
        "    return {\n"
        '        "kind": "root",\n'
        '        "phase_ball": None,\n'
        '        "evidence_arms": [],\n'
        '        "decision": {"kind": "completion_approval"},\n'
        '        "deliverable": {"kind": "achievement"},\n'
        "    }\n"
        "\n"
        "def claim_response(claim_id, decision, sid, reason):\n"
        "    return {\n"
        '        "kind": "claim_response",\n'
        '        "claim_id": claim_id,\n'
        '        "decision": decision,\n'
        '        "from_session_id": sid,\n'
        '        "reason": reason,\n'
        "    }\n"
        "\n"
        "def bus_event():\n"
        '    return {"kind": "trek-progress-check", "to": "x"}\n'
    )
    p = tmp_path / "unrelated.py"
    p.write_text(src, encoding="utf-8")
    resolved, unresolved = kind_sites_in(str(p))
    assert resolved == {}, "判断記録でない辞書を拾っています: " + repr(resolved)
    assert unresolved == [], (
        "判断記録でない辞書を未解決として報告しています: " + repr(unresolved))


def test_extractor_sees_the_real_tree_and_is_not_vacuous():
    written = kinds_written_in_code()
    assert len(written) >= 8, "実コードからの抽出が少なすぎます: " + repr(sorted(written))
    for expected in ("task-done", "disposition", "review-adjudication", "pr-intent",
                     "gate-judgement", "completion-verdict"):
        assert expected in written, (
            expected + " を抽出できていません: " + repr(sorted(written)))


def test_decision_capture_adhoc_kinds_have_no_producer():
    both = sorted(set(cl.DECISION_CAPTURE_ADHOC_KINDS) & set(cl.DECISION_CAPTURE_PRODUCERS))
    assert not both, (
        "DECISION_CAPTURE_ADHOC_KINDS と DECISION_CAPTURE_PRODUCERS に同じ kind が "
        f"居ます (seam ができたなら ADHOC から外してください): {both}")


def test_decision_capture_adhoc_kinds_are_outside_vocabulary():
    leaked = sorted(k for k in cl.DECISION_CAPTURE_ADHOC_KINDS
                    if k in de.KNOWN_DECISION_KINDS)
    assert not leaked, (
        "DECISION_CAPTURE_ADHOC_KINDS の kind が KNOWN_DECISION_KINDS に入りました "
        f"(専用 seam を作ったなら producer 行へ移してください): {leaked}")
