#!/usr/bin/env python3
import os
import sys
import json

import core
import work_model
import transition_approval as _ta
import target_descriptor as _td
import target_engine as _te
import occupation
import deliverable_capture

from commands_shared import (
    _actor_str,
    _ai_session_direct_completion_ban_active,
    _self_close_ban_refuse,
    _fire_review_due_trigger,
    _print_evidence_guidance,
    _release_occupation_for_transition,
    _claim_occupation_for_work,
    _resolve_session_id,
    _session_kind_is_human,
    human_claim_provenance,
    _stdin_is_a_terminal,
    _spec_exists_for_ms,
    _spec_exists_for_op,
    _spec_updated_at_for_target,
    get_store,
    load_project,
    save_project,
)


def _apply_transition(data: dict, target_id: str, new_state: str, *,
                      reason: str = "") -> None:
    kind = core._approval_target_kind(target_id)
    if kind == "milestone":
        if new_state == "observing":
            core.milestone_update(data, target_id, status="observing",
                                  reason=reason)
            _release_occupation_for_transition(data, target_id, reason="observe")
        else:
            ms = core.milestone_done(data, target_id, reason=reason)
            _release_occupation_for_transition(data, target_id, reason="done")
            deliverable_capture.capture_target_completion(data, ms, reason=reason)
    elif kind == "operation":
        core.operation_close(data, target_id)
    else:
        raise ValueError(
            f"transition apply not supported for target {target_id!r} "
            f"(kind={kind or 'unknown'})")


def _evidence_required_message(eid: str, target_id: str) -> str:
    verdicts = "|".join(_ta.REVIEW_EVIDENCE_VERDICTS)
    return (
        f"Error: 承認依頼 {eid} に独立レビューの証拠が添付されていません "
        f"(ms-119 / e-4205)。承認は実装者の自己申告 intent だけでは通りません。\n"
        f"  次のいずれかを:\n"
        f"    1. 独立 judge を回して証拠を添付する — "
        f"`beacon review context --type attainment --target {target_id}` で判定を"
        f"生成し、\n"
        f"       `beacon target attach-review-evidence {eid} --verdict <{verdicts}> "
        f"--summary <text>` で記録する。\n"
        f"    2. 独立証拠なしで承認すると明示する — `--acknowledge-no-evidence` "
        f"(監査に記録が残ります)。\n")


def _backlog_undisposed_message(eid: str, target_id: str, undisposed: list) -> str:
    body = _ta.format_backlog_gap(undisposed, target_id=target_id,
                                  spec_updated_at=_spec_updated_at_for_target(target_id))
    return (
        f"Error: 承認依頼 {eid} は未着手タスクの disposition が未完です "
        f"(ms-119 / e-4579、区分は ms-181 / e-6999)。\n"
        f"  **数える区分**: {_ta.BACKLOG_GATED_LABEL}。\n"
        f"  **数えない区分**: {' / '.join(_ta.BACKLOG_UNGATED_PRIORITIES)} "
        f"(見た上で低いと判断済なので残余として扱う)。\n"
        f"  untriaged は『低い』ではなく『人がまだ判断していない』印なので数える側です"
        f" — 判断していないものを低いものとして扱わないため。\n"
        f"  attainment は AC (アウトカム) 軸で定義しますが、未着手の重要作業は"
        f"『必要と符号化された既知作業』であり、掃除機がある≠掃除した の穴です。\n"
        f"  各タスクに done / superseded[理由] / blocks-attainment のいずれかを付ける"
        f"まで、この承認は構造的に未完成として通りません。\n"
        f"  (どうしても skip する場合は --acknowledge-undisposed-backlog、監査に記録が"
        f"残ります。)\n"
        f"{body}\n"
    )


def _backlog_blocked_message(eid: str, target_id: str, blocking: list) -> str:
    body = _ta.format_blocks_attainment(blocking, target_id=target_id)
    return (
        f"Error: 承認依頼 {eid} は blocks-attainment と判定されたタスクが残っている"
        f"ため通りません (ms-119 / e-4579)。\n"
        f"  blocks-attainment は「まだ必要で未完」の明示記録なので、attainment 主張は"
        f"その記録上 false です。\n"
        f"  各タスクを完了して disposition を done に更新するか superseded[理由必須] に"
        f"切り替えるまで、この承認は構造的に通りません。\n"
        f"  (どうしても skip する場合は --acknowledge-undisposed-backlog、監査に記録が"
        f"残ります。)\n"
        f"{body}\n"
    )


def _parse_evidence() -> list:
    raw = os.environ.get("BEACON_EVIDENCE", "").strip()
    if not raw:
        return []
    return [x.strip() for x in raw.split(",") if x.strip()]


def cmd_target_review_request():
    target_id = os.environ.get("BEACON_TARGET_ID", "").strip()
    new_state = os.environ.get("BEACON_NEW_STATE", "").strip()
    old_state = os.environ.get("BEACON_OLD_STATE", "").strip()
    intent = os.environ.get("BEACON_INTENT", "").strip()
    evidence = _parse_evidence()
    if not target_id or not new_state:
        print("Usage: beacon target review-request <target-id> --new-state "
              "<state> [--old-state <state>] [--intent <text>] "
              "[--evidence e-1,e-2]", file=sys.stderr)
        sys.exit(1)
    data = load_project()
    try:
        target = core._find_approval_target(data, target_id)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    if not old_state:
        old_state = target.get("status", "")
    kind = core._approval_target_kind(target_id)
    if not _ta.requires_spine_approval(kind, old_state, new_state):
        print(
            f"Error: {target_id} の {old_state} → {new_state} は目的達成レビュー"
            f"対象外です (完了主張でない routine 遷移、または sales opportunity は"
            f"既存 judge 経路)。", file=sys.stderr)
        sys.exit(1)
    eid = core.target_transition_approval_add(
        data, target_id, old_state=old_state, new_state=new_state,
        intent=intent, evidence=evidence, actor=_actor_str(),
        session_id=_resolve_session_id() or "")
    save_project(data, op={"op": "target_transition_approval_add",
                           "target_id": target_id, "entry_id": eid})
    _has_spec = (_spec_exists_for_ms(target_id) if kind == "milestone"
                 else _spec_exists_for_op(target_id) if kind == "operation"
                 else False)
    _fire_review_due_trigger(target_id, kind, old_state, new_state,
                             target_title=work_model.target_label(target),
                             has_spec=_has_spec, gated=True)
    print(f"目的達成レビュー依頼を作成: {eid}")
    print(f"  {target_id}: {old_state} -> {new_state} (人間承認待ち)")
    if intent:
        print(f"  intent: {intent}")
    if evidence:
        print(f"  evidence: {', '.join(evidence)}")
    _gap = _ta.format_criteria_gap(
        _ta.assess_completion_criteria(
            has_spec=_has_spec,
            objective=target.get("objective", ""),
            acceptance=target.get("acceptance_criteria", ""),
            intent=intent),
        target_id=target_id)
    if _gap:
        print(_gap)
    _bgap = _ta.format_backlog_gap(
        core.unstarted_priority_tasks(target), target_id=target_id,
        spec_updated_at=_spec_updated_at_for_target(target_id))
    if _bgap:
        print(_bgap)
    _print_evidence_guidance(eid, target_id)
    print(f"  確定 (= 遷移実行): beacon target approve {eid} [--rationale <text>]")
    print(f"  却下 (= 遷移せず): beacon target reject {eid} [--rationale <text>]")


def _decided_by_for_gate() -> str:
    from commands_shared import decided_by_for_gate
    return decided_by_for_gate()


NO_REVIEW_EVIDENCE_ACK_TAG = "no-review-evidence-ack"


def _record_completion_verdict_decision(target_id, verdict, entry, approval_rationale):
    from commands_shared import (best_effort_completion_decision,
                                 record_completion_decision, _is_cloud_mode,
                                 _get_api_client)
    with best_effort_completion_decision(target_id, verdict):
        if not _is_cloud_mode():
            return
        meta = entry.get("meta") or {}
        intent = (meta.get("intent") or "").strip()
        rev = meta.get("review_evidence") or []
        parts = []
        if approval_rationale:
            parts.append(f"承認: {approval_rationale}")
        if intent:
            parts.append(f"主張(intent): {intent}")
        for r in rev:
            v = (r.get("verdict") or "").strip()
            s = (r.get("summary") or "").strip()
            if v or s:
                parts.append(f"独立レビュー[{r.get('source', '?')}] {v}: {s}".strip())
        rationale = " / ".join(parts) or None
        evidence = []
        for e in (meta.get("evidence") or []):
            if e and e not in evidence:
                evidence.append(e)
        for r in rev:
            src = (r.get("source") or "").strip()
            if src and f"review:{src}" not in evidence:
                evidence.append(f"review:{src}")
        _gate = meta.get("approval_gate") or {}
        if _gate.get("no_evidence_ack"):
            evidence.append(NO_REVIEW_EVIDENCE_ACK_TAG)
            parts.append("⚠ 独立レビューの証拠ゼロのまま意識的に承認 "
                         "(BEACON_ACK_NO_EVIDENCE=1)")
            rationale = " / ".join(parts) or None
        client, config = _get_api_client()
        project_id = config.get("project_id", "")
        if not project_id:
            return
        record_completion_decision(client, project_id, {
            "kind": "completion-verdict",
            "decision": verdict,
            "rationale": rationale,
            "decided_by": _decided_by_for_gate(),
            "evidence": evidence,
            "related": {"target_id": target_id},
        }, target_id=target_id, verdict=verdict)


def cmd_target_approve():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "").strip()
    rationale = os.environ.get("BEACON_RATIONALE", "").strip()
    if not entry_id:
        print("Usage: beacon target approve <entry-id> [--rationale <text>]",
              file=sys.stderr)
        sys.exit(1)
    if _ai_session_attainment_approve_ban_active():
        print(
            "Error: approving a 目的達成 (target attainment) verdict from an AI "
            "session is refused (ms-119 / e-4006 structural guard).\n"
            "  SPEC § 方針2: the verdict that a target met its goal is *owned* by "
            "the human, not the AI. The AI assembles evidence; the human confirms.\n"
            "  Bypass paths (= one of these makes the approval proceed):\n"
            "    1. BEACON_TARGET_APPROVE_USER_OVERRIDE=1 — explicit user opt-in "
            "for this approval.\n"
            "    2. BEACON_SESSION_KIND=human — declare the calling session is "
            "human-driven (= straight terminal use).",
            file=sys.stderr,
        )
        sys.exit(2)
    data = load_project()
    _ack_no_ev = os.environ.get("BEACON_ACK_NO_EVIDENCE", "") == "1"
    _ack_backlog = os.environ.get("BEACON_ACK_UNDISPOSED_BACKLOG", "") == "1"
    try:
        entry, new_state = core.target_transition_approval_approve(
            data, entry_id, rationale=rationale, actor=_actor_str(),
            gate=_approval_gate_record(), allow_no_evidence=_ack_no_ev,
            allow_undisposed_backlog=_ack_backlog)
    except core.BacklogBlockedError as e:
        _r = core.find_entry(data, entry_id)
        _tid = (_r[2]["meta"].get("target_id") if _r else "") or "<target-id>"
        sys.stderr.write(_backlog_blocked_message(entry_id, _tid, e.blocking))
        sys.exit(2)
    except core.BacklogUndisposedError as e:
        _r = core.find_entry(data, entry_id)
        _tid = (_r[2]["meta"].get("target_id") if _r else "") or "<target-id>"
        sys.stderr.write(_backlog_undisposed_message(entry_id, _tid, e.undisposed))
        sys.exit(2)
    except core.EvidenceRequiredError:
        _r = core.find_entry(data, entry_id)
        _tid = (_r[2]["meta"].get("target_id") if _r else "") or "<target-id>"
        sys.stderr.write(_evidence_required_message(entry_id, _tid))
        sys.exit(2)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    target_id = entry["meta"]["target_id"]
    _r_stale = core.find_entry(data, entry_id)
    _stale = []
    if _r_stale:
        _stale = _ta.stale_done_dispositions(
            entry, core.unstarted_priority_tasks(_r_stale[0]))
    try:
        _apply_transition(data, target_id, new_state, reason=rationale)
    except ValueError as e:
        print(f"Error applying transition: {e}", file=sys.stderr)
        sys.exit(1)
    save_project(data, op={"op": "target_transition_approval_approve",
                           "entry_id": entry_id, "target_id": target_id})
    _record_completion_verdict_decision(target_id, new_state, entry, rationale)
    print(f"承認: {target_id} を {new_state} に遷移しました ({entry_id})")
    if rationale:
        print(f"  rationale: {rationale}")
    _stale_txt = _ta.format_stale_done_warning(_stale, target_id=target_id)
    if _stale_txt:
        print(_stale_txt)
    _gate = entry["meta"].get("approval_gate", {})
    if _gate:
        _es = f", evidence={_gate['evidence_source']}" if _gate.get("evidence_source") else ""
        print(f"  gate: {_gate.get('signal')} (session_kind={_gate.get('session_kind')}{_es})")
        for _line in format_approval_gate_notice(_gate):
            print(_line)
        if _gate.get("no_evidence_ack"):
            print("  ⚠ 独立レビュー証拠なしで承認されました "
                  "(--acknowledge-no-evidence) — この遷移は監査対象です (ms-119 / e-4205)。")
        if _gate.get("backlog_check_skipped"):
            print(f"  ⚠ 未着手のタスク ({_ta.BACKLOG_GATED_LABEL}) の disposition ゲートを "
                  "skip して承認されました (--acknowledge-undisposed-backlog) — "
                  "この遷移は監査対象です (ms-119 / e-4579)。")


def cmd_target_attach_evidence():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "").strip()
    verdict = os.environ.get("BEACON_EV_VERDICT", "").strip()
    summary = os.environ.get("BEACON_EV_SUMMARY", "").strip()
    source = os.environ.get("BEACON_EV_SOURCE", "").strip()
    _verdicts = "|".join(_ta.REVIEW_EVIDENCE_VERDICTS)
    if not entry_id or not verdict or not summary:
        print(f"Usage: beacon target attach-review-evidence <entry-id> --verdict "
              f"<{_verdicts}> --summary <text> [--source <text>]", file=sys.stderr)
        sys.exit(1)
    data = load_project()
    try:
        entry = core.target_transition_approval_attach_evidence(
            data, entry_id, verdict=verdict, summary=summary,
            source=source, actor=_actor_str())
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    save_project(data, op={"op": "target_transition_approval_attach_evidence",
                           "entry_id": entry_id})
    n = len(entry["meta"].get("review_evidence", []))
    print(f"独立レビュー証拠を添付: {entry_id} (verdict={verdict}, 計 {n} 件)")
    print(f"  承認へ: beacon target approve {entry_id} [--rationale <text>]")


def _record_disposition_decision(target_id, task_id, verdict, reason, source):
    from commands_shared import (best_effort_decision_write, _is_cloud_mode,
                                 _get_api_client)
    with best_effort_decision_write(
            f"disposition for task={task_id or '?'} target={target_id or '?'} "
            f"verdict={verdict}",
            recovery_hint="the disposition itself is applied — do not re-apply"):
        if not _is_cloud_mode():
            return
        client, config = _get_api_client()
        project_id = config.get("project_id", "")
        if not project_id:
            return
        client.record_decision(project_id, {
            "kind": "disposition",
            "decision": verdict,
            "rationale": reason or None,
            "decided_by": _decided_by_for_gate(),
            "evidence": [f"source:{source}"] if source else [],
            "related": {"task_id": task_id, "target_id": target_id},
        })


def cmd_target_attach_disposition():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "").strip()
    task_id = os.environ.get("BEACON_DISP_TASK", "").strip()
    disposition = os.environ.get("BEACON_DISP_DISPOSITION", "").strip()
    verdict_alias = os.environ.get("BEACON_DISP_VERDICT", "").strip()
    reason = os.environ.get("BEACON_DISP_REASON", "").strip()
    source = os.environ.get("BEACON_DISP_SOURCE", "").strip()
    _verdicts = "|".join(_ta.DISPOSITION_VERDICTS)
    if disposition and verdict_alias and disposition != verdict_alias:
        print("Error: --disposition と --verdict (旧 alias) が両方指定され値が異なります。"
              "--disposition のみを使ってください "
              f"(値域: {_verdicts})。", file=sys.stderr)
        sys.exit(1)
    verdict = disposition or verdict_alias
    if not entry_id or not task_id or not verdict:
        print(f"Usage: beacon target attach-disposition <entry-id> --task <task-id> "
              f"--disposition <{_verdicts}> [--reason <text> (superseded 時必須)] "
              f"[--source <text>]",
              file=sys.stderr)
        sys.exit(1)
    data = load_project()
    try:
        entry = core.target_transition_approval_attach_disposition(
            data, entry_id, task_id=task_id, verdict=verdict, reason=reason,
            source=source, actor=_actor_str())
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    save_project(data, op={"op": "target_transition_approval_attach_disposition",
                           "entry_id": entry_id})
    _record_disposition_decision(
        (entry.get("meta") or {}).get("target_id", ""),
        task_id, verdict, reason, source)
    n = len(_ta.disposition_map(entry))
    print(f"disposition を記録: {entry_id} ({task_id} → {verdict}, "
          f"disposition 済 {n} タスク)")
    _tgt = core.find_entry(data, entry_id)
    if _tgt:
        remaining = _ta.undisposed_backlog(
            entry, core.unstarted_priority_tasks(_tgt[0]))
        _rtid = entry["meta"].get("target_id", "")
        _gap = _ta.format_backlog_gap(
            remaining, target_id=_rtid,
            spec_updated_at=_spec_updated_at_for_target(_rtid))
        _blocking = core.tasks_blocking_attainment(_tgt[0], entry)
        if _blocking:
            print(_ta.format_blocks_attainment(_blocking, target_id=_rtid))
        if _gap:
            print(_gap)
        elif not _blocking:
            print(f"  全 backlog disposition 済 — 承認へ: "
                  f"beacon target approve {entry_id} [--rationale <text>]")


def cmd_target_reject():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "").strip()
    rationale = os.environ.get("BEACON_RATIONALE", "").strip()
    if not entry_id:
        print("Usage: beacon target reject <entry-id> [--rationale <text>]",
              file=sys.stderr)
        sys.exit(1)
    data = load_project()
    try:
        entry = core.target_transition_approval_reject(
            data, entry_id, rationale=rationale, actor=_actor_str())
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    meta = entry["meta"]
    save_project(data, op={"op": "target_transition_approval_reject",
                           "entry_id": entry_id,
                           "target_id": meta["target_id"]})
    print(f"却下: {meta['target_id']} の {meta['old_state']} -> "
          f"{meta['new_state']} 遷移は実行されません ({entry_id})")
    if rationale:
        print(f"  rationale: {rationale}")


def _task_live_status(container: dict, task_id: str) -> str:
    def _walk(entries):
        for e in entries or []:
            if e.get("id") == task_id:
                return e.get("status") or ""
            found = _walk(e.get("entries", []))
            if found is not None:
                return found
        return None
    return _walk(container.get("entries", [])) or ""


def cmd_target_list():
    target_filter = os.environ.get("BEACON_TARGET_ID", "").strip()
    pending_only = os.environ.get("BEACON_PENDING", "") == "1"
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    data = load_project()
    rows = []
    containers = list(data.get("milestones", [])) + list(data.get("operations", []))
    for c in containers:
        for e in c.get("entries", []):
            if e.get("type") != "target-transition-approval":
                continue
            m = e.get("meta", {})
            if target_filter and m.get("target_id") != target_filter:
                continue
            if pending_only and m.get("approval_status") != "pending":
                continue
            rows.append((e, c))
    if json_mode:
        print(json.dumps([e for e, _c in rows], ensure_ascii=False))
        return
    if not rows:
        print("(no transition-approval requests)")
        return
    for e, _container in rows:
        m = e.get("meta", {})
        st = m.get("approval_status", "?")
        icon = {"pending": "◌", "approved": "●", "rejected": "✗"}.get(st, st)
        print(f"  {icon} [{e.get('id')}] {m.get('target_id')}: "
              f"{m.get('old_state')} -> {m.get('new_state')} [{st}]")
        if m.get("intent"):
            print(f"      intent: {m.get('intent')}")
        if st == "pending":
            for rev in m.get("review_evidence", []) or []:
                _src = f" [{rev.get('source')}]" if rev.get("source") else ""
                print(f"      review: {rev.get('verdict')}{_src} — "
                      f"{rev.get('summary', '')}")
            disp = _ta.disposition_map(e)
            if disp:
                _live = {t.get("id"): (t.get("status") or "")
                         for t in core.unstarted_priority_tasks(_container)}
                print(f"      disposition 表 ({len(disp)} タスク):")
                for tid, rec in disp.items():
                    _rsn = f" — {rec.get('reason')}" if rec.get("reason") else ""
                    _ls = _live.get(tid) or _task_live_status(_container, tid)
                    _lstxt = f" (live: {_ls})" if _ls else ""
                    print(f"        {tid}: {rec.get('verdict')}{_lstxt}{_rsn}")


def _resolve_descriptor(data: dict, kind: str) -> dict:
    kind = (kind or "").strip()
    if not kind:
        print("Error: --class <kind> は必須です", file=sys.stderr)
        sys.exit(1)
    desc = occupation.effective_get_descriptor(data, kind)
    if desc is None:
        declared = [(d.get("kind") or "").strip()
                    for d in _td.load_descriptors(data)
                    if isinstance(d, dict) and (d.get("kind") or "").strip()]
        builtin = [k for k in (
                       (d.get("kind") or "").strip()
                       for d in occupation.effective_descriptors(data)
                       if isinstance(d, dict) and (d.get("kind") or "").strip())
                   if k not in declared]
        parts = []
        if declared:
            parts.append(f"宣言済: {', '.join(declared)}")
        if builtin:
            parts.append(f"ビルトイン (職種既定): {', '.join(builtin)}")
        detail = " / ".join(parts) if parts \
            else "このプロジェクトは target-class を1つも持ちません"
        print(f"Error: target-class '{kind}' の記述子がありません ({detail})",
              file=sys.stderr)
        sys.exit(1)
    problems = _td.validate_descriptor(desc)
    if problems:
        print(f"Error: target-class '{kind}' の記述子に問題があります:",
              file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        print("  project.json の target_classes を修正してください。",
              file=sys.stderr)
        sys.exit(1)
    return desc


def _parse_field_pairs() -> dict:
    out: dict = {}
    raw = os.environ.get("BEACON_FIELDS", "")
    for line in raw.split("\n"):
        line = line.strip()
        if not line:
            continue
        if "=" not in line:
            print(f"Error: --field は key=value 形式です (受領: {line!r})",
                  file=sys.stderr)
            sys.exit(1)
        key, val = line.split("=", 1)
        out[key.strip()] = val.strip()
    return out


def _print_child_fields(declared: list, item: dict) -> None:
    for f in declared:
        if not isinstance(f, dict):
            continue
        key = (f.get("key") or "").strip()
        if key and key in item:
            print(f"  {key} = {item[key]}")


def cmd_target_create():
    kind = os.environ.get("BEACON_TARGET_CLASS", "").strip()
    label = os.environ.get("BEACON_LABEL", "").strip()
    if not label:
        print("Usage: beacon target create --class <kind> --label <text> "
              "[--field key=value ...]", file=sys.stderr)
        sys.exit(1)
    data = load_project()
    desc = _resolve_descriptor(data, kind)
    fields = _parse_field_pairs()
    try:
        rec = _te.create_target(data, desc, label=label, fields=fields,
                                actor=_actor_str())
    except _te.TargetEngineError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    save_project(data, op={"op": "target_create", "kind": kind,
                           "target_id": rec["id"]})
    phase = rec.get("phase", "")
    print(f"作成: [{rec['id']}] {label} (class={kind})")
    if phase:
        print(f"  phase: {phase}")


def _print_completion_reference(desc, rec, new_phase) -> bool:
    ref = _te.completion_reference(desc, rec, new_phase)
    budget = _te.budget_status(desc, rec)
    if not ref and not budget:
        return False
    print("■ 照合の材料 (着手時に決めたこと)")
    for row in ref:
        print(f"  {row['label']}: {row['value']}")
    if budget and (budget["target_budget"] or budget["spent_total"]):
        spent = budget["spent_total"]
        declared = budget["target_budget"]
        line = f"  実際にかけた時間: {spent:g}h"
        if declared:
            diff = spent - declared
            if diff > 0:
                line += f" (予算 {declared:g}h を {diff:g}h 超過)"
            elif diff < 0:
                line += f" (予算 {declared:g}h に対し {-diff:g}h 残し)"
            else:
                line += f" (予算 {declared:g}h ちょうど)"
        print(line)
    print("")
    sys.stdout.flush()
    return True


def cmd_target_advance():
    kind = os.environ.get("BEACON_TARGET_CLASS", "").strip()
    target_id = os.environ.get("BEACON_TARGET_ID", "").strip()
    to_phase = os.environ.get("BEACON_TO_PHASE", "").strip()
    reason = os.environ.get("BEACON_REASON", "").strip()
    if not target_id:
        print("Usage: beacon target advance --class <kind> <target-id> "
              "[--to <phase>] [--reason <text>]", file=sys.stderr)
        sys.exit(1)
    data = load_project()
    desc = _resolve_descriptor(data, kind)
    fields = _parse_field_pairs()
    _target_now = _te.find_target(data, desc, target_id)
    _intended = (to_phase.strip() or _te.next_phase_after(desc, _target_now))
    _shown = True
    if _target_now is not None and _te.is_terminal_phase(desc, _intended):
        _shown = _print_completion_reference(desc, _target_now, _intended)
    try:
        rec, old, new = _te.advance_target(data, desc, target_id,
                                           to_phase=to_phase, fields=fields,
                                           actor=_actor_str(), reason=reason,
                                           reference_shown=_shown)
    except _te.TargetEngineError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    _claim_occupation_for_work(data, target_id)
    save_project(data, op={"op": "target_advance", "kind": kind,
                           "target_id": target_id})
    print(f"フェーズ進行: [{target_id}] {old} -> {new}")
    for k, v in fields.items():
        print(f"  {k} = {v}")
    if _te.is_terminal_phase(desc, new):
        print(f"  ※ '{new}' は最終フェーズです。完了は "
              f"beacon target close --class {kind} {target_id}")
        label = (rec.get("label") or rec.get("title") or "") if isinstance(rec, dict) else ""
        _fire_review_due_trigger(
            target_id, kind, old, new, target_title=label,
            has_spec=_spec_exists_for_descriptor_target(target_id),
            is_completion=True)


TARGET_CLOSE_USAGE = (
    "beacon target close --class <kind> <target-id> "
    "[--field <照合結果field>=<値>] [--reason <text>]")


def cmd_target_close():
    kind = os.environ.get("BEACON_TARGET_CLASS", "").strip()
    target_id = os.environ.get("BEACON_TARGET_ID", "").strip()
    reason = os.environ.get("BEACON_REASON", "").strip()
    if not target_id:
        print(f"Usage: {TARGET_CLOSE_USAGE}", file=sys.stderr)
        sys.exit(1)
    if _ai_session_direct_completion_ban_active():
        _self_close_ban_refuse(
            target_id, f"closing {target_id}",
            f"beacon target close --class {kind} {target_id}")
    data = load_project()
    desc = _resolve_descriptor(data, kind)
    fields = _parse_field_pairs()
    _rec_now = _te.find_target(data, desc, target_id)
    _shown = True
    if _rec_now is not None:
        _terminals = _td.terminal_phase_keys(desc)
        _cur = _te.current_phase(_rec_now)
        _ref_phase = _cur if _cur in _terminals else (
            _terminals[0] if _terminals else _cur)
        _shown = _print_completion_reference(desc, _rec_now, _ref_phase)
    try:
        _te.close_target(data, desc, target_id, actor=_actor_str(),
                         reason=reason, fields=fields,
                         acknowledge=os.environ.get("BEACON_ACKNOWLEDGE") == "1",
                         reference_shown=_shown)
    except (_te.TargetEngineError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    _release_occupation_for_transition(data, target_id, reason="close")
    _rec_for_capture = _te.find_target(data, desc, target_id)
    if isinstance(_rec_for_capture, dict):
        import target_completion
        _cc = _te.completion_check_status(desc, _rec_for_capture)
        _verdict = (_cc.get("verdict") or "done") if _cc else "done"
        target_completion.on_target_completion(data, _rec_for_capture,
                                               verdict=_verdict, reason=reason)
    save_project(data, op={"op": "target_close", "kind": kind,
                           "target_id": target_id})
    print(f"完了: [{target_id}] を done にしました")
    if reason:
        print(f"  reason: {reason}")
    rec_closed = _te.find_target(data, desc, target_id)
    label = (rec_closed.get("label") or rec_closed.get("title") or "") \
        if isinstance(rec_closed, dict) else ""
    prev_phase = _te.current_phase(rec_closed) if isinstance(rec_closed, dict) else ""
    _fire_review_due_trigger(
        target_id, kind, prev_phase or "open", "done", target_title=label,
        has_spec=_spec_exists_for_descriptor_target(target_id),
        is_completion=True)


def cmd_target_instances():
    kind = os.environ.get("BEACON_TARGET_CLASS", "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    data = load_project()
    desc = _resolve_descriptor(data, kind)
    rows = [_te.project_target(desc, r) for r in _te.list_targets(data, desc)]
    if json_mode:
        print(json.dumps(rows, ensure_ascii=False))
        return
    if not rows:
        print(f"(class '{kind}' の target はまだありません)")
        return
    for r in rows:
        icon = "●" if r["status"] == work_model.DONE_STATUS else "○"
        detail = r.get("detail", {})
        phase = f" [{detail.get('phase')}]" if detail.get("phase") else ""
        counts = ""
        if r.get("work_items_total"):
            counts = f" WorkItem {r.get('work_items_done', 0)}/{r['work_items_total']}"
        if detail.get("evidence_total"):
            counts += f" Evidence {detail['evidence_total']}"
        ball = detail.get("who_has_the_ball")
        ball_str = f" ball:{ball}" if ball else ""
        print(f"  {icon} [{r['id']}] {r['label']}{phase}{counts}{ball_str} — "
              f"{r['status']}")
        if detail.get("split_from"):
            print(f"      ← {detail['split_from']} から切り出し")
        if detail.get("next_move"):
            print(f"      次の一手: {detail['next_move']}")
        for _sig in (detail.get("stop_signals") or []):
            print(f"      ⚠ {_sig['message']}")


def cmd_target_work_item():
    action = os.environ.get("BEACON_WI_ACTION", "").strip()
    kind = os.environ.get("BEACON_TARGET_CLASS", "").strip()
    target_id = os.environ.get("BEACON_TARGET_ID", "").strip()
    item_id = os.environ.get("BEACON_WI_ITEM_ID", "").strip()
    desc_text = os.environ.get("BEACON_WI_DESC", "").strip()
    reason = os.environ.get("BEACON_REASON", "").strip()
    acknowledge = os.environ.get("BEACON_ACKNOWLEDGE") == "1"
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not target_id:
        print("Usage: beacon target work-item <add|done|cancel|list> --class <kind> "
              "<target-id> ...", file=sys.stderr)
        sys.exit(1)
    import terminal_gate as _tg
    _TERMINAL_WI_ACTIONS = ("done", "cancel")
    if _tg.audit_flag_was_given() and action not in _TERMINAL_WI_ACTIONS:
        print(
            f"Error: --reason / --acknowledge は {' / '.join(_TERMINAL_WI_ACTIONS)} "
            f"にだけ意味があります。`{action or '(動詞なし)'}` は監査エントリを"
            f"読まないので、渡した理由は記録されず黙って捨てられます — 受理せず"
            f"拒否します。旗を外して再実行してください。", file=sys.stderr)
        sys.exit(1)
    data = load_project()
    desc = _resolve_descriptor(data, kind)
    try:
        if action == "add":
            if not desc_text:
                print("Error: WorkItem の説明は --desc <text> で指定してください "
                      "(positional は target-id のみ)", file=sys.stderr)
                sys.exit(1)
            item = _te.add_work_item(data, desc, target_id, desc_text,
                                     fields=_parse_field_pairs(),
                                     actor=_actor_str())
            save_project(data, op={"op": "target_work_item_add", "kind": kind,
                                   "target_id": target_id, "item_id": item["id"]})
            print(f"WorkItem 追加: [{item['id']}] {desc_text}")
            _print_child_fields(_td.work_item_fields(desc), item)
        elif action == "done":
            item = _te.complete_work_item(
                data, desc, target_id, item_id, actor=_actor_str(),
                reason=reason, acknowledge=acknowledge)
            save_project(data, op={"op": "target_work_item_done", "kind": kind,
                                   "target_id": target_id, "item_id": item_id})
            print(f"WorkItem 完了: [{item_id}]")
        elif action == "cancel":
            if not reason:
                print("Error: 取り消しには理由が必要です "
                      "(--reason \"やらないと決めた理由\")", file=sys.stderr)
                sys.exit(1)
            _te.cancel_work_item(data, desc, target_id, item_id,
                                 actor=_actor_str(), reason=reason)
            save_project(data, op={"op": "target_work_item_cancel",
                                   "kind": kind, "target_id": target_id,
                                   "item_id": item_id})
            print(f"WorkItem 取り消し: [{item_id}]")
            print(f"  理由: {reason}")
        elif action == "list":
            rec = _te.find_target(data, desc, target_id)
            if rec is None:
                print(f"Error: target が見つかりません: {target_id}",
                      file=sys.stderr)
                sys.exit(1)
            items = _te.list_work_items(rec)
            if json_mode:
                print(json.dumps(items, ensure_ascii=False))
                return
            if not items:
                print(f"({target_id} に WorkItem はまだありません)")
                return
            for it in items:
                if work_model.is_cancelled(it):
                    icon = "×"
                elif work_model.is_done(it):
                    icon = "●"
                else:
                    icon = "○"
                why = ""
                if work_model.is_cancelled(it):
                    reason_txt = (it.get("meta") or {}).get("cancel_reason", "")
                    why = f"  — 取り消し: {reason_txt}" if reason_txt                         else "  — 取り消し済み"
                print(f"  {icon} [{it.get('id')}] "
                      f"{it.get('description', '')}{why}")
        else:
            print("Usage: beacon target work-item <add|done|cancel|list> ...",
                  file=sys.stderr)
            sys.exit(1)
    except _te.TargetEngineError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def cmd_target_evidence():
    action = os.environ.get("BEACON_EV_ACTION", "").strip()
    kind = os.environ.get("BEACON_TARGET_CLASS", "").strip()
    target_id = os.environ.get("BEACON_TARGET_ID", "").strip()
    summary = os.environ.get("BEACON_EV_SUMMARY", "").strip()
    linked_id = os.environ.get("BEACON_EV_FOR", "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not target_id:
        print("Usage: beacon target evidence <add|list> --class <kind> "
              "<target-id> [--summary <text>] [--for <work-item-id>] [--json]",
              file=sys.stderr)
        sys.exit(1)
    data = load_project()
    desc = _resolve_descriptor(data, kind)
    try:
        if action in ("", "add"):
            ev = _te.add_evidence(data, desc, target_id, summary=summary,
                                  linked_id=linked_id,
                                  fields=_parse_field_pairs(),
                                  actor=_actor_str())
            save_project(data, op={"op": "target_evidence_add", "kind": kind,
                                   "target_id": target_id,
                                   "evidence_id": ev["id"]})
            link = f" → {linked_id}" if linked_id else ""
            print(f"Evidence 追加: [{ev['id']}]{link}")
            _print_child_fields(_td.evidence_fields(desc), ev)
        elif action == "list":
            rec = _te.find_target(data, desc, target_id)
            if rec is None:
                print(f"Error: target が見つかりません: {target_id}",
                      file=sys.stderr)
                sys.exit(1)
            evs = _te.list_evidence(rec)
            if json_mode:
                print(json.dumps(evs, ensure_ascii=False))
                return
            if not evs:
                print(f"({target_id} に Evidence はまだありません)")
                return
            for ev in evs:
                link = f" → {ev['linked_id']}" if ev.get("linked_id") else ""
                print(f"  [{ev.get('id')}] {ev.get('summary', '')}{link}")
        else:
            print("Usage: beacon target evidence <add|list> ...",
                  file=sys.stderr)
            sys.exit(1)
    except _te.TargetEngineError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def cmd_target_ball():
    kind = os.environ.get("BEACON_TARGET_CLASS", "").strip()
    target_id = os.environ.get("BEACON_TARGET_ID", "").strip()
    ball = os.environ.get("BEACON_BALL", "").strip()
    reason = os.environ.get("BEACON_REASON", "").strip()
    if not target_id or not ball:
        print("Usage: beacon target ball --class <kind> <target-id> "
              "<self|counterpart|none> [--reason <text>]", file=sys.stderr)
        sys.exit(1)
    data = load_project()
    desc = _resolve_descriptor(data, kind)
    try:
        rec = _te.set_ball(data, desc, target_id, ball, actor=_actor_str(),
                           reason=reason)
    except _te.TargetEngineError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    save_project(data, op={"op": "target_ball", "kind": kind,
                           "target_id": target_id})
    now = rec.get(_te.BALL_KEY) or "none"
    print(f"ball 更新: [{target_id}] → {now}")


def cmd_target_split():
    kind = os.environ.get("BEACON_TARGET_CLASS", "").strip()
    origin_id = os.environ.get("BEACON_TARGET_ID", "").strip()
    label = os.environ.get("BEACON_LABEL", "").strip()
    if not origin_id or not label:
        print("Usage: beacon target split --class <kind> <origin-id> "
              "--label <text> [--field key=value ...]", file=sys.stderr)
        sys.exit(1)
    data = load_project()
    desc = _resolve_descriptor(data, kind)
    try:
        rec = _te.split_target(data, desc, origin_id, label=label,
                               fields=_parse_field_pairs(),
                               actor=_actor_str())
    except _te.TargetEngineError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    save_project(data, op={"op": "target_split", "kind": desc.get("kind"),
                           "target_id": rec.get("id"), "origin": origin_id})
    print(f"切り出し: [{rec.get('id')}] {label}")
    print(f"  {origin_id} から切り出しました "
          f"({origin_id} のフェーズ・十分ライン・業務は変えていません)")
    for f in _td.base_fields(desc):
        key = (f.get("key") or "").strip()
        if key and key in rec:
            print(f"  {f.get('label') or key}: {rec[key]}")


def cmd_target_purge():
    kind = os.environ.get("BEACON_TARGET_CLASS", "").strip()
    target_id = os.environ.get("BEACON_TARGET_ID", "").strip()
    reason = os.environ.get("BEACON_REASON", "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not target_id:
        print("Usage: beacon target purge --class <kind> <target-id> "
              "--reason <text>", file=sys.stderr)
        sys.exit(1)
    if not reason:
        print("Error: purge には --reason が必須です "
              "(物理削除は後から理由を辿れる記録が残らないため、"
              "CORE doc data-immutability-principle が理由の明示を求めています)。",
              file=sys.stderr)
        print('  例: beacon target purge --class undertaking ut-1 '
              '--reason "president-28777a へ移設済み"', file=sys.stderr)
        sys.exit(1)

    data = load_project()
    desc = _resolve_descriptor(data, kind)
    try:
        removed = _te.purge_target(data, desc, target_id)
    except _te.TargetEngineError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    save_project(data, op={"op": "target_purge", "kind": desc.get("kind"),
                           "target_id": target_id, "reason": reason})

    work_items = len(_te.list_work_items(removed))
    evidence = len(_te.list_evidence(removed))
    if json_mode:
        print(json.dumps({"id": target_id, "kind": desc.get("kind"),
                          "purged": True, "work_items": work_items,
                          "evidence": evidence, "reason": reason},
                         ensure_ascii=False))
        return
    print(f"物理削除: [{target_id}] {work_model.target_label(removed)} "
          f"(class={desc.get('kind')})")
    print(f"  一緒に消えたもの: 業務 {work_items} 件 / 証跡 {evidence} 件")
    print(f"  理由: {reason}")


def _parse_spec_lines(env_key: str) -> list:
    return [ln.strip() for ln in os.environ.get(env_key, "").split("\n")
            if ln.strip()]


def _field_from_spec(raw: str, *, required: bool) -> dict:
    parts = raw.split(":")
    key = parts[0].strip()
    if not key:
        print(f"Error: field 指定に key がありません: {raw!r} "
              "(key:label:type 形式)", file=sys.stderr)
        sys.exit(1)
    if "=" in key or any(c.isspace() for c in key):
        print(f"Error: field の key '{key}' が不正です: {raw!r} は "
              "key:label:type 形式です (key=value は target create/advance 用)",
              file=sys.stderr)
        sys.exit(1)
    field = {"key": key, "label": (parts[1].strip() if len(parts) > 1 else key)}
    ftype = parts[2].strip() if len(parts) > 2 and parts[2].strip() else "string"
    field["type"] = ftype
    if len(parts) > 3 and parts[3].strip():
        choices = [c.strip() for c in parts[3].split("|") if c.strip()]
        if len(choices) < 2:
            print(f"Error: choices は '|' 区切りで 2 つ以上必要です: {raw!r} "
                  f"(key:label:type:選択肢1|選択肢2 形式)", file=sys.stderr)
            sys.exit(1)
        field["choices"] = choices
    if required:
        field["required"] = True
    return field


def _phase_from_spec(raw: str, *, terminal: bool) -> dict:
    parts = raw.split(":")
    key = parts[0].strip()
    if not key:
        print(f"Error: phase 指定に key がありません: {raw!r} (key:label 形式)",
              file=sys.stderr)
        sys.exit(1)
    phase = {"key": key, "label": (parts[1].strip() if len(parts) > 1 else key)}
    if terminal:
        phase["terminal"] = True
    return phase


def cmd_target_class_add():
    data = load_project()
    if os.environ.get("BEACON_TC_STDIN", "") == "1":
        conflicting = [n for n, e in (
            ("--kind", "BEACON_TC_KIND"), ("--label", "BEACON_TC_LABEL"),
            ("--type", "BEACON_TC_TYPE"), ("--id-prefix", "BEACON_TC_ID_PREFIX"),
            ("--collection", "BEACON_TC_COLLECTION"),
            ("--field", "BEACON_TC_FIELDS"),
            ("--required-field", "BEACON_TC_REQUIRED_FIELDS"),
            ("--phase", "BEACON_TC_PHASES"),
            ("--terminal-phase", "BEACON_TC_TERMINAL_PHASES"),
            ("--work-item-field", "BEACON_TC_WI_FIELDS"),
            ("--required-work-item-field", "BEACON_TC_REQUIRED_WI_FIELDS"),
            ("--evidence-field", "BEACON_TC_EV_FIELDS"),
            ("--required-evidence-field", "BEACON_TC_REQUIRED_EV_FIELDS"))
            if os.environ.get(e, "").strip()]
        if conflicting:
            print(f"Error: --stdin 使用時は他の記述子フラグを指定できません "
                  f"(競合: {', '.join(conflicting)})", file=sys.stderr)
            sys.exit(1)
        raw = sys.stdin.read()
        try:
            desc = json.loads(raw)
        except json.JSONDecodeError as e:
            print(f"Error: --stdin の JSON を解釈できません: {e}", file=sys.stderr)
            sys.exit(1)
        if not isinstance(desc, dict):
            print("Error: --stdin の JSON は 1 つの記述子オブジェクトである必要が"
                  "あります", file=sys.stderr)
            sys.exit(1)
        _prof_override = os.environ.get("BEACON_TC_PROFESSION", "").strip()
        if _prof_override:
            desc["profession"] = _prof_override
    else:
        kind = os.environ.get("BEACON_TC_KIND", "").strip()
        label = os.environ.get("BEACON_TC_LABEL", "").strip()
        profession = os.environ.get("BEACON_TC_PROFESSION", "").strip() \
            or (data.get("profession") or "").strip()
        dtype = os.environ.get("BEACON_TC_TYPE", "").strip()
        id_prefix = os.environ.get("BEACON_TC_ID_PREFIX", "").strip()
        collection = os.environ.get("BEACON_TC_COLLECTION", "").strip()
        missing = [n for n, v in (("--kind", kind), ("--label", label),
                                  ("--type", dtype), ("--id-prefix", id_prefix),
                                  ("--collection", collection)) if not v]
        if missing:
            print(f"Usage: beacon target-class add --kind <k> --label <l> "
                  f"--type <single-shot|persistent> --id-prefix <pfx-> "
                  f"--collection <coll> [--profession <p>] ...\n"
                  f"  (--profession 省略時はプロジェクトの profession を継承)\n"
                  f"  未指定: {', '.join(missing)}", file=sys.stderr)
            sys.exit(1)
        fields = [_field_from_spec(s, required=False)
                  for s in _parse_spec_lines("BEACON_TC_FIELDS")]
        fields += [_field_from_spec(s, required=True)
                   for s in _parse_spec_lines("BEACON_TC_REQUIRED_FIELDS")]
        wi_fields = [_field_from_spec(s, required=False)
                     for s in _parse_spec_lines("BEACON_TC_WI_FIELDS")]
        wi_fields += [_field_from_spec(s, required=True)
                      for s in _parse_spec_lines("BEACON_TC_REQUIRED_WI_FIELDS")]
        ev_fields = [_field_from_spec(s, required=False)
                     for s in _parse_spec_lines("BEACON_TC_EV_FIELDS")]
        ev_fields += [_field_from_spec(s, required=True)
                      for s in _parse_spec_lines("BEACON_TC_REQUIRED_EV_FIELDS")]
        phases = [_phase_from_spec(s, terminal=False)
                  for s in _parse_spec_lines("BEACON_TC_PHASES")]
        phases += [_phase_from_spec(s, terminal=True)
                   for s in _parse_spec_lines("BEACON_TC_TERMINAL_PHASES")]
        desc = _td.build_descriptor(
            kind=kind, label=label, profession=profession, dtype=dtype,
            id_prefix=id_prefix, collection=collection, fields=fields,
            phases=phases, work_item_fields=wi_fields,
            evidence_fields=ev_fields)
    problems = _td.append_descriptor(data, desc)
    if problems:
        print("Error: 記述子を登録できません:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        sys.exit(1)
    save_project(data, op={"op": "target_class_add",
                           "kind": desc.get("kind")})
    print(f"target-class 登録: [{desc.get('kind')}] {desc.get('label')} "
          f"(profession={desc.get('profession') or '(なし: 職種中立=どの職種でも利用可)'}, "
          f"type={desc.get('type')})")
    print(f"  次: beacon target create --class {desc.get('kind')} "
          f"--label <名前>")


def _phase_field_from_spec(raw: str, *, required: bool) -> tuple:
    parts = (raw or "").split(":")
    if len(parts) < 2 or not parts[0].strip() or not parts[1].strip():
        print(f"Error: phase field 指定は phase:key:label:type 形式です "
              f"(受領: {raw!r})", file=sys.stderr)
        sys.exit(1)
    phase_key = parts[0].strip()
    return phase_key, _field_from_spec(":".join(parts[1:]), required=required)


_UPDATE_ARM_SOURCES = (
    ("BEACON_TC_FIELDS", _td.FIELD_ARM_BASE, False, "--field"),
    ("BEACON_TC_REQUIRED_FIELDS", _td.FIELD_ARM_BASE, True, "--required-field"),
    ("BEACON_TC_WI_FIELDS", _td.FIELD_ARM_WORK_ITEM, False,
     "--work-item-field"),
    ("BEACON_TC_REQUIRED_WI_FIELDS", _td.FIELD_ARM_WORK_ITEM, True,
     "--required-work-item-field"),
    ("BEACON_TC_EV_FIELDS", _td.FIELD_ARM_EVIDENCE, False, "--evidence-field"),
    ("BEACON_TC_REQUIRED_EV_FIELDS", _td.FIELD_ARM_EVIDENCE, True,
     "--required-evidence-field"),
)


def cmd_target_class_update():
    data = load_project()
    kind = os.environ.get("BEACON_TC_KIND", "").strip()
    if not kind:
        print("Usage: beacon target-class update --kind <k> "
              "[--field key:label:type ...] ...", file=sys.stderr)
        sys.exit(1)

    for flag, env in (("--remove-field", "BEACON_TC_REMOVE_FIELDS"),
                      ("--rename-field", "BEACON_TC_RENAME_FIELDS")):
        if os.environ.get(env, "").strip():
            print(f"Error: {flag} は提供していません。宣言済み field の削除・改名は、"
                  f"既にその field に書き込まれた値を行き先のない状態にする "
                  f"(= 編集の姿をしたデータ消失) ためです。\n"
                  f"  代わりに: 新しい field を足して以後はそちらを使い、"
                  f"古い field は読み取り専用として残してください。",
                  file=sys.stderr)
            sys.exit(1)

    desc = _td.get_descriptor(data, kind)
    if desc is None:
        declared = ", ".join(_td.descriptor_kinds(data)) or "なし"
        print(f"Error: target-class '{kind}' は宣言されていません "
              f"(宣言済: {declared})\n"
              f"  新規に作るなら beacon target-class add", file=sys.stderr)
        sys.exit(1)

    pending: list = []
    for env, arm, required, _flag in _UPDATE_ARM_SOURCES:
        for spec in _parse_spec_lines(env):
            pending.append((arm, "", _field_from_spec(spec, required=required)))
    for spec in _parse_spec_lines("BEACON_TC_PHASE_FIELDS"):
        pkey, field = _phase_field_from_spec(spec, required=False)
        pending.append((_td.FIELD_ARM_PHASE, pkey, field))
    for spec in _parse_spec_lines("BEACON_TC_REQUIRED_PHASE_FIELDS"):
        pkey, field = _phase_field_from_spec(spec, required=True)
        pending.append((_td.FIELD_ARM_PHASE, pkey, field))

    budget_spec = os.environ.get("BEACON_TC_BUDGET_TRACKING", "").strip()
    budget_cfg = None
    if budget_spec:
        segs = [x.strip() for x in budget_spec.split(":")]
        if len(segs) != 3 or not any(segs):
            print("Error: --budget-tracking は "
                  "<target予算field>:<業務予算field>:<証跡消費field> 形式です "
                  f"(受領: {budget_spec!r})", file=sys.stderr)
            sys.exit(1)
        budget_cfg = {"target_budget_field": segs[0],
                      "work_item_budget_field": segs[1],
                      "evidence_spend_field": segs[2]}

    stall_spec = os.environ.get("BEACON_TC_STALL_SIGNAL", "").strip()
    stall_cfg = None
    if stall_spec:
        segs = [x.strip() for x in stall_spec.split(":")]
        if len(segs) != 3 or not segs[0] or not segs[1]:
            print("Error: --stall-signal は <証跡field>:<値>:<連続回数> 形式です "
                  f"(受領: {stall_spec!r})", file=sys.stderr)
            sys.exit(1)
        try:
            threshold = int(segs[2])
        except ValueError:
            print(f"Error: --stall-signal の連続回数が数値ではありません: "
                  f"{segs[2]!r}", file=sys.stderr)
            sys.exit(1)
        if threshold < 1:
            print("Error: --stall-signal の連続回数は 1 以上です",
                  file=sys.stderr)
            sys.exit(1)
        stall_cfg = {"evidence_field": segs[0], "value": segs[1],
                     "threshold": threshold}

    check_spec = os.environ.get("BEACON_TC_COMPLETION_CHECK", "").strip()
    check_cfg = None
    if check_spec:
        segs = [x.strip() for x in check_spec.split(":")]
        if len(segs) > 2 or not segs[0]:
            print("Error: --completion-check は "
                  "<照合結果field>[:<満たしたと見なす値>[,<値>...]] 形式です "
                  f"(受領: {check_spec!r})", file=sys.stderr)
            sys.exit(1)
        met = [x.strip() for x in (segs[1] if len(segs) == 2 else "").split(",")
               if x.strip()]
        check_cfg = {"verdict_field": segs[0], "met_values": met}

    prof_new = os.environ.get("BEACON_TC_PROFESSION", "").strip().lower()

    if (not pending and budget_cfg is None and stall_cfg is None
            and check_cfg is None and not prof_new):
        print(f"Error: 追加する field がひとつも指定されていません "
              f"(--field / --phase-field / --work-item-field / "
              f"--evidence-field / --budget-tracking / "
              f"--stall-signal / --completion-check / --profession ...)",
              file=sys.stderr)
        sys.exit(1)

    import copy
    trial = copy.deepcopy(desc)
    for arm, pkey, field in pending:
        problems = _td.add_field(trial, field, arm=arm, phase_key=pkey)
        if problems:
            print("Error: 記述子を更新できません:", file=sys.stderr)
            for pb in problems:
                print(f"  - {pb}", file=sys.stderr)
            sys.exit(1)

    if budget_cfg is not None:
        known = {(f.get("key") or "").strip() for f in _td.base_fields(trial)}
        for ph in (trial.get("phases") or []):
            if isinstance(ph, dict):
                known |= {(f.get("key") or "").strip()
                          for f in (ph.get("fields") or [])
                          if isinstance(f, dict)}
        wi_known = {(f.get("key") or "").strip()
                    for f in _td.work_item_fields(trial)}
        ev_known = {(f.get("key") or "").strip()
                    for f in _td.evidence_fields(trial)}
        for label_, value, pool in (
                ("target予算", budget_cfg["target_budget_field"], known),
                ("業務予算", budget_cfg["work_item_budget_field"], wi_known),
                ("証跡消費", budget_cfg["evidence_spend_field"], ev_known)):
            if value and value not in pool:
                print(f"Error: --budget-tracking の {label_} field '{value}' は "
                      f"このクラスに宣言されていません "
                      f"(宣言済: {', '.join(sorted(x for x in pool if x)) or 'なし'})",
                      file=sys.stderr)
                sys.exit(1)
        trial["budget_tracking"] = budget_cfg

    if stall_cfg is not None:
        ev_known = {(f.get("key") or "").strip()
                    for f in _td.evidence_fields(trial)}
        field = stall_cfg["evidence_field"]
        if field not in ev_known:
            print(f"Error: --stall-signal の証跡 field '{field}' は "
                  f"このクラスに宣言されていません "
                  f"(宣言済: {', '.join(sorted(x for x in ev_known if x)) or 'なし'})",
                  file=sys.stderr)
            sys.exit(1)
        declared = next((f for f in _td.evidence_fields(trial)
                         if (f.get("key") or "").strip() == field), {})
        allowed = _td.field_choices(declared)
        if allowed and stall_cfg["value"] not in allowed:
            print(f"Error: --stall-signal の値 '{stall_cfg['value']}' は "
                  f"field '{field}' の選択肢にありません "
                  f"(選択肢: {' / '.join(allowed)})", file=sys.stderr)
            sys.exit(1)
        trial["stall_signal"] = stall_cfg

    if check_cfg is not None:
        trial["completion_check"] = check_cfg
        problems = _td.validate_completion_check(trial, kind)
        if problems:
            print("Error: --completion-check を設定できません:", file=sys.stderr)
            for pb in problems:
                print(f"  - {pb}", file=sys.stderr)
            _terms = _td.terminal_phase_keys(trial)
            if _terms:
                _where = _terms[0] if len(_terms) == 1 else f"<{' | '.join(_terms)} のどれか>"
                print(f"  照合結果 field を足すには: beacon target-class update "
                      f"--kind {kind} --required-phase-field "
                      f"{_where}:{check_cfg['verdict_field']}:照合結果:text",
                      file=sys.stderr)
            sys.exit(1)

    if prof_new:
        trial["profession"] = prof_new

    desc.clear()
    desc.update(trial)
    save_project(data, op={"op": "target_class_update", "kind": kind})

    print(f"target-class 更新: [{kind}] {desc.get('label')}")
    for arm, pkey, field in pending:
        where = f"phase '{pkey}'" if pkey else {
            _td.FIELD_ARM_BASE: "基本",
            _td.FIELD_ARM_WORK_ITEM: "業務 (work-item)",
            _td.FIELD_ARM_EVIDENCE: "証跡 (evidence)",
        }.get(arm, arm)
        mark = " [必須]" if field.get("required") else ""
        print(f"  + {where}: {field['key']} "
              f"({field.get('label') or field['key']}){mark}")
        if not field.get("required"):
            continue
        arm_for_count = (_td.FIELD_ARM_BASE if arm == _td.FIELD_ARM_PHASE
                         else arm)
        missing = _td.records_missing_field(data, desc, field["key"],
                                            arm=arm_for_count)
        if missing:
            print(f"    ※ 既存 {missing} 件はこの field を持ちません。"
                  f"遡って無効にはしません (必須は今後の書き込みにのみ適用)")
    if prof_new:
        print(f"  + profession (出自): {prof_new} に更新 "
              f"(出自の記録を更新。列挙・可視性は採用集合が決めるため不変)")
    if stall_cfg is not None:
        print(f"  + 打ち切りシグナル: 証跡 {stall_cfg['evidence_field']} が "
              f"「{stall_cfg['value']}」{stall_cfg['threshold']} 回連続で発火")
    if check_cfg is not None:
        _met = ' / '.join(check_cfg["met_values"]) or "(順位づけなし)"
        print(f"  + 完了時の照合: field {check_cfg['verdict_field']} が未記録の"
              f"うちは終わらせられません (「満たした」と見なす値: {_met})")
    if budget_cfg is not None:
        print(f"  + 時間予算の追跡: target={budget_cfg['target_budget_field'] or '-'} "
              f"/ 業務={budget_cfg['work_item_budget_field'] or '-'} "
              f"/ 証跡={budget_cfg['evidence_spend_field'] or '-'}")


def cmd_target_class_list():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    data = load_project()
    descriptors = _td.load_descriptors(data)
    problems_by_kind = _td.validate_target_classes(data)
    if json_mode:
        print(json.dumps({"descriptors": descriptors,
                          "problems": problems_by_kind}, ensure_ascii=False))
        return
    if not descriptors:
        print("(このプロジェクトは target-class を宣言していません — "
              "beacon target-class add で追加できます)")
        return
    for desc in descriptors:
        if not isinstance(desc, dict):
            continue
        kind = (desc.get("kind") or "?").strip() or "?"
        phases = _td.phase_keys(desc)
        ph = f" phases: {' → '.join(phases)}" if phases else " (phase なし)"
        problems = problems_by_kind.get(kind)
        flag = " ⚠ 要修正" if problems else ""
        print(f"  [{kind}] {desc.get('label', '')} "
              f"(profession={desc.get('profession', '')}, "
              f"type={desc.get('type', '')}){ph}{flag}")
        for p in (problems or []):
            print(f"      - {p}")


def cmd_target_class_adopt():
    data = load_project()
    kind = os.environ.get("BEACON_TC_KIND", "").strip()
    backfill = os.environ.get("BEACON_TC_PROFESSION_DEFAULTS", "") == "1"
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if kind and backfill:
        print("Error: adopt は <kind> と --profession-defaults を同時に指定できません "
              "(どちらか一方: 1 クラスを採用するなら <kind>、職種既定をまとめて補充するなら "
              "--profession-defaults)", file=sys.stderr)
        sys.exit(1)

    profession = occupation.resolve_profession(data)
    current = _td.load_adopted_kinds(data)
    if current is None:
        current = _td.profession_adopted_kinds(profession)

    added: list = []
    if backfill:
        for k in _td.profession_adopted_kinds(profession):
            if k not in current:
                current.append(k)
                added.append(k)
    else:
        if not kind:
            print("Error: adopt する target-class の kind を指定してください "
                  "(例: beacon target-class adopt milestone)", file=sys.stderr)
            sys.exit(1)
        catalog = _td.builtin_descriptor_catalog()
        declared = {(d.get("kind") or "").strip()
                    for d in _td.load_descriptors(data) if isinstance(d, dict)}
        if kind not in catalog:
            if kind in declared:
                if json_mode:
                    print(json.dumps({"added": [], "adopted": current},
                                     ensure_ascii=False))
                else:
                    print(f"'{kind}' は既にデータ定義クラスとして所有しています "
                          f"(採用不要 — adopt は built-in クラス専用です)。")
                return
            valid = ", ".join(sorted(catalog))
            print(f"Error: '{kind}' は採用できる target-class ではありません。"
                  f"採用できる built-in: {valid} "
                  f"(独自のデータ定義クラスは beacon target-class add で宣言します)",
                  file=sys.stderr)
            sys.exit(1)
        if kind not in current:
            current.append(kind)
            added.append(kind)

    if kind and not added and not backfill:
        if json_mode:
            print(json.dumps({"added": [], "adopted": current}, ensure_ascii=False))
        else:
            print(f"'{kind}' はこのプロジェクトで既に採用済みです。")
        return

    data[_td.ADOPTED_TARGET_CLASSES_KEY] = current
    save_project(data, op={"op": "target_class_adopt", "kinds": added})
    if json_mode:
        print(json.dumps({"added": added, "adopted": current}, ensure_ascii=False))
        return
    if added:
        print(f"採用しました: {', '.join(added)}")
        print(f"  現在の採用 target-class: {', '.join(current)}")
    else:
        print("変更なし (指定のクラスは既にすべて採用済みです)。")


def _spec_exists_for_descriptor_target(target_id: str) -> bool:
    from commands_shared import _spec_doc_for_target as _scan
    return _scan(target_id, "descriptor") is not None


def _ai_session_attainment_approve_ban_active() -> bool:
    if os.environ.get("BEACON_TARGET_APPROVE_USER_OVERRIDE", "") == "1":
        return False
    return not _session_kind_is_human()


def format_approval_gate_notice(gate: dict) -> list:
    signal = str((gate or {}).get("signal") or "")
    kind = str((gate or {}).get("session_kind") or "")
    if signal == "ai-session-unguarded":
        return ["  ⚠ セッション種別の guard をすり抜けて承認されました "
                "— AI セッションの自己承認の可能性が高く、この遷移は監査対象です。"]
    if signal == "user-override" and kind != "human":
        return ["  ℹ 人間の明示的 opt-in の経路 "
                "(BEACON_TARGET_APPROVE_USER_OVERRIDE=1) で承認されました。"
                "このセッションは種別を宣言していないため、**打ったのが人間か AI かは"
                "記録から断定できません** — 記録には signal と session_kind が"
                "そのまま残ります。"]
    if signal == "human-session-unverified":
        return ["  ℹ 人間のセッションと申告されて承認されましたが、端末からの操作では"
                "ないため (stdin_tty=false)、**打ったのが人間か、環境変数を立てた AI "
                "かは記録から断定できません** — 記録には signal=human-session-"
                "unverified として残ります。"]
    return []


def _approval_gate_record() -> dict:
    override = os.environ.get("BEACON_TARGET_APPROVE_USER_OVERRIDE", "") == "1"
    _prov = None
    if override:
        signal = "user-override"
    elif _session_kind_is_human():
        _prov = human_claim_provenance()
        signal = _prov["signal"]
    else:
        signal = "ai-session-unguarded"
    return {
        "signal": signal,
        "session_kind": (os.environ.get("BEACON_SESSION_KIND", "") or "").strip() or "unset",
        **({k: v for k, v in _prov.items() if k != "signal"} if _prov else {}),
        "evidence_source": (os.environ.get("BEACON_EVIDENCE_SOURCE", "") or "").strip(),
    }
