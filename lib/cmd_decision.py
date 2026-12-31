#!/usr/bin/env python3
import json
import os
import sys
import decision_ref as _ref
import idempotency as _idem

from commands_shared import _is_cloud_mode, _get_api_client

from decision_vocab import DECIDED_BY as _DECIDED_BY
from decision_vocab import KNOWN_DECISION_KINDS as _KNOWN_KINDS
from decision_vocab import (RETIRED_DECISION_KINDS as _RETIRED_KINDS,
                            explain_retired_decision_kind as _explain_retired)


def _split_evidence(raw: str) -> list:
    if not raw:
        return []
    return [line.strip() for line in raw.splitlines() if line.strip()]


def _parse_limit(raw: str) -> int:
    if not raw:
        return 100
    try:
        value = int(raw)
    except ValueError:
        print(f"Error: --limit must be an integer (got {raw!r})", file=sys.stderr)
        sys.exit(1)
    if value < 1:
        print(f"Error: --limit must be a positive integer (got {value})",
              file=sys.stderr)
        sys.exit(1)
    return value


def _project_root() -> str:
    from commands_shared import get_project_file
    return os.path.dirname(os.path.dirname(os.path.abspath(get_project_file())))


def _files(raw: str, resolve) -> list:
    try:
        return [resolve(f, _project_root())
                for f in _split_evidence(raw)]
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


def _the_one(client, project_id: str, wanted: str) -> dict:
    rows = (_ref.find(_ref.fetch(client, project_id, kind=_ref.IMPLEMENTATION_REASON), wanted)
            or _ref.find(_ref.fetch(client, project_id), wanted))
    if len(rows) != 1:
        raise ValueError(f"{wanted} に当たる決定が {len(rows)} 件あります。"
                         + (" ID を長くしてください: " + ", ".join(r["decision_id"] for r in rows) if rows else ""))
    return rows[0]


def cmd_decision_show():
    wanted = os.environ.get("BEACON_DECISION_REF", "").strip()
    if not wanted:
        print("Usage: beacon decision show <dec-xxxxxxxx> [--json]", file=sys.stderr)
        sys.exit(1)
    if not _is_cloud_mode():
        print("Error: 決定ログは cloud プロジェクトにしかありません", file=sys.stderr)
        sys.exit(1)
    try:
        client, config = _get_api_client()
        project_id = config["project_id"]
        row = _the_one(client, project_id, wanted)
        newer = _ref.replacement_of(_ref.fetch(client, project_id, kind=_ref.IMPLEMENTATION_REASON),
                                    row["decision_id"])
    except Exception as exc:
        print(f"Error: 決定を読めませんでした: {exc}", file=sys.stderr)
        sys.exit(1)
    if os.environ.get("BEACON_JSON", "") == "1":
        print(json.dumps({**row, "superseded_by": newer["decision_id"] if newer else None}, ensure_ascii=False))
        return
    if newer:
        print(f"⚠ この理由は {_ref.short_ref(newer['decision_id'])} に置き換えられています。")
    print(_ref.describe(row))
    print(f"    根拠: {', '.join(row.get('evidence') or [])}")
    print(f"    記録: {row.get('created_at', '')} / {row.get('decided_by') or '?'} / {row['decision_id']}")


def cmd_decision_record():
    files = _files(os.environ.get("BEACON_DECISION_FILE", ""), _ref.existing_file)
    supersedes = os.environ.get("BEACON_DECISION_SUPERSEDES", "").strip()
    kind = (os.environ.get("BEACON_DECISION_KIND", "").strip()
            or (_ref.IMPLEMENTATION_REASON if files else "log-backstop"))
    what = os.environ.get("BEACON_DECISION_WHAT", "").strip()
    rationale = os.environ.get("BEACON_DECISION_RATIONALE", "").strip()
    from commands_shared import decided_by_for_review
    explicit_decided_by = os.environ.get("BEACON_DECISION_DECIDED_BY", "").strip()
    decided_by = explicit_decided_by or decided_by_for_review()
    evidence = ([_ref.FILE_TAG + f for f in files]
                + _split_evidence(os.environ.get("BEACON_DECISION_EVIDENCE", "")))
    related_task = os.environ.get("BEACON_DECISION_RELATED_TASK", "").strip()
    related_target = os.environ.get("BEACON_DECISION_RELATED_TARGET", "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not what:
        print("Error: --what (the decision made) is required", file=sys.stderr)
        sys.exit(1)
    if related_target:
        import decision_derive as _dd_check
        if not _dd_check.is_known_target_id(related_target):
            import work_model as _wm_check
            print(f"Error: --related-target {related_target!r} は対象 id に見えません "
                  f"(対象 id は {', '.join(_wm_check.known_target_prefixes())} "
                  f"のいずれかで始まります。例: ms-166 / opp-3)。"
                  f"タスクに紐づけたいなら --related-task を使ってください",
                  file=sys.stderr)
            sys.exit(1)
    if kind == _ref.IMPLEMENTATION_REASON and not (files and rationale):
        print("Error: 実装の理由 (implementation-reason) には、対象のファイル (--file) と "
              "理由 (--rationale) が要ります。", file=sys.stderr)
        sys.exit(1)
    if (files or supersedes) and kind != _ref.IMPLEMENTATION_REASON:
        print("Error: --file と --supersedes は、実装の理由 (implementation-reason) にだけ使えます。"
              f"--kind {kind} を外してください。", file=sys.stderr)
        sys.exit(1)
    if decided_by not in _DECIDED_BY:
        print(f"Error: --decided-by must be one of {sorted(_DECIDED_BY)}",
              file=sys.stderr)
        sys.exit(1)
    if not evidence:
        print("Error: --evidence is required (a first-class decision must link "
              "its grounds; give a commit hash / file:line / url)", file=sys.stderr)
        sys.exit(1)

    if not _is_cloud_mode():
        if files:
            print("Error: 決定ログは cloud プロジェクトにしかないので、理由を記録できませんでした。"
                  "この理由を書いたコメントなどは、まだ消さないでください。", file=sys.stderr)
            sys.exit(1)
        print("decision stream は cloud プロジェクトのみ (local mode では記録しません)")
        return

    payload = {
        "kind": kind,
        "decision": what,
        "decided_by": decided_by,
        "evidence": evidence,
    }
    if rationale:
        payload["rationale"] = rationale
    related = {}
    if related_task:
        related["task_id"] = related_task
    import decision_derive as _dd
    derived_target = _dd.resolve_target_from_text(what, rationale)
    task_parent_target, _task_lookup_error = _work_item_parent_target(
        related_task, skip=bool(related_target))
    resolved_target = related_target or task_parent_target or derived_target
    if resolved_target:
        related["target_id"] = resolved_target
    if related:
        payload["related"] = related

    try:
        client, config = _get_api_client()
        project_id = config.get("project_id", "")
        if not project_id:
            print("Error: no project_id in cloud.json", file=sys.stderr)
            sys.exit(1)
        if supersedes:
            payload["evidence"].append(_ref.SUPERSEDES_TAG + _the_one(client, project_id, supersedes)["decision_id"])
        result = client.record_decision(project_id, payload)
        _ref.forget_cache(_project_root())
    except SystemExit:
        raise
    except Exception as exc:
        import cloud_write_guard as _cwg
        if isinstance(exc, _cwg.ProdWriteBlocked):
            print(f"Refused: {exc}", file=sys.stderr)
            print("Hint: これは失敗ではなくガードです。テストから本番の判断記録に"
                  "書こうとしています (追記専用なので消せません)。テストを隔離する"
                  "か、本当に本番へ書くなら抜け道を明示してください。",
                  file=sys.stderr)
            sys.exit(1)
        print(f"Error: failed to record decision: {exc}", file=sys.stderr)
        sys.exit(1)

    _attr_source = "明示指定" if explicit_decided_by else "session 種別から導出"
    _target_source = ("明示指定" if related_target
                      else "作業項目の親から解決" if task_parent_target
                      else "本文から解決" if derived_target else "")
    _ambiguous = ([] if resolved_target
                  else [t for t in _dd.target_ids_in_text(what, rationale)])
    if json_mode:
        out = dict(result) if isinstance(result, dict) else {"result": result}
        out["short_ref"] = _ref.short_ref(out.get("decision_id") or "")
        out["decided_by"] = decided_by
        out["decided_by_source"] = "explicit" if explicit_decided_by else "session-kind"
        out["kind_retired"] = bool(_explain_retired(kind))
        out["kind_retired_explanation"] = _explain_retired(kind)
        out["target_id"] = resolved_target or None
        out["target_id_source"] = ("explicit" if related_target
                                   else "related-task-parent" if task_parent_target
                                   else "text" if derived_target else None)
        if _task_lookup_error:
            out["related_task_lookup_error"] = _task_lookup_error
        if len(_ambiguous) > 1:
            out["target_candidates"] = _ambiguous
        print(json.dumps(out, ensure_ascii=False))
    else:
        did = result.get("decision_id", "?") if isinstance(result, dict) else "?"
        if _idem.was_no_op(result):
            print(f"Decision already recorded [{did}]: {kind} — {what[:60]}")
            print("  この target の同じ判定は既に記録済みのため、追記しませんでした "
                  "(完遂の記録は 1 度だけ残ります)")
        else:
            print(f"Decision recorded [{did}]: {kind} — {what[:60]}")
            if files:
                print(f"  ファイル: {', '.join(files)}")
                print(f"  短い ID: {_ref.short_ref(did)}  (テスト名に入れるとき: {_ref.test_name(did)}…)")
        print(f"  帰属: {decided_by} ({_attr_source})")
        if _explain_retired(kind):
            print(f"  ⚠ 種別 '{kind}' は引退しています — {_explain_retired(kind)} "
                  f"新しい判断をこの種別に積むと、産出者の無い種別に記録が増えます。")
        if resolved_target:
            print(f"  対象: {resolved_target} ({_target_source})")
        if _task_lookup_error:
            print(f"  ⚠ 作業項目の親を解けませんでした ({_task_lookup_error}) — "
                  f"対象は本文からの導出になっています")
        elif len(_ambiguous) > 1:
            print(f"  ⚠ 対象を解決できません — 本文に {', '.join(_ambiguous)} が在り"
                  f"どれの判断か決められません (取り違えを避けて空のまま記録しました)。"
                  f"--related-target <id> で直接指定できます")


def _work_item_parent_target(related_task: str, *, skip: bool = False):
    if skip or not (related_task or "").strip():
        return "", ""
    try:
        from commands_shared import load_project
        import decision_derive as _dd
        data = load_project()
    except Exception as exc:
        return "", f"{type(exc).__name__}: {exc}"
    resolved = _dd.resolve_target_from_work_item(data, related_task)
    if resolved:
        return resolved, ""
    if _dd.work_item_id_exists(data, related_task):
        return "", (f"{related_task} は存在しますが作業項目 (task / 活動) では "
                    f"ありません — 作業項目の id を渡すか、対象を --related-target で "
                    f"明示してください")
    return "", f"{related_task} に一致する作業項目がありません"


def _recognized_decision_kinds() -> frozenset:
    from capability_ledger import (DECISION_CAPTURE_DERIVED_KINDS,
                                   DECISION_CAPTURE_ADHOC_KINDS)
    return frozenset(set(_KNOWN_KINDS)
                     | set(DECISION_CAPTURE_DERIVED_KINDS)
                     | set(DECISION_CAPTURE_ADHOC_KINDS)
                     | set(_RETIRED_KINDS))


def _format_recognized_kinds() -> str:
    out = []
    for k in sorted(_recognized_decision_kinds()):
        out.append(f"{k} (引退)" if k in _RETIRED_KINDS else k)
    return ", ".join(out)


def cmd_decision_list():
    kind = os.environ.get("BEACON_DECISION_KIND", "").strip()
    limit = _parse_limit(os.environ.get("BEACON_DECISION_LIMIT", "").strip())
    session = os.environ.get("BEACON_DECISION_SESSION", "").strip()
    target = os.environ.get("BEACON_DECISION_TARGET", "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    files = _files(os.environ.get("BEACON_DECISION_FILE", ""), _ref.normalize_path)
    wanted = limit
    if files:
        kind = kind or _ref.IMPLEMENTATION_REASON
        limit = max(limit, _ref.READ_LIMIT)

    if not _is_cloud_mode():
        filtered = bool(session or target or files)
        if json_mode:
            out = {"decisions": [], "count": 0}
            if filtered:
                out["filter_applied"] = False
            print(json.dumps(out, ensure_ascii=False))
        else:
            msg = "decision stream は cloud プロジェクトのみ (local mode では記録なし)"
            if filtered:
                msg += " — --session / --target フィルタは適用されていません"
            print(msg)
        return

    try:
        client, config = _get_api_client()
        project_id = config.get("project_id", "")
        if not project_id:
            print("Error: no project_id in cloud.json", file=sys.stderr)
            sys.exit(1)
        result = client.list_decisions(project_id, kind=kind, limit=limit,
                                        session=session, target=target)
    except SystemExit:
        raise
    except Exception as exc:
        print(f"Error: failed to list decisions: {exc}", file=sys.stderr)
        sys.exit(1)

    rows = result.get("decisions", []) if isinstance(result, dict) else []
    if files:
        rows = [r for r in rows if any(r in _ref.for_file(rows, f) for f in files)][-wanted:]
        result = {**result, "decisions": rows, "count": len(rows)}
    _known = _recognized_decision_kinds() if kind else frozenset()
    _in_vocab = (kind in _known) if kind else None
    _suspect = bool(kind) and not _in_vocab and not rows
    _retired = _explain_retired(kind) if kind else ""
    if json_mode:
        out = dict(result) if isinstance(result, dict) else {"result": result}
        if kind:
            out["kind_filter"] = kind
            out["kind_in_known_vocabulary"] = _in_vocab
            out["kind_filter_suspect"] = _suspect
            out["kind_retired"] = bool(_retired)
            out["kind_retired_explanation"] = _retired
            out["recognized_kinds"] = sorted(_known)
            out["retired_kinds"] = sorted(set(_RETIRED_KINDS) & set(_known))
        print(json.dumps(out, ensure_ascii=False))
        return
    _ex = result.get("excluded_kinds") or [] if isinstance(result, dict) else []
    _ex_note = (f"  (既定では {', '.join(_ex)} を除いています — 通信ログであって判断では"
                f"ないため。見るときは --kind {_ex[0]})") if _ex else ""
    if not rows:
        print("(決定なし)")
        if _suspect:
            print(f"  ⚠ 種別 '{kind}' は見覚えのある種別に含まれていません "
                  f"(綴り違いの可能性)。0 件は「この種別の判断が無い」ではなく "
                  f"「問い合わせが的を外している」かもしれません。")
            print(f"  見覚えのある種別: {_format_recognized_kinds()}")
        if _retired:
            print(f"  ℹ {_retired}")
        if _ex_note:
            print(_ex_note)
        return
    for r in rows:
        did = r.get("decision_id", "?")
        k = r.get("kind", "?")
        what = r.get("decision", "")
        by = r.get("decided_by") or "?"
        ev = r.get("evidence") or []
        print(f"  [{did}] {k} / {by}: {what}")
        if r.get("rationale"):
            print(f"      なぜ: {r['rationale']}")
        if ev:
            print(f"      根拠: {', '.join(ev)}")
    if _retired:
        print(f"  ℹ {_retired}")
    if _ex_note:
        print(_ex_note)


def cmd_decision_derive():
    import decision_derive
    from commands_shared import (load_project, decided_by_for_review,
                                 best_effort_decision_write)

    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    apply = os.environ.get("BEACON_APPLY", "") == "1"
    if not _is_cloud_mode():
        if json_mode:
            print(json.dumps({"error": "cloud-only",
                              "message": "decision derive は cloud プロジェクトのみ"},
                             ensure_ascii=False))
        else:
            print("decision derive は cloud プロジェクトのみ "
                  "(local mode では決定ストリームが無い)")
        return
    try:
        client, config = _get_api_client()
        project_id = config.get("project_id", "")
        if not project_id:
            print("Error: no project_id in cloud.json", file=sys.stderr)
            sys.exit(1)
        data = load_project()
        derivable = []
        skipped_no_number = 0
        for pr_number, title, intent in decision_derive.iter_pr_intent_artifacts(data):
            if decision_derive.normalize_pr_number(pr_number):
                derivable.append((pr_number, title, intent))
            else:
                skipped_no_number += 1

        DEDUP_SCAN_LIMIT = decision_derive.DEDUP_SCAN_LIMIT
        dedup_reliable = True
        try:
            res = client.list_decisions(
                project_id, kind=decision_derive.DERIVED_PR_INTENT_KIND,
                limit=DEDUP_SCAN_LIMIT)
            existing = res.get("decisions", []) if isinstance(res, dict) else []
            if len(existing) >= DEDUP_SCAN_LIMIT:
                dedup_reliable = False
                print(f"  ⚠ 既存 pr-intent decision が上限 {DEDUP_SCAN_LIMIT} 件に達し "
                      "dedup が不完全な可能性があります。", file=sys.stderr)
        except Exception as exc:
            dedup_reliable = False
            existing = []
            print(f"  ⚠ 既存 decision の読み出しに失敗 (dedup 不能): {exc}", file=sys.stderr)
        if apply and not dedup_reliable:
            print("Error: dedup の前提 (既存 decision の確認) が満たせないため --apply を "
                  "中止しました。冪等性が壊れ重複を撒くのを防ぐためです。時間をおいて "
                  "再試行するか、`beacon decision derive --json` で状態を確認してください。",
                  file=sys.stderr)
            sys.exit(1)

        covered = decision_derive.covered_pr_numbers(existing)
        decided_by = decided_by_for_review()
        to_derive = [
            (pr_number, title, intent)
            for (pr_number, title, intent) in derivable
            if decision_derive.normalize_pr_number(pr_number) not in covered
        ]
        derived = 0
        failed = 0
        if apply:
            for pr_number, title, intent in to_derive:
                payload = decision_derive.build_pr_intent_decision(
                    pr_number, title, intent, decided_by=decided_by)
                if payload is None:
                    continue
                ok = False
                with best_effort_decision_write(f"pr-intent for PR #{pr_number}"):
                    client.record_decision(project_id, payload)
                    ok = True
                if ok:
                    derived += 1
                else:
                    failed += 1
    except SystemExit:
        raise
    except Exception as exc:
        print(f"Error: failed to derive decisions: {exc}", file=sys.stderr)
        sys.exit(1)

    attempted = len(to_derive)
    already_covered = len(derivable) - attempted
    if json_mode:
        out = {"apply": apply, "already_covered": already_covered,
               "skipped_no_number": skipped_no_number,
               "pr_intent_artifacts": len(derivable) + skipped_no_number}
        if apply:
            out.update({"derived": derived, "failed": failed})
        else:
            out["pending"] = attempted
        print(json.dumps(out, ensure_ascii=False))
    elif apply:
        msg = (f"decision derive: {derived} 件を導出 / {failed} 件失敗 / "
               f"{already_covered} 件は既存済み")
        if skipped_no_number:
            msg += f" / {skipped_no_number} 件は PR 番号欠落で対象外"
        print(msg)
    else:
        msg = (f"decision derive (dry-run): {attempted} 件が導出対象 / "
               f"{already_covered} 件は既存済み")
        if skipped_no_number:
            msg += f" / {skipped_no_number} 件は PR 番号欠落で対象外"
        print(msg + "。実行するには --apply を付けてください。")
