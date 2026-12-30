#!/usr/bin/env python3
import os
import sys
import json

import core
import work_model
import store

from commands_shared import (
    load_project,
    save_project,
    get_store,
    _actor_str,
    _now_iso,
    _today_iso,
    _parse_number,
    _require_reason_or_skip,
    _gate_target_class,
    _ai_session_direct_completion_ban_active,
    _self_close_ban_refuse,
    _get_triggers_dir,
    _refuse_if_bus_origin,
    _read_bus_budget,
    _validate_link_target_exists,
    _load_table_model,
    _write_table_model,
    _persist_table_doc,
)


def cmd_acquisition_add():
    import sales_entities
    title = os.environ.get("BEACON_ACQ_TITLE", "")
    description = os.environ.get("BEACON_ACQ_DESCRIPTION", "")
    assignee = os.environ.get("BEACON_ACQ_ASSIGNEE", "")
    data = load_project()
    _gate_target_class(data, "acquisition")
    try:
        acq_id = sales_entities.acquisition_add(
            data, title, description=description, assignee=assignee,
            created_at=_now_iso())
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    save_project(data)
    print(f"Added acquisition {acq_id}: {title}")
    if description:
        print(f"  目標 / メモ: {description}")
    print(f"  次: `beacon acquisition status {acq_id} in_progress` で着手 / "
          f"`beacon acquisition list` で一覧")


def cmd_acquisition_list():
    import json as _json
    data = load_project()
    acqs = data.get("acquisitions", [])
    if os.environ.get("BEACON_JSON") == "1":
        print(_json.dumps(acqs, ensure_ascii=False))
        return
    if not acqs:
        print('(顧客獲得ターゲットはまだありません — `beacon acquisition add "<title>"`)')
        return
    for a in acqs:
        items = a.get("work_items", [])
        done = sum(1 for w in items if w.get("status") == "done")
        cnt = f" [{done}/{len(items)}]" if items else ""
        label = a.get("label") or a.get("title", "")
        print(f"{a.get('id')}  {a.get('status',''):<12} {label}{cnt}")
        desc = a.get("description", "")
        if desc:
            print(f"    目標: {desc}")


def cmd_acquisition_status():
    import sales_entities
    import target_state as _tstate
    acq_id = os.environ.get("BEACON_ACQ_ID", "")
    status = os.environ.get("BEACON_ACQ_STATUS", "")
    _completion_terminals = frozenset(
        _tstate.state_model_for(None, "acquisition")["routed_states"]
    ) - {work_model.CANCELLED_STATUS}
    if status in _completion_terminals and _ai_session_direct_completion_ban_active():
        _self_close_ban_refuse(
            acq_id, f"marking {acq_id} {status}",
            f"beacon acquisition status {acq_id} {status}")
    _reason = os.environ.get("BEACON_REASON", "")
    _ack = os.environ.get("BEACON_ACKNOWLEDGE") == "1"
    import terminal_gate as _tg
    if _tg.audit_flag_was_given() and status not in _completion_terminals:
        print(
            f"Error: --reason / --acknowledge は終端状態への遷移にだけ意味があります "
            f"(この状態モデルの終端: {', '.join(sorted(_completion_terminals))})。"
            f"`{status}` は前進なので監査エントリを読みません — 渡した理由は記録されず"
            f"黙って捨てられるため、受理せず拒否します。旗を外して再実行してください。",
            file=sys.stderr)
        sys.exit(1)
    data = load_project()
    try:
        sales_entities.acquisition_set_status(
            data, acq_id, status, at=_now_iso(),
            reason=_reason, acknowledge=_ack)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    if status in _completion_terminals:
        import target_completion
        target_completion.on_target_completion(data, {"id": acq_id}, verdict=status)
    save_project(data)
    print(f"{acq_id} → {status}")


def cmd_acquisition_delete():
    import sales_entities
    acq_id = os.environ.get("BEACON_ACQ_ID", "")
    if not acq_id:
        print("Usage: beacon acquisition delete <acq-id> "
              "(--reason <text> | --acknowledge)",
              file=sys.stderr)
        sys.exit(1)
    reason = _require_reason_or_skip("acquisition cancel")
    data = load_project()
    try:
        sales_entities.acquisition_cancel(data, acq_id, reason=reason,
                                          at=_now_iso())
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    save_project(data)
    print(f"Cancelled acquisition {acq_id}" + (f": {reason}" if reason else ""))


def cmd_acquisition_attach_list():
    import attack_list
    import table_doc
    _USAGE = ('Usage: beacon acquisition attack-list <acq-id> "<title>" '
              '[--phases a,b,c] [--json]')
    acq_id = os.environ.get("BEACON_ACQ_ID", "")
    title = os.environ.get("BEACON_ACQ_LIST_TITLE", "")
    phases_raw = os.environ.get("BEACON_ACQ_LIST_PHASES", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not acq_id:
        print("Error: acq-id required\n" + _USAGE
              + "\n  (`beacon acquisition list` で acq- ID を確認)", file=sys.stderr)
        sys.exit(1)
    if not title:
        print("Error: リストのタイトルが必要です\n" + _USAGE, file=sys.stderr)
        sys.exit(1)
    if _refuse_if_bus_origin("acquisition_attach_list",
                             {"acq_id": acq_id, "title": title[:80]}):
        sys.exit(1)
    _validate_link_target_exists(acq_id)
    phases = [p.strip() for p in phases_raw.split(",") if p.strip()]
    if not phases:
        import sales_entities
        configured = sales_entities.prospect_phases(load_project())
        phases = [p.get("name") for p in configured if p.get("name")]
    try:
        columns = attack_list.attack_list_columns(phases or None)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    doc_id, model = _persist_table_doc(
        title=title, columns=columns, scope="memo", target=acq_id)

    if json_mode:
        print(json.dumps({"acquisition": acq_id, "doc_id": doc_id, "title": title,
                          "format": table_doc.TABLE_FORMAT,
                          "columns": model.get("columns", [])}, ensure_ascii=False))
    else:
        print(f"Attached attack-list {doc_id} to {acq_id}: {title}")


def cmd_acquisition_lists():
    import attack_list
    import table_doc
    import work_model
    acq_id = os.environ.get("BEACON_ACQ_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not acq_id:
        print("Error: acq-id required\nUsage: beacon acquisition attack-lists "
              "<acq-id> [--json]\n  (`beacon acquisition list` で acq- ID を確認)",
              file=sys.stderr)
        sys.exit(1)
    _validate_link_target_exists(acq_id)

    store = get_store()
    linked = [d for d in store.list_documents()
              if d.get("status") != "cancelled"
              and work_model.doc_target(d) == acq_id]

    results = []
    for meta in linked:
        doc_id = meta.get("doc_id")
        full = store.get_document(doc_id) or {}
        content = full.get("content", "")
        if not table_doc.is_table_content(content):
            continue
        try:
            model = table_doc.parse_table(content)
        except table_doc.TableDocError:
            continue
        if not attack_list.is_attack_list(model.get("columns", [])):
            continue
        rows = table_doc.active_rows(model)
        phase_counts = {}
        for row in rows:
            phase = row.get("cells", {}).get(attack_list.COL_PHASE) or "(未設定)"
            phase_counts[phase] = phase_counts.get(phase, 0) + 1
        results.append({
            "doc_id": doc_id,
            "title": full.get("title") or meta.get("title", ""),
            "row_count": len(rows),
            "phase_counts": phase_counts,
        })

    if json_mode:
        print(json.dumps({"acquisition": acq_id, "lists": results},
                         ensure_ascii=False))
        return
    if not results:
        print(f"{acq_id} に紐づくアタックリストはまだありません "
              f'(`beacon acquisition attack-list {acq_id} "<title>"` で作成)')
        return
    for r in results:
        print(f"{r['doc_id']}  {r['title']}  ({r['row_count']} 件)")
        if r["phase_counts"]:
            brk = " / ".join(f"{k}:{v}" for k, v in r["phase_counts"].items())
            print(f"    {brk}")


def cmd_acquisition_attack_list_fill():
    import attack_list
    import table_doc
    import table_type
    import sales_entities
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    _USAGE = ("Usage: beacon acquisition attack-list-fill <attack-list-doc-id> "
              "[--account-phase <name>] [--assignee <user>] [--name-contains <s>] "
              "[--limit N (登録順で先頭N件)] [--dry-run] [--json]")
    if not doc_id:
        print("Error: doc-id required\n" + _USAGE
              + "\n  (`beacon acquisition attack-lists <acq>` でリストの doc-id を確認)",
              file=sys.stderr)
        sys.exit(1)
    if _refuse_if_bus_origin("acquisition_attack_list_fill", {"doc_id": doc_id}):
        sys.exit(1)
    data = load_project()
    phase_filter = (os.environ.get("BEACON_FILL_PHASE", "")
                    or sales_entities.default_account_phase(data))
    assignee_filter = os.environ.get("BEACON_FILL_ASSIGNEE", "") or None
    name_contains = os.environ.get("BEACON_FILL_NAME", "") or None
    limit_raw = os.environ.get("BEACON_FILL_LIMIT", "")
    limit = int(_parse_number(limit_raw, "--limit")) if limit_raw.strip() else None
    dry_run = os.environ.get("BEACON_DRY_RUN", "") == "1"
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    content, title, model = _load_table_model(doc_id)
    if not attack_list.is_attack_list(model.get("columns", [])):
        print(f"Error: {doc_id} はアタックリスト (attack-list) ではありません "
              f"(対象顧客 ref + 打診フェーズ enum の列が要ります)", file=sys.stderr)
        sys.exit(1)
    phase_col = next((c for c in model.get("columns", [])
                      if c.get("key") == attack_list.COL_PHASE), {})
    entry_phase = (phase_col.get("values")
                   or [attack_list.INITIAL_PROSPECT_PHASE])[0]

    matched = sales_entities.filter_accounts(
        data, phase=phase_filter, assignee=assignee_filter,
        name_contains=name_contains)
    if limit is not None:
        matched = matched[:limit]
    existing = {r.get("cells", {}).get(attack_list.COL_ACCOUNT)
                for r in table_doc.active_rows(model)}
    existing.discard(None)
    to_add = [a for a in matched if a.get("id") not in existing]
    skipped_ids = [a.get("id") for a in matched if a.get("id") in existing]
    target_ids = [a.get("id") for a in to_add]

    if not dry_run and to_add:
        table_type.install()
        at = _now_iso()
        actor = _actor_str()
        for a in to_add:
            table_doc.add_row(model, {attack_list.COL_ACCOUNT: a.get("id"),
                                      attack_list.COL_PHASE: entry_phase},
                              actor=actor, at=at)
        _write_table_model(doc_id, title, content, model)

    if json_mode:
        print(json.dumps({
            "doc_id": doc_id, "dry_run": dry_run, "matched": len(matched),
            "target_ids": target_ids, "skipped_duplicates": skipped_ids,
            "entry_phase": entry_phase, "filter_phase": phase_filter},
            ensure_ascii=False))
        return
    verb = "追加予定" if dry_run else "追加"
    print(f"{doc_id}: 条件一致 {len(matched)} 件 / {verb} {len(target_ids)} 件 "
          f"(phase={entry_phase}) / 重複 skip {len(skipped_ids)} 件")
    if dry_run:
        print("  (--dry-run: 書き込みなし。実行は --dry-run を外す)")


def cmd_acquisition_attack_list_send():
    import hashlib
    import attack_list
    import table_doc
    import sales_entities
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    confirm = os.environ.get("BEACON_CONFIRM", "") == "1"
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    _USAGE = ("Usage: beacon acquisition attack-list-send <attack-list-doc-id> "
              "[--subject <s>] [--message-file <f> | --message <body>] "
              "[--from-phase <name>] [--limit N] [--confirm] [--json]\n"
              "  --from-phase 省略時=リストの先頭フェーズ(未接触)を対象にする。\n"
              "  既定=計画のみ(dry-run、送信も記録もしない、直前の pending 計画は上書き)。"
              "--confirm で人間が1回承認 (bus/armed からは不可)。送信自体は Skill が行う。")
    if not doc_id:
        print("Error: doc-id required\n" + _USAGE, file=sys.stderr)
        sys.exit(1)

    if confirm:
        if _refuse_if_bus_origin("acquisition_attack_list_send_confirm",
                                 {"doc_id": doc_id}):
            sys.exit(1)
        if _read_bus_budget() is not None:
            print("Error: このセッションは armed (自律 DM 応答モード) です。"
                  "一括連絡の承認は arming とは別に、対話でその都度 人間が行う必要が"
                  "あります。`beacon bus budget` を落としてから承認してください。",
                  file=sys.stderr)
            sys.exit(1)
        data = load_project()
        batch = (sales_entities.pending_send_batch_for_doc(data, doc_id)
                 or sales_entities.authorized_send_batch_for_doc(data, doc_id))
        if batch is None:
            print(f"Error: {doc_id} に承認対象の送信計画(pending batch)がありません。"
                  f"先に `beacon acquisition attack-list-send {doc_id}` "
                  f"(--confirm 無し) で計画を作ってください。", file=sys.stderr)
            sys.exit(1)
        try:
            b = sales_entities.authorize_send_batch(
                data, batch["id"], at=_now_iso(), by=_actor_str())
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)
        save_project(data)
        n = len(b.get("recipients", []))
        if json_mode:
            print(json.dumps({"doc_id": doc_id, "batch_id": b["id"],
                              "status": b["status"], "recipient_count": n},
                             ensure_ascii=False))
        else:
            print(f"承認しました: batch {b['id']} / 宛先 {n} 件。")
            print(f"  各宛先へ送信後 `beacon acquisition attack-list-send-record "
                  f"{doc_id} <acc-id> --message-id <id>` で記録すると、行が "
                  f"未接触→連絡済 に進み証跡が残ります。")
        return

    subject = os.environ.get("BEACON_SEND_SUBJECT", "")
    message = os.environ.get("BEACON_SEND_MESSAGE", "")
    limit_raw = os.environ.get("BEACON_SEND_LIMIT", "")
    limit = int(_parse_number(limit_raw, "--limit")) if limit_raw.strip() else None
    if not message.strip():
        print("Error: メッセージ本文が必要です (--message-file / --message)\n"
              + _USAGE, file=sys.stderr)
        sys.exit(1)

    content, title, model = _load_table_model(doc_id)
    if not attack_list.is_attack_list(model.get("columns", [])):
        print(f"Error: {doc_id} はアタックリスト (attack-list) ではありません",
              file=sys.stderr)
        sys.exit(1)
    phase_col = next((c for c in model.get("columns", [])
                      if c.get("key") == attack_list.COL_PHASE), {})
    entry_phase = (phase_col.get("values")
                   or [attack_list.INITIAL_PROSPECT_PHASE])[0]
    from_phase = os.environ.get("BEACON_SEND_FROM_PHASE", "") or entry_phase

    data = load_project()
    recipients, no_email = [], []
    for row in table_doc.active_rows(model):
        cells = row.get("cells", {})
        if cells.get(attack_list.COL_PHASE) != from_phase:
            continue
        acc_id = cells.get(attack_list.COL_ACCOUNT)
        acc = sales_entities.find_account(data, acc_id) if acc_id else None
        email = ""
        if acc:
            for c in acc.get("contacts", []):
                if c.get("email"):
                    email = c["email"]
                    break
        if not email:
            no_email.append(acc_id)
            continue
        recipients.append({"acc_id": acc_id, "row_id": row.get("id", ""),
                           "email": email})
    if limit is not None:
        recipients = recipients[:limit]

    digest = hashlib.sha256((subject + "\n" + message).encode("utf-8")).hexdigest()
    preview = message.strip()[:200]
    try:
        route = sales_entities.resolve_route(data, "gmail")
    except Exception:
        route = None
    from_email = (route or {}).get("email", "")

    superseded = sales_entities.pending_send_batch_for_doc(data, doc_id)
    superseded_id = superseded["id"] if superseded else None
    batch = sales_entities.create_send_batch(
        data, doc_id=doc_id, recipients=recipients, message_digest=digest,
        message_preview=preview, created_at=_now_iso(), created_by=_actor_str())
    save_project(data)

    if json_mode:
        print(json.dumps({
            "doc_id": doc_id, "batch_id": batch["id"], "status": "pending",
            "authorized": False,
            "from_phase": from_phase, "recipient_count": len(recipients),
            "recipients": [{"acc_id": r["acc_id"], "email": r["email"]}
                           for r in recipients],
            "skipped_no_email": no_email, "subject": subject,
            "message_digest": digest, "from_email": from_email,
            "superseded_batch": superseded_id}, ensure_ascii=False))
        return
    print(f"[送信計画 dry-run] batch {batch['id']} / {doc_id}")
    if superseded_id:
        print(f"  (直前の pending 計画 {superseded_id} を上書きしました)")
    print(f"  差出人: {from_email or '(未設定 — 送信時に Skill が identity を解決)'}")
    print(f"  対象フェーズ: {from_phase} / 宛先 {len(recipients)} 件"
          + (f" / email 無しで除外 {len(no_email)} 件" if no_email else ""))
    print(f"  件名: {subject or '(なし)'}")
    print(f"  本文プレビュー: {preview}")
    for r in recipients[:10]:
        print(f"    - {r['acc_id']} <{r['email']}>")
    if len(recipients) > 10:
        print(f"    … 他 {len(recipients) - 10} 件")
    print("\n  confirm 前は 1 通も送信/記録されません。")
    print(f"  この宛先・文面で送るなら: "
          f"`beacon acquisition attack-list-send {doc_id} --confirm`")


def _stamp_attack_list_contact(model, doc_id, title, content, row_id, date_str,
                               new_phase):
    import table_doc
    import attack_list
    table_doc.set_cell(model, row_id, attack_list.COL_LAST_CONTACT, date_str,
                       actor=_actor_str(), at=_now_iso())
    if new_phase is not None:
        table_doc.set_cell(model, row_id, attack_list.COL_PHASE, new_phase,
                           actor=_actor_str(), at=_now_iso())
    _write_table_model(doc_id, title, content, model)


def cmd_acquisition_attack_list_send_record():
    import hashlib
    import attack_list
    import table_doc
    import table_type
    import sales_entities
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    acc_id = os.environ.get("BEACON_SEND_ACC_ID", "")
    message_id = os.environ.get("BEACON_SEND_MESSAGE_ID", "")
    url = os.environ.get("BEACON_SEND_URL", "")
    subject = os.environ.get("BEACON_SEND_SUBJECT", "")
    message = os.environ.get("BEACON_SEND_MESSAGE", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    _USAGE = ("Usage: beacon acquisition attack-list-send-record "
              "<attack-list-doc-id> <acc-id> --message-id <id> "
              "[--message-file <f>|--message <body>] [--subject <s>] "
              "[--url <permalink>] [--json]")
    if not doc_id or not acc_id:
        print(_USAGE, file=sys.stderr)
        sys.exit(1)
    if not message_id.strip():
        print("Error: --message-id は必須です "
              "(MCP send_email の戻り値の message-id を渡してください)", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    batch = sales_entities.authorized_send_batch_for_doc(data, doc_id)
    if batch is None:
        print(f"Error: {doc_id} に authorized な送信バッチがありません "
              f"(先に `beacon acquisition attack-list-send {doc_id} --confirm` で"
              f"人間が承認する必要があります)", file=sys.stderr)
        sys.exit(1)
    rec = sales_entities.batch_recipient(batch, acc_id)
    if rec is None:
        print(f"Error: {acc_id} は承認済みバッチ {batch['id']} の宛先ではありません",
              file=sys.stderr)
        sys.exit(1)
    if rec.get("sent_at"):
        print(f"Error: {acc_id} は既にバッチ {batch['id']} で送信記録済みです",
              file=sys.stderr)
        sys.exit(1)
    expected_digest = batch.get("message_digest") or ""
    if expected_digest:
        if not message.strip():
            print("Error: 送信した文面 (--message-file / --message) を渡して"
                  "承認時の文面と照合してください", file=sys.stderr)
            sys.exit(1)
        got = hashlib.sha256((subject + "\n" + message).encode("utf-8")).hexdigest()
        if got != expected_digest:
            print("Error: 送信した文面が承認時の文面と一致しません "
                  "(承認された文面のみ送信・記録できます)", file=sys.stderr)
            sys.exit(1)

    _content, title, model = _load_table_model(doc_id)
    table_type.install()
    target_row = attack_list.find_row_by_account(
        table_doc.active_rows(model), acc_id)
    driven_to = None
    last_contact = None
    if target_row is not None:
        vals = attack_list.phase_values(model)
        cur = target_row.get("cells", {}).get(attack_list.COL_PHASE)
        new_phase = (vals[attack_list.PHASE_IDX_CONTACTED]
                     if (len(vals) > attack_list.PHASE_IDX_CONTACTED
                         and cur == vals[attack_list.PHASE_IDX_UNTOUCHED])
                     else None)
        last_contact = _today_iso()
        try:
            _stamp_attack_list_contact(model, doc_id, title, _content,
                                       target_row["id"], last_contact, new_phase)
            driven_to = new_phase
        except table_doc.TableDocError as exc:
            print(f"Error: 行の更新に失敗しました ({exc})。"
                  f"証跡は記録していません。", file=sys.stderr)
            sys.exit(1)

    try:
        import occupation
        sales_entities.record_batch_send(data, doc_id, acc_id, at=_now_iso(),
                                         message_id=message_id)
        comm_id = occupation.add_evidence(
            data, acc_id, summary=subject or f"アタックリスト一括連絡 ({doc_id})",
            direction="outbound", channel="email",
            source={"ref": message_id, "url": url},
            occurred_at=_now_iso(), created_at=_now_iso())["id"]
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    sales_entities.batch_recipient(batch, acc_id)["comm_id"] = comm_id
    save_project(data)

    if json_mode:
        print(json.dumps({"doc_id": doc_id, "acc_id": acc_id, "comm_id": comm_id,
                          "phase_driven_to": driven_to,
                          "last_contact": last_contact}, ensure_ascii=False))
    else:
        drive_note = f" / 行 → {driven_to}" if driven_to else ""
        date_note = f" / 接触日 {last_contact}" if last_contact else ""
        print(f"記録: {acc_id} outbound email 証跡 {comm_id}{drive_note}{date_note}")


def cmd_acquisition_attack_list_awaiting_reply():
    import attack_list
    import table_doc
    import sales_entities
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not doc_id:
        print("Usage: beacon acquisition attack-list-awaiting-reply "
              "<attack-list-doc-id> [--json]", file=sys.stderr)
        sys.exit(1)
    _content, _title, model = _load_table_model(doc_id)
    if not attack_list.is_attack_list(model.get("columns", [])):
        print(f"Error: {doc_id} はアタックリスト (attack-list) ではありません",
              file=sys.stderr)
        sys.exit(1)
    vals = attack_list.phase_values(model)
    contacted = (vals[attack_list.PHASE_IDX_CONTACTED]
                 if len(vals) > attack_list.PHASE_IDX_CONTACTED else None)
    data = load_project()
    sent_ref = sales_entities.sent_message_ids_for_doc(data, doc_id)
    waiting = []
    for row in table_doc.active_rows(model):
        cells = row.get("cells", {})
        if contacted is None or cells.get(attack_list.COL_PHASE) != contacted:
            continue
        acc_id = cells.get(attack_list.COL_ACCOUNT)
        acc = sales_entities.find_account(data, acc_id) if acc_id else None
        email = ""
        if acc:
            for c in acc.get("contacts", []):
                if c.get("email"):
                    email = c["email"]
                    break
        waiting.append({"acc_id": acc_id, "row_id": row.get("id", ""),
                        "email": email, "message_id": sent_ref.get(acc_id, ""),
                        "last_contact": cells.get(attack_list.COL_LAST_CONTACT, "")})
    if json_mode:
        print(json.dumps({"doc_id": doc_id, "phase": contacted,
                          "awaiting": waiting}, ensure_ascii=False))
        return
    if not waiting:
        print(f"{doc_id}: 返信待ち (連絡済) の宛先はありません")
        return
    print(f"{doc_id}: 返信待ち {len(waiting)} 件 (phase={contacted})")
    for w in waiting:
        print(f"  - {w['acc_id']} <{w['email']}> msg={w['message_id'] or '(不明)'}")


def _fire_attack_list_reply_trigger(acc_id, doc_id, phase, message_id=""):
    triggers_dir = _get_triggers_dir()
    os.makedirs(triggers_dir, exist_ok=True)
    suffix = f"-{message_id}" if message_id else ""
    name = f"attack-list-reply-{acc_id}{suffix}"
    trigger_path = os.path.join(triggers_dir, f"{name}.json")
    if os.path.exists(trigger_path):
        return False
    import datetime
    with open(trigger_path, "w", encoding="utf-8") as f:
        json.dump({
            "name": name, "kind": "attack-list-reply",
            "acc_id": acc_id, "doc_id": doc_id,
            "message": (f"{acc_id} からアタックリスト打診への返信が届きました "
                        f"({doc_id}, 行 → {phase})。返信内容を確認して次の一手 "
                        f"(日程調整 / 詳細回答) を人が判断してください。"),
            "created_at": datetime.datetime.now().isoformat(),
        }, f, ensure_ascii=False)
        f.write("\n")
    return True


def cmd_acquisition_attack_list_reply_record():
    import attack_list
    import table_doc
    import table_type
    import sales_entities
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    acc_id = os.environ.get("BEACON_SEND_ACC_ID", "")
    message_id = os.environ.get("BEACON_SEND_MESSAGE_ID", "")
    url = os.environ.get("BEACON_SEND_URL", "")
    summary = os.environ.get("BEACON_COMM_SUMMARY", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not doc_id or not acc_id:
        print("Usage: beacon acquisition attack-list-reply-record (INBOUND 検知記録) "
              "<attack-list-doc-id> <acc-id> "
              "[--message-id <相手返信のid、検知時に不明なら省略可>] [--url <link>] "
              "[--summary <相手返信の1行要約>] [--json]", file=sys.stderr)
        sys.exit(1)

    _content, title, model = _load_table_model(doc_id)
    if not attack_list.is_attack_list(model.get("columns", [])):
        print(f"Error: {doc_id} はアタックリスト (attack-list) ではありません",
              file=sys.stderr)
        sys.exit(1)
    table_type.install()
    target_row = attack_list.find_row_by_account(
        table_doc.active_rows(model), acc_id)
    if target_row is None:
        print(f"Error: {acc_id} は {doc_id} の行に居ません — "
              f"`beacon acquisition attack-list-awaiting-reply {doc_id}` で返信待ち"
              f"一覧を確認してください", file=sys.stderr)
        sys.exit(1)
    vals = attack_list.phase_values(model)
    cur = target_row.get("cells", {}).get(attack_list.COL_PHASE)
    will_advance = (len(vals) > attack_list.PHASE_IDX_REPLIED
                    and cur == vals[attack_list.PHASE_IDX_CONTACTED])

    data = load_project()
    try:
        import occupation
        comm_id = occupation.add_evidence(
            data, acc_id, summary=summary or f"アタックリスト打診先からの返信 ({doc_id})",
            direction="inbound", channel="email",
            source={"ref": message_id, "url": url},
            occurred_at=_now_iso(), created_at=_now_iso())["id"]
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    driven_to = None
    last_contact = _today_iso()
    new_phase = vals[attack_list.PHASE_IDX_REPLIED] if will_advance else None
    try:
        _stamp_attack_list_contact(model, doc_id, title, _content,
                                   target_row["id"], last_contact, new_phase)
        driven_to = new_phase
    except table_doc.TableDocError as exc:
        print(f"Error: 行の更新に失敗しました ({exc})。証跡は記録して"
              f"いません。", file=sys.stderr)
        sys.exit(1)
    save_project(data)

    notified = _fire_attack_list_reply_trigger(
        acc_id, doc_id, driven_to or cur, message_id)

    if json_mode:
        print(json.dumps({
            "doc_id": doc_id, "acc_id": acc_id, "comm_id": comm_id,
            "phase_driven_to": driven_to,
            "phase_guard_skipped": driven_to is None,
            "last_contact": last_contact,
            "notified": notified}, ensure_ascii=False))
    else:
        drive_note = (f" / 行 → {driven_to}" if driven_to
                      else f" (phase 変更なし: 行は {cur})")
        note = "" if notified else " (通知は既出のためスキップ)"
        print(f"返信記録: {acc_id} inbound 証跡 {comm_id}{drive_note} / 接触日 "
              f"{last_contact}{note}")


def cmd_acquisition_attack_list_promote():
    import attack_list
    import table_doc
    import sales_entities
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    acc_id = os.environ.get("BEACON_SEND_ACC_ID", "")
    title = os.environ.get("BEACON_OPP_TITLE", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not doc_id or not acc_id:
        print("Usage: beacon acquisition attack-list-promote "
              "<attack-list-doc-id> <acc-id> [--title <商談名>] [--json]",
              file=sys.stderr)
        sys.exit(1)

    _content, _title, model = _load_table_model(doc_id)
    if not attack_list.is_attack_list(model.get("columns", [])):
        print(f"Error: {doc_id} はアタックリスト (attack-list) ではありません",
              file=sys.stderr)
        sys.exit(1)
    row = attack_list.find_row_by_account(table_doc.active_rows(model), acc_id)
    if row is None:
        print(f"Error: {acc_id} は {doc_id} の行に居ません", file=sys.stderr)
        sys.exit(1)
    vals = attack_list.phase_values(model)
    cur = row.get("cells", {}).get(attack_list.COL_PHASE)
    if not attack_list.is_reacted(cur, vals):
        print(f"Error: {acc_id} の行は '{cur}' です。返信あり / アポ の行のみ商談へ"
              f"引き上げできます。先に返信を記録: "
              f"`beacon acquisition attack-list-reply-record {doc_id} {acc_id} "
              f"--message-id <id>`", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    acc = sales_entities.find_account(data, acc_id)
    if acc is None:
        print(f"Error: Account {acc_id} が見つかりません", file=sys.stderr)
        sys.exit(1)
    live_opps = [o.get("id") for o in sales_entities.live_opportunities(data)
                 if o.get("account_id") == acc_id]
    if live_opps:
        print(f"Error: {acc_id} には既に商談があります ({', '.join(live_opps)})。"
              f"重複した商談は作りません (確認: `beacon opportunity show {live_opps[0]}`)。",
              file=sys.stderr)
        sys.exit(1)

    acc_name = acc.get("name") or acc_id
    pre_phase = acc.get("phase")
    try:
        opp_id = sales_entities.opportunity_add(
            data, title or f"{acc_name} 商談 (アタックリスト由来)",
            account_id=acc_id, created_at=_now_iso())
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    save_project(data)

    final_phase = sales_entities.find_account(data, acc_id).get("phase")
    driven_account_phase = final_phase if final_phase != pre_phase else None

    if json_mode:
        print(json.dumps({
            "doc_id": doc_id, "acc_id": acc_id, "opportunity": opp_id,
            "account_phase": final_phase,
            "account_phase_driven_to": driven_account_phase,
            "row_phase": cur, "row_kept": True}, ensure_ascii=False))
    else:
        ph = f" / 顧客 phase → {driven_account_phase}" if driven_account_phase else ""
        print(f"引き上げ: {acc_id} → 商談 {opp_id}{ph} "
              f"(リスト行 '{cur}' は保持)")


