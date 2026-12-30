#!/usr/bin/env python3
import json
import os
import sys

import tool_ledger as tl

from commands_shared import get_project_file


def _beacon_dir():
    return os.path.dirname(get_project_file()) or ".beacon"


def _ledger_path():
    return os.path.join(_beacon_dir(), tl.LEDGER_RELPATH[-1])


def _load():
    return tl.load_ledger(_ledger_path())


def _sync_mirror(ledger):
    try:
        import tool_ledger_mirror as mirror
        if not mirror.sync_mirror(ledger):
            print("Warning: 道具台帳のクラウドミラーを書けませんでした "
                  "(台帳そのものはローカルに保存済み)。", file=sys.stderr)
    except Exception as exc:
        print(f"Warning: 道具台帳のクラウドミラー同期に失敗 "
              f"({type(exc).__name__}: {exc})。台帳はローカルに保存済みです。",
              file=sys.stderr)


def _now_iso():
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def _actor():
    try:
        from agent import resolve_agent_id
        return resolve_agent_id() or ""
    except Exception:
        return ""


def _refuse(message: str, json_mode: bool) -> None:
    if json_mode:
        print(json.dumps({"error": message}, ensure_ascii=False),
              file=sys.stderr)
    else:
        print(f"Error: {message}", file=sys.stderr)
    sys.exit(1)


def cmd_tool_add():
    name = os.environ.get("BEACON_TOOL_NAME", "").strip()
    purpose = os.environ.get("BEACON_TOOL_PURPOSE", "")
    effect = os.environ.get("BEACON_TOOL_EFFECT", "").strip()
    recorder = os.environ.get("BEACON_TOOL_RECORD", "").strip()
    no_record = os.environ.get("BEACON_TOOL_NO_RECORD", "")
    grain = os.environ.get("BEACON_TOOL_GRAIN", "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not name:
        _refuse("道具の名前が必要です "
                "(例: beacon tool add mcp__gmail__send_email --purpose ... "
                "--effect outward)", json_mode)
    if not effect:
        _refuse(f"--effect が必要です ({', '.join(tl.EFFECTS)} のいずれか)。"
                "作用は推測ではなく宣言するものなので既定値は置きません。",
                json_mode)
    if not purpose.strip():
        _refuse("--purpose が必要です "
                "(例: --purpose \"顧客にメールを送る\")。用途は後から「何のために"
                "登録したのか」を読む唯一の列なので、空のままは登録できません。",
                json_mode)

    try:
        row = tl.build_record(name, purpose=purpose, effect=effect,
                              recorder=recorder, grain=grain,
                              decline_reason=no_record,
                              at=_now_iso(), by=_actor())
    except tl.ToolLedgerError as exc:
        _refuse(str(exc), json_mode)

    ledger = _load()
    existed = tl.lookup(ledger, name) is not None
    tl.upsert(ledger, row)
    tl.save_ledger(_ledger_path(), ledger)
    _sync_mirror(ledger)

    if json_mode:
        print(json.dumps({"tool": row, "updated": existed}, ensure_ascii=False))
        return
    verb = "更新" if existed else "登録"
    print(f"{verb}: {name} [{effect}] — {_record_label(row)}")
    if row["record"].get("grain_source") == "default":
        print(f"  ℹ 粒度 (--grain) 未指定なので {tl.GRAIN_EACH} "
              f"(毎回記録) にしました。1 ターン分を 1 件に畳むなら "
              f"`--grain {tl.GRAIN_TURN}`。", file=sys.stderr)
    if row["record"]["sink"] == tl.SINK_UNDECIDED:
        print("  ℹ 記録先は未判断です。使ったことを証跡として残すかは未決のまま"
              "台帳に載りました (`beacon tool unregistered` ではなく "
              "`beacon tool list --undecided` に出ます)。", file=sys.stderr)


def _record_label(row):
    block = row.get("record") or {}
    sink = block.get("sink")
    if sink == tl.SINK_SPECIFIED:
        return f"記録先 {block.get('recorder')} ({block.get('grain')})"
    if sink == tl.SINK_DECLINED:
        return f"記録しない ({block.get('reason')})"
    return "記録先 未判断"


def _degraded_tools():
    try:
        import tool_turn
        return tool_turn.degraded_tools(tool_turn.turn_path(_beacon_dir()))
    except Exception:
        return []


def cmd_tool_list():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    only_undecided = os.environ.get("BEACON_TOOL_UNDECIDED", "") == "1"
    ledger = _load()
    rows = tl.undecided_tools(ledger) if only_undecided else (
        sorted(ledger.get("tools") or [], key=lambda r: str(r.get("name") or "")))

    shown = {str(r.get("name")) for r in rows}
    undecided = [r for r in tl.undecided_tools(ledger)
                 if str(r.get("name")) in shown]
    purposeless = [r for r in tl.purposeless_tools(ledger)
                   if str(r.get("name")) in shown]
    degraded = [r for r in _degraded_tools() if str(r.get("name")) in shown]
    degraded_names = {str(r.get("name")) for r in degraded}

    if json_mode:
        payload_rows = []
        for row in rows:
            out = dict(row)
            block = dict(out.get("record") or {})
            if str(row.get("name")) in degraded_names:
                block["grain_effective"] = tl.GRAIN_EACH
                block["grain_degraded"] = True
            out["record"] = block
            payload_rows.append(out)
        print(json.dumps({"tools": payload_rows, "count": len(rows),
                          "undecided_count": len(undecided),
                          "purposeless_count": len(purposeless),
                          "degraded": degraded},
                         ensure_ascii=False))
        return
    if not rows:
        if only_undecided:
            print("記録先が未判断の道具はありません。")
        else:
            print("登録されている道具はまだありません。")
            print("  beacon tool add <道具名> --purpose \"<何のために使うか>\" "
                  "--effect <read-only|state-change|outward>")
        return
    for row in rows:
        print(f"  {row.get('name')} [{row.get('effect')}] — "
              f"{_record_label(row)}")
        if row.get("purpose"):
            print(f"      用途: {row['purpose']}")
    if only_undecided:
        return
    if undecided:
        print(f"\n⚠ 記録先が未判断: {len(undecided)} 件 "
              f"(`beacon tool list --undecided`)")
    if purposeless:
        print(f"\n⚠ 用途が空の行: {len(purposeless)} 件 "
              f"— {', '.join(str(r.get('name')) for r in purposeless[:5])}")
        print("   用途は今は登録時に必須なので、これは古いファイルか手編集です。"
              "`beacon tool add <道具名> --purpose ...` で埋め直してください。")
    if degraded:
        print(f"\n⚠ ターン境界が観測できず、粒度 {tl.GRAIN_TURN} が "
              f"{tl.GRAIN_EACH} に縮退した道具: {len(degraded)} 件")
        for row in degraded[:5]:
            print(f"   {row['name']} — {row['count']} 回 "
                  f"(最後 {row['last_seen']})")
        print("   記録は毎回残っています (取り落ちではなく重複側に倒しています)。"
              "畳みを効かせるには UserPromptSubmit で "
              "beacon-save-hook.sh が呼ばれる設定が必要です。")


def cmd_tool_show():
    name = os.environ.get("BEACON_TOOL_NAME", "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not name:
        print("Error: 道具の名前が必要です", file=sys.stderr)
        sys.exit(1)
    row = tl.lookup(_load(), name)
    if row is None:
        if json_mode:
            print(json.dumps({"tool": None, "name": name}, ensure_ascii=False))
        else:
            print(f"未登録: {name}", file=sys.stderr)
        sys.exit(1)
    if json_mode:
        print(json.dumps({"tool": row}, ensure_ascii=False))
        return
    print(f"道具:   {row.get('name')}")
    print(f"用途:   {row.get('purpose') or '(未記載)'}")
    print(f"作用:   {row.get('effect')}")
    print(f"記録先: {_record_label(row)}")
    if row.get("registered_at"):
        print(f"登録:   {row['registered_at']} {row.get('registered_by') or ''}")


def cmd_tool_remove():
    name = os.environ.get("BEACON_TOOL_NAME", "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not name:
        print("Error: 道具の名前が必要です", file=sys.stderr)
        sys.exit(1)
    ledger = _load()
    if not tl.remove(ledger, name):
        print(f"未登録なので何も消していません: {name}", file=sys.stderr)
        sys.exit(1)
    tl.save_ledger(_ledger_path(), ledger)
    _sync_mirror(ledger)
    if json_mode:
        print(json.dumps({"removed": name}, ensure_ascii=False))
    else:
        print(f"削除: {name}")


def cmd_tool_lookup():
    query = os.environ.get("BEACON_TOOL_QUERY", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not query.strip():
        print("Error: 探したい用途が必要です "
              "(例: beacon tool lookup \"メールを確認する\")", file=sys.stderr)
        sys.exit(1)
    hits = tl.find_by_purpose(_load(), query)
    if json_mode:
        print(json.dumps({"query": query, "tools": hits, "count": len(hits)},
                         ensure_ascii=False))
        return
    if not hits:
        print(f"「{query}」に合う道具は台帳にありません。")
        print("  台帳は網羅を目的にしていないので、未登録なだけかもしれません "
              "(`beacon tool add` で足せます)。")
        return
    print(f"「{query}」で引ける道具 {len(hits)} 件:")
    for row in hits:
        print(f"  {row.get('name')} [{row.get('effect')}] — "
              f"{row.get('purpose') or '(用途未記載)'}")
    if len(hits) > 1:
        print("\nℹ 同じ用途に複数の道具が出ています。これが『同じ業務に 2 つの"
              "流儀が混在している』状態かどうかは読み手が判断してください "
              "(台帳は正典化の材料を出すだけで、使用を強制しません)。")


def _explained_debt_row(row: dict) -> dict:
    detail = row.get("detail")
    if not detail:
        return dict(row)
    return dict(row, detail_message=explain_write_failure(detail))


def cmd_tool_unregistered():
    import tool_usage_debt as debt
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if os.environ.get("BEACON_TOOL_CLEAR", "") == "1":
        removed = debt.clear_debt(debt.debt_path(_beacon_dir()))
        print(f"記録が残らなかった使用の記録を {removed} 件消しました。"
              if not json_mode
              else json.dumps({"cleared": removed}, ensure_ascii=False))
        return
    rows = debt.load_debt(debt.debt_path(_beacon_dir()))
    buckets = {r: debt.debt_by_reason(rows, r) for r in debt.REASONS}
    if json_mode:
        payload = {r: [_explained_debt_row(row) for row in buckets[r]]
                   for r in debt.REASONS}
        payload["count"] = len(rows)
        print(json.dumps(payload, ensure_ascii=False))
        return
    if not rows:
        print("記録が残らなかった道具の使用はありません。")
        return
    print(f"⚠ 使ったのに記録が残らなかった道具 {len(rows)} 件:")
    for reason in debt.REASONS:
        bucket = buckets[reason]
        if not bucket:
            continue
        meta = debt.REASON_DISPLAY[reason]
        print(f"\n  [{meta['label']}] {len(bucket)} 件 — {meta['action']}")
        for row in bucket:
            print(f"    {row.get('name')} — {row.get('count')} 回 "
                  f"(最後 {row.get('last_seen')})")
            if row.get("detail"):
                print(f"      {explain_write_failure(row.get('detail'))}")
    print("\n台帳は事前に全部埋める必要はありません (端末の走査はしない方針)。"
          "実際に使われた道具だけがここに出ます。")
    print("消すだけなら `beacon tool unregistered --clear`。")


def cmd_tool_used():
    name = os.environ.get("BEACON_TOOL_NAME", "").strip()
    summary = os.environ.get("BEACON_TOOL_SUMMARY", "").strip()
    recorder = os.environ.get("BEACON_TOOL_RECORD", "").strip()
    target = os.environ.get("BEACON_TOOL_TARGET", "").strip()
    url = os.environ.get("BEACON_TOOL_URL", "").strip()
    force = os.environ.get("BEACON_TOOL_NO_LEDGER_CHECK", "") == "1"
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not name:
        print("Error: 道具の名前が必要です "
              "(例: beacon tool used mcp__gmail__send_email --summary \"1 通送った\")",
              file=sys.stderr)
        sys.exit(1)

    ledger = _load()
    row = tl.lookup(ledger, name)
    effect = (row or {}).get("effect", "")
    if not recorder:
        plan = tl.record_plan(ledger, name)
        if plan["action"] == "record":
            recorder = plan["recorder"]
        elif not force:
            reasons = {
                "skip": f"記録しないと決めた道具です ({plan.get('reason')})",
                "undecided": "記録先が未判断の道具です "
                             "(`beacon tool add <道具名> --record ...` か "
                             "`--no-record \"<理由>\"` で閉じてください)",
                "unregistered": "台帳に無い道具です "
                                "(`beacon tool add <道具名> ...` で登録してください)",
            }
            msg = reasons.get(plan["action"], plan["action"])
            if json_mode:
                print(json.dumps({"recorded": False, "reason": plan["action"],
                                  "message": msg, "tool": name},
                                 ensure_ascii=False))
            else:
                print(f"記録しませんでした: {msg}", file=sys.stderr)
            sys.exit(0 if plan["action"] == "skip" else 1)
        else:
            recorder = tl.RECORDER_EVIDENCE

    if recorder not in tl.RECORDERS:
        print(f"Error: --record は {list(tl.RECORDERS)} のいずれかです "
              f"(指定: {recorder!r})", file=sys.stderr)
        sys.exit(1)

    text = summary or f"{name} を使用"
    writer = _RECORDER_WRITERS.get(recorder)
    if writer is None:
        print(f"Error: 記録先 {recorder!r} に対応する writer が配線されていません。"
              f"tl.RECORDERS に値を足したら lib/cmd_tool._RECORDER_WRITERS にも "
              f"writer を登録してください (配線済み: "
              f"{sorted(_RECORDER_WRITERS)})。", file=sys.stderr)
        sys.exit(1)
    result = writer(name, text, effect, target, url)

    if json_mode:
        body = dict(result)
        if not body.get("recorded"):
            body["message"] = explain_write_failure(body.get("reason"))
        print(json.dumps(body, ensure_ascii=False))
        if not body.get("recorded"):
            sys.exit(1)
        return
    if result.get("recorded"):
        print(f"記録: {name} → {result.get('target') or '(project)'} "
              f"[{result.get('arm') or recorder}]")
        return
    reason = result.get("reason")
    print(f"記録しませんでした: {explain_write_failure(reason)}", file=sys.stderr)
    sys.exit(1)


_WRITE_FAILURE_HELP = {
    "no-target": "記録先の作業対象が無いため書けませんでした。進行中のターゲットが"
                 "ゼロです — `beacon milestone start <ms-id>` で活性化するか、"
                 "`beacon tool used <道具名> --target <id>` で明示してください。",
    "empty-summary": "記録する内容が空のため書けませんでした — "
                     "`--summary \"<1 回分の内容>\"` を付けてください。",
    "no-milestone": "記録先のマイルストーンが決まらないため書けませんでした "
                    "(進行中が 0 件、または複数で曖昧) — `--target <ms-id>` で"
                    "明示してください。",
    "beacon-cli-not-found": "beacon CLI を見つけられず記録できませんでした — "
                            "PATH か install を確認してください。",
}


def explain_write_failure(reason: str) -> str:
    code = str(reason or "").strip()
    if not code:
        return "書き込みに失敗しました (理由不明)。"
    if code in _WRITE_FAILURE_HELP:
        return _WRITE_FAILURE_HELP[code]
    if code.endswith("-no-evidence-arm"):
        kind = code[:-len("-no-evidence-arm")]
        return (f"対象の種別 ({kind}) は証跡を書くアームを宣言していないため"
                f"書けませんでした。記録先に別の対象を指定するか、"
                f"この道具の記録先を見直してください "
                f"(`beacon tool add <道具名> --no-record \"<理由>\"`)。")
    if code.endswith("-no-writer"):
        return (f"宣言されたアームに対応する writer が無いため書けませんでした "
                f"({code})。Beacon 側の配線の問題です。")
    if code.endswith("-not-found"):
        return f"指定された対象が見つかりません ({code})。id を確認してください。"
    return (f"書き込みに失敗しました ({code})。理由コードは "
            f"occupation.record_evidence / record_target_entry が返します。")


def _record_via_evidence(name, text, effect, target, url):
    import occupation
    from commands_shared import load_project, save_project
    data = load_project()
    result = occupation.record_evidence(
        data, target, summary=text, tool=name, effect=effect,
        created_at=_now_iso(), url=url)
    if result.get("recorded"):
        save_project(data, op={"op": "tool_used", "tool": name,
                               "target": result.get("target", "")})
    return result


def _record_via_save(name, text, effect, target, url):
    import occupation
    from commands_shared import load_project, save_project
    data = load_project()
    result = occupation.record_target_entry(
        data, target, description=text, source="auto",
        date=_now_iso(), url=url, tool=name)
    if result.get("recorded"):
        save_project(data, op={"op": "tool_used", "tool": name,
                               "target": result.get("target", "")})
        return {"recorded": True, "target": result.get("target", ""),
                "arm": "entries", "via": "save"}
    return {"recorded": False, "reason": result.get("reason", ""),
            "target": target, "arm": ""}


_RECORDER_WRITERS = {
    tl.RECORDER_SAVE: _record_via_save,
    tl.RECORDER_EVIDENCE: _record_via_evidence,
}


__all__ = ["cmd_tool_add", "cmd_tool_list", "cmd_tool_show", "cmd_tool_remove",
           "cmd_tool_lookup", "cmd_tool_unregistered", "cmd_tool_used",
           "explain_write_failure"]
