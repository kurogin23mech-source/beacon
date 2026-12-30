import copy
import os
import sys

import pytest

ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
LIB = os.path.join(ROOT, "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import core
import decision_outbox


@pytest.fixture(autouse=True)
def _clean_outbox():
    decision_outbox.discard()
    yield
    decision_outbox.discard()


def _project():
    return {"name": "p", "summary": "", "milestones": [
        {"id": "ms-9", "title": "t", "status": "in_progress", "progress": 0,
         "entries": [
             {"id": "e-1", "type": "task", "status": "todo",
              "description": "やること", "date": ""},
             {"id": "e-2", "type": "task", "status": "todo",
              "description": "別のやること", "date": ""},
         ]}]}


def test_closing_a_task_stages_a_decision():
    data = _project()
    core.task_done(data, "e-1", reason="AC 全達成")

    staged = decision_outbox.staged()
    assert len(staged) == 1, f"判断記録が積まれていない: {staged}"
    payload, verify = staged[0]
    assert payload["kind"] == "task-done"
    assert payload["decision"] == "done"
    assert payload["rationale"] == "AC 全達成"
    assert payload["related"]["task_id"] == "e-1"
    assert verify is not None, "保存後の検証述語が無い"


def test_every_path_that_closes_a_task_records_the_decision():
    data = _project()
    core.task_done(data, "e-1", reason="PR が解決した",
                   ac_waive="自動完了のため節は未判定",
                   decided_by="autonomous-AI",
                   evidence=["pr:800", "commit:abc1234"])

    payload, _ = decision_outbox.staged()[0]
    assert payload["decided_by"] == "autonomous-AI"
    assert payload["evidence"] == ["pr:800", "commit:abc1234"]
    assert payload["acceptance_waiver"].startswith("自動完了")
    assert "acceptance=waived" in payload["context"]


def test_the_verify_predicate_refuses_a_task_that_did_not_close():
    data = _project()
    core.task_done(data, "e-1", reason="x")
    _, verify = decision_outbox.staged()[0]

    assert verify(data) is True
    assert verify(_project()) is False


def test_the_acceptance_verdicts_reach_the_record():
    data = _project()
    core.task_done(data, "e-1", reason="x",
                   ac_verdicts=["1:met:コミット abc1234 で満たした",
                                "2:partial:残りは follow-up"])
    payload, _ = decision_outbox.staged()[0]
    assert "1:met" in payload["context"] and "2:partial" in payload["context"]


def test_closing_two_tasks_stages_two_records():
    data = _project()
    core.task_done(data, "e-1", reason="a")
    core.task_done(data, "e-2", reason="b")
    assert [p["related"]["task_id"] for p, _ in decision_outbox.staged()] == ["e-1", "e-2"]


def test_the_cli_handler_no_longer_writes_its_own_record():
    import cmd_task
    assert not hasattr(cmd_task, "_record_task_done_decision"), (
        "CLI 側の writer が残っている — データ層の溶接と二重に書く")


def test_pr_approve_auto_done_records_a_decision(monkeypatch):
    import cmd_pr
    data = _project()
    pr_entry = {"id": "e-pr", "type": "pr", "description": "fix",
                "meta": {"url": "https://github.com/o/r/pull/800"},
                "entries": [{"type": "commit", "meta": {"hash": "abc1234def"},
                             "description": "fix (e-1)"}]}

    core.task_done(data, "e-1", reason="PR #800 が解決",
                   decided_by="autonomous-AI",
                   evidence=cmd_pr._auto_done_evidence(pr_entry, {"task_id": "e-1"}))

    payload, _ = decision_outbox.staged()[0]
    assert payload["decided_by"] == "autonomous-AI"
    assert payload["evidence"] == ["pr:800", "commit:abc1234"]


def test_auto_done_evidence_carries_real_links():
    import cmd_pr
    got = cmd_pr._auto_done_evidence(
        {"meta": {"url": "https://github.com/o/r/pull/42"},
         "entries": [{"type": "commit", "meta": {"hash": "abc1234def"}},
                     {"type": "note", "meta": {"hash": "ignored"}},
                     {"type": "commit", "meta": {"hash": "99887766"}}]},
        {"task_id": "e-1"})
    assert got == ["pr:42", "commit:abc1234", "commit:9988776"], got

    assert cmd_pr._auto_done_evidence({"meta": {}, "entries": []}, {}) == []


def _load_scope_checker():
    import importlib.util
    path = os.path.join(ROOT, "scripts", "check-capability-scope.py")
    spec = importlib.util.spec_from_file_location("_scope_checker", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_ledger_declares_every_path_of_the_flagship_kinds():
    import capability_ledger as cl
    for kind in ("task-done", "review-adjudication"):
        assert cl.decision_capture_requires_all(kind), kind
    for producer in ("_stage_task_done_decision",
                     "_stage_operation_task_done_decision",
                     "decision_event_from_task_done"):
        assert producer in cl.DECISION_CAPTURE_PRODUCERS["task-done"], producer
    assert ("_record_review_adjudication_decision"
            in cl.DECISION_CAPTURE_PRODUCERS["review-adjudication"])


def test_the_any_of_escape_cannot_be_used_to_re_weaken_coverage():
    import capability_ledger as cl
    for kind, why in cl.DECISION_CAPTURE_ALTERNATE_PRODUCERS.items():
        assert kind in cl.DECISION_CAPTURE_PRODUCERS, (
            f"{kind} は producer 台帳に無い (綴り間違い / 消えた種別)")
        assert why.strip(), f"{kind} の代替理由が空 (黙って緩い側に倒れない)"
        producers = set(cl.DECISION_CAPTURE_PRODUCERS[kind])
        assert len(producers) == 1, (
            f"{kind} を『代替』として any 判定に緩めているが、宣言された producer が "
            f"{sorted(producers)} と複数ある。代替と言えるのは 1 つの実装に還元される "
            f"場合だけ —— 別々の経路なら全数配線 (all) を満たすべきで、ここに逃がすのは "
            f"被覆の再緩和にあたる。")


def test_producer_coverage_is_path_level_not_one_of(monkeypatch):
    import capability_ledger as cl
    mod = _load_scope_checker()

    kind = "review-adjudication"
    producers = sorted(cl.DECISION_CAPTURE_PRODUCERS[kind])
    assert len(producers) >= 2, f"この試験は複数 producer の kind で測る: {producers}"

    all_tokens = set()
    for ps in cl.DECISION_CAPTURE_PRODUCERS.values():
        all_tokens |= set(ps)
    partially_wired = all_tokens - {producers[0]}
    monkeypatch.setattr(mod, "_wired_tokens", lambda _trees: partially_wired)
    monkeypatch.setattr(mod, "_load_trees", lambda _paths: [])

    gaps = mod.find_decision_capture_gaps()

    hit = [g for g in gaps if g["kind"] == kind]
    assert hit, (
        f"producer {producers[0]} が未配線なのに gap が出ない — checker が "
        f"「どれか 1 つ在れば緑」(種別単位) に戻っている: {gaps}")
    assert hit[0]["unwired"] == [producers[0]], hit[0]

    alt = next(iter(cl.DECISION_CAPTURE_ALTERNATE_PRODUCERS), "")
    if alt:
        alt_producers = sorted(cl.DECISION_CAPTURE_PRODUCERS[alt])
        if len(alt_producers) >= 2:
            monkeypatch.setattr(mod, "_wired_tokens",
                                lambda _t: all_tokens - {alt_producers[0]})
            assert not [g for g in mod.find_decision_capture_gaps()
                        if g["kind"] == alt]


def test_every_call_site_declares_whether_it_captures():
    import ast
    import io as _io

    targets = {"task_done", "operation_task_done"}
    offenders = []
    seen = 0
    for rel in ("lib", "server"):
        base = os.path.join(ROOT, rel)
        for name in sorted(os.listdir(base)):
            if not name.endswith(".py"):
                continue
            path = os.path.join(base, name)
            tree = ast.parse(_io.open(path, encoding="utf-8").read())
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                fn = node.func
                nm = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
                if nm not in targets:
                    continue
                if isinstance(fn, ast.Name) and nm in targets and rel == "lib" \
                        and name == "core.py":
                    continue
                seen += 1
                if "capture_decision" not in {k.arg for k in node.keywords}:
                    offenders.append(f"{rel}/{name}:{node.lineno} ({nm})")
    assert seen >= 3, (
        f"呼び出し口を {seen} 件しか見ていない — この試験が実表面を捉えていない "
        f"(CLI 2 + server 1 が最低限)")
    assert offenders == [], (
        "capture_decision を明示していない呼び出し口がある (積んだのに flush されない "
        "経路を黙って作れる):\n  " + "\n  ".join(offenders))


def test_staging_without_a_flush_cannot_grow_without_bound(capsys):
    import decision_outbox

    limit = decision_outbox._STAGE_LIMIT
    data = _project()
    for i in range(limit + 20):
        decision_outbox.stage({"kind": "task-done", "decision": "done",
                               "related": {"task_id": f"e-{i}"}}, verify=None)

    assert len(decision_outbox.staged()) <= limit, (
        f"待ち行列が上限 {limit} を超えて伸びている")
    err = capsys.readouterr().err
    assert "flush していません" in err, f"上限超過を名乗っていない: {err!r}"
    assert err.count("flush していません") == 1, "1 プロセス 1 回だけ述べること"


def test_the_server_path_does_not_stage(monkeypatch):
    import decision_outbox
    data = _project()
    core.task_done(data, "e-1", reason="server route", capture_decision=False)
    assert decision_outbox.staged() == (), (
        "flush されない経路なのに積んでいる")


def test_operation_task_done_also_stages_a_decision():
    import decision_outbox
    data = {"name": "p", "summary": "", "operations": [
        {"id": "op-1", "title": "o", "status": "open", "entries": [
            {"id": "e-9", "type": "operation_task", "status": "todo",
             "description": "やること"}]}]}

    core.operation_task_done(data, "e-9", reason="片付いた",
                             capture_decision=True)

    staged = decision_outbox.staged()
    assert len(staged) == 1, f"operation task の完了が記録されていない: {staged}"
    payload, verify = staged[0]
    assert payload["kind"] == "task-done"
    assert payload["related"]["task_id"] == "e-9"
    assert "operation=op-1" in payload["context"], payload["context"]
    assert verify is not None and verify(data) is True
    assert verify({"name": "p", "summary": "", "operations": [
        {"id": "op-1", "entries": [{"id": "e-9", "status": "todo"}]}]}) is False


def test_operation_task_done_respects_the_capture_flag():
    import decision_outbox
    data = {"name": "p", "summary": "", "operations": [
        {"id": "op-1", "title": "o", "status": "open", "entries": [
            {"id": "e-9", "type": "operation_task", "status": "todo",
             "description": "x"}]}]}
    core.operation_task_done(data, "e-9", reason="x", capture_decision=False)
    assert decision_outbox.staged() == ()


def test_only_flushing_modules_may_capture():
    import ast
    import io as _io

    targets = {"task_done", "operation_task_done"}
    problems = []
    checked = 0
    for rel in ("lib", "server"):
        base = os.path.join(ROOT, rel)
        for name in sorted(os.listdir(base)):
            if not name.endswith(".py") or (rel == "lib" and name == "core.py"):
                continue
            src = _io.open(os.path.join(base, name), encoding="utf-8").read()
            tree = ast.parse(src)
            flushes = any(
                isinstance(n, ast.Call)
                and (n.func.attr if isinstance(n.func, ast.Attribute)
                     else getattr(n.func, "id", "")) == "save_project"
                for n in ast.walk(tree))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                fn = node.func
                nm = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
                if nm not in targets:
                    continue
                kw = {k.arg: k.value for k in node.keywords}
                val = kw.get("capture_decision")
                literal = getattr(val, "value", None) if isinstance(val, ast.Constant) else None
                checked += 1
                where = f"{rel}/{name}:{node.lineno} ({nm})"
                if literal is None:
                    problems.append(f"{where}: capture_decision が真偽値リテラルでない")
                elif literal and not flushes:
                    problems.append(
                        f"{where}: capture_decision=True だが この file は save_project を "
                        f"呼ばない (= flush されないので積んだ分は書かれないまま溜まる)")
                elif (not literal) and flushes:
                    problems.append(
                        f"{where}: capture_decision=False だが この file は save_project を "
                        f"呼ぶ (= 記録できる経路なのに記録していない)")
    assert checked >= 3, f"呼び出し口を {checked} 件しか見ていない (CLI 2 + server 1 が最低限)"
    assert problems == [], "積む / 積まないの宣言が保存経路と食い違っている:\n  " + "\n  ".join(problems)
