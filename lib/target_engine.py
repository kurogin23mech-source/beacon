from __future__ import annotations

from typing import Optional

import work_base
import work_model
import target_descriptor as td


class TargetEngineError(ValueError):
    pass


WORK_ITEMS_KEY = "work_items"
EVIDENCE_KEY = "evidence"
BALL_KEY = work_model.BALL_FIELD


def _collection(data: dict, desc: dict, *, create: bool = False) -> list:
    coll = (desc.get("collection") or "").strip()
    if not coll:
        raise TargetEngineError(
            f"記述子 '{desc.get('kind')}' に collection が未設定です")
    if create:
        existing = data.get(coll)
        if not isinstance(existing, list):
            existing = []
            data[coll] = existing
        return existing
    got = data.get(coll)
    return got if isinstance(got, list) else []


def list_targets(data: dict, desc: dict) -> list:
    return list(_collection(data, desc))


def find_target(data: dict, desc: dict, target_id: str) -> Optional[dict]:
    want = (target_id or "").strip()
    for rec in _collection(data, desc):
        if isinstance(rec, dict) and rec.get("id") == want:
            return rec
    return None


def create_target(data: dict, desc: dict, *, label: str,
                  fields: Optional[dict] = None, actor: str = "",
                  at: str = "") -> dict:
    if not (label or "").strip():
        raise TargetEngineError("label は必須です")
    coll = _collection(data, desc, create=True)
    ids = [r.get("id", "") for r in coll if isinstance(r, dict)]
    new_id = work_base.next_suffixed_id(ids, desc.get("id_prefix", ""))

    phases = td.phase_keys(desc)
    initial_phase = phases[0] if phases else ""
    declared = {f.get("key") for f in td.fields_at_phase(desc, initial_phase)}

    declared_by_key = {f.get("key"): f
                       for f in td.fields_at_phase(desc, initial_phase)}
    field_vals: dict = {}
    for key, val in (fields or {}).items():
        if key not in declared:
            raise TargetEngineError(
                f"未知の field '{key}' です (記述子 '{desc.get('kind')}' に宣言が"
                f"ありません)")
        problem = td.check_field_value(declared_by_key.get(key) or {}, val)
        if problem:
            raise TargetEngineError(problem)
        field_vals[key] = val

    for f in td.base_fields(desc):
        if f.get("required") and not (field_vals.get(f.get("key")) or "") \
                and field_vals.get(f.get("key")) not in (0, False):
            raise TargetEngineError(
                f"必須 field '{f.get('key')}' ({f.get('label') or f.get('key')}) "
                f"が未指定です")

    extra: dict = {"kind": desc.get("kind")}
    if initial_phase:
        extra["phase"] = initial_phase
    extra[BALL_KEY] = work_model.BALL_SELF
    extra.update(field_vals)

    rec = work_model.new_target(new_id, label, created_by=actor, created_at=at,
                                **extra)
    rec["phase_history"] = []
    rec[WORK_ITEMS_KEY] = []
    rec[EVIDENCE_KEY] = []
    coll.append(rec)
    return rec


def current_phase(rec: dict) -> str:
    return (rec.get("phase") or "") if isinstance(rec, dict) else ""


def next_phase_after(desc: dict, rec) -> str:
    phases = td.phase_keys(desc)
    if not phases or not isinstance(rec, dict):
        return ""
    cur = current_phase(rec) or phases[0]
    if td.has_explicit_adjacency(desc):
        succ = td.phase_successors(desc, cur)
        return succ[0] if len(succ) == 1 else ""
    try:
        idx = phases.index(cur)
    except ValueError:
        return ""
    return phases[idx + 1] if idx + 1 < len(phases) else ""


def advance_target(data: dict, desc: dict, target_id: str, *,
                  to_phase: str = "", fields: Optional[dict] = None,
                  actor: str = "", reason: str = "",
                  reference_shown: bool = True) -> tuple:
    rec = find_target(data, desc, target_id)
    if rec is None:
        raise TargetEngineError(f"target が見つかりません: {target_id}")
    phases = td.phase_keys(desc)
    if not phases:
        raise TargetEngineError(
            f"記述子 '{desc.get('kind')}' は phase を持たないため phase 進行できません")

    old = current_phase(rec) or phases[0]
    explicit = td.has_explicit_adjacency(desc)
    if to_phase:
        want = to_phase.strip()
        if want not in phases:
            raise TargetEngineError(
                f"未知の phase '{want}' です (宣言済: {' / '.join(phases)})")
        if explicit and not td.is_legal_phase_transition(desc, old, want):
            succ = td.phase_successors(desc, old)
            raise TargetEngineError(
                f"phase '{old}' から '{want}' へは遷移できません "
                f"(宣言された遷移先: {' / '.join(succ) or 'なし (行き止まり)'})。"
                f"循環を許すには記述子の '{old}' phase の "
                f"'{td.PHASE_NEXT_KEY}' に '{want}' を宣言してください")
        new = want
    elif explicit:
        succ = td.phase_successors(desc, old)
        if not succ:
            raise TargetEngineError(
                f"{target_id} の phase '{old}' には宣言された遷移先がありません "
                f"(完了は beacon target close)")
        if len(succ) > 1:
            raise TargetEngineError(
                f"phase '{old}' の遷移先が複数あります ({' / '.join(succ)})。"
                f"--to <phase> でどれへ進むか指定してください")
        new = succ[0]
    else:
        try:
            idx = phases.index(old)
        except ValueError:
            idx = -1
        if idx >= len(phases) - 1:
            raise TargetEngineError(
                f"{target_id} は既に最終 phase '{old}' です "
                f"(完了は beacon target close)")
        new = phases[idx + 1]

    _check = None
    if is_terminal_phase(desc, new):
        _check = require_completion_check(desc, rec, target_id,
                                          incoming=fields or {},
                                          reference_shown=reference_shown)

    _apply_phase_fields(desc, rec, new, fields or {})

    rec["phase"] = new
    history = rec.setdefault("phase_history", [])
    work_base.record_audit_event(history, kind="phase_change", actor=actor,
                                 reason=reason, **{"from": old, "to": new})
    if _check:
        record_completion_check(rec, _check, actor=actor, reason=reason)
    return rec, old, new


def _apply_phase_fields(desc: dict, rec: dict, new_phase: str,
                        fields: dict) -> None:
    visible_fields = td.fields_at_phase(desc, new_phase)
    visible = {f.get("key") for f in visible_fields}
    by_key = {f.get("key"): f for f in visible_fields}
    for key in fields:
        if key not in visible:
            raise TargetEngineError(
                f"phase '{new_phase}' で未知の field '{key}' です "
                f"(この phase で有効: {', '.join(sorted(k for k in visible if k))})")
        problem = td.check_field_value(by_key.get(key) or {}, fields[key])
        if problem:
            raise TargetEngineError(problem)
    phase = td.get_phase(desc, new_phase) or {}
    for f in phase.get("fields") or []:
        if not isinstance(f, dict) or not f.get("required"):
            continue
        key = (f.get("key") or "").strip()
        val = fields[key] if key in fields else rec.get(key)
        if not (val or "") and val not in (0, False):
            raise TargetEngineError(
                f"phase '{new_phase}' に入るには必須 field '{key}' "
                f"({f.get('label') or key}) が必要です "
                f"(--field {key}=... で指定してください)")
    for key, val in fields.items():
        rec[key] = val


def completion_reference(desc: dict, rec: dict, new_phase: str) -> list:
    out: list = []
    if not isinstance(rec, dict):
        return out
    phases = td.phase_keys(desc)
    try:
        stop = phases.index((new_phase or "").strip())
    except ValueError:
        stop = len(phases)
    seen: set = set()
    candidates = list(td.base_fields(desc))
    for pkey in phases[:stop]:
        phase = td.get_phase(desc, pkey) or {}
        candidates.extend(f for f in (phase.get("fields") or [])
                          if isinstance(f, dict))
    for f in candidates:
        key = (f.get("key") or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        val = rec.get(key)
        if val in (None, "") and val not in (0, False):
            continue
        out.append({"key": key, "label": f.get("label") or key, "value": val})
    return out


def is_terminal_phase(desc: dict, phase_key: str) -> bool:
    return phase_key in td.terminal_phase_keys(desc)


COMPLETION_CHECK_KEY = "completion_check"


def completion_check_config(desc: dict) -> dict:
    cfg = desc.get(COMPLETION_CHECK_KEY) if isinstance(desc, dict) else None
    if not isinstance(cfg, dict):
        return {}
    field = (cfg.get("verdict_field") or "").strip()
    if not field:
        return {}
    met = [str(v).strip() for v in (cfg.get("met_values") or [])
           if str(v).strip()]
    return {"verdict_field": field, "met_values": met}


def _verdict_field_decl(desc: dict, key: str) -> dict:
    for f in td.base_fields(desc):
        if isinstance(f, dict) and (f.get("key") or "").strip() == key:
            return f
    for pkey in td.phase_keys(desc):
        phase = td.get_phase(desc, pkey) or {}
        for f in (phase.get("fields") or []):
            if isinstance(f, dict) and (f.get("key") or "").strip() == key:
                return f
    return {}


def completion_check_status(desc: dict, rec: dict) -> dict:
    cfg = completion_check_config(desc)
    if not cfg or not isinstance(rec, dict):
        return {}
    raw = rec.get(cfg["verdict_field"])
    verdict = "" if raw is None else str(raw).strip()
    choices = td.field_choices(_verdict_field_decl(desc, cfg["verdict_field"]))
    met_values = cfg["met_values"]
    return {
        "verdict_field": cfg["verdict_field"],
        "met_values": met_values,
        "choices": choices,
        "verdict": verdict,
        "recorded": bool(verdict),
        "met": bool(verdict) and verdict in met_values,
    }


def _completion_check_missing_message(desc: dict, target_id: str, status: dict,
                                      *, reference_shown: bool = True) -> str:
    choices = status.get("choices") or []
    field = status["verdict_field"]
    decl = _verdict_field_decl(desc, field)
    label = (decl.get("label") or field) if isinstance(decl, dict) else field
    how = (f"--field {field}=<{' | '.join(choices)}>" if choices
           else f"--field {field}=<照合結果>")
    compare = ("  上に出ている「照合の材料」と突き合わせて、"
               if reference_shown
               else "  このクラスは着手時に記録する項目を持たないため照合の材料は"
                    "ありません。")
    return (
        f"{target_id}: 着手時に書いた十分ラインとの照合 ({label}) が未記録のため"
        f"終わらせられません (ms-146 e-5336)。\n"
        f"{compare}{how} で結果を記録してください。\n"
        f"  「満たしていないが閉じる」も正当な結末です — 機構が止めているのは"
        f"『どちらの結末だったか分からないまま閉じること』だけです。")


def require_completion_check(desc: dict, rec: dict, target_id: str, *,
                             incoming: Optional[dict] = None,
                             reference_shown: bool = True) -> dict:
    cfg = completion_check_config(desc)
    if not cfg:
        return {}
    field = cfg["verdict_field"]
    merged = dict(rec or {})
    if incoming and field in incoming:
        merged[field] = incoming[field]
    status = completion_check_status(desc, merged)
    if not status.get("recorded"):
        raise TargetEngineError(
            _completion_check_missing_message(desc, target_id, status,
                                              reference_shown=reference_shown))
    choices = status.get("choices") or []
    if choices and status["verdict"] not in choices:
        raise TargetEngineError(
            f"{target_id}: 照合結果 '{status['verdict']}' は field "
            f"'{field}' の選択肢にありません (選択肢: {' / '.join(choices)})")
    return status


def record_completion_check(rec: dict, status: dict, *, actor: str = "",
                            reason: str = "") -> None:
    if not status or not isinstance(rec, dict):
        return
    work_base.record_audit_event(
        rec.setdefault("phase_history", []),
        kind="completion_check", actor=actor, reason=reason,
        field=status["verdict_field"], verdict=status["verdict"],
        met=bool(status.get("met")))


def close_target(data: dict, desc: dict, target_id: str, *, actor: str = "",
                 reason: str = "", acknowledge: bool = False,
                 fields: Optional[dict] = None,
                 reference_shown: bool = True) -> dict:
    rec = find_target(data, desc, target_id)
    if rec is None:
        raise TargetEngineError(f"target が見つかりません: {target_id}")
    cfg = completion_check_config(desc)
    fields = fields or {}
    if not cfg:
        if fields:
            raise TargetEngineError(
                f"記述子 '{desc.get('kind')}' は照合 (completion_check) を宣言して"
                f"いないため close 時に書ける field がありません "
                f"(--field は beacon target advance で指定してください)")
        work_model.mark_done(rec, actor=actor, reason=reason,
                             acknowledge=acknowledge, verb="target close")
        return rec

    unknown = [k for k in fields if k != cfg["verdict_field"]]
    if unknown:
        raise TargetEngineError(
            f"close 時に指定できるのは照合結果 '{cfg['verdict_field']}' だけです "
            f"(受領: {', '.join(sorted(unknown))})。ほかの field は "
            f"beacon target advance で記録してください")

    terminals = td.terminal_phase_keys(desc)
    if not terminals:
        raise TargetEngineError(
            f"{target_id}: 記述子 '{desc.get('kind')}' は照合 (completion_check) を"
            f"宣言していますが終端 (terminal) phase がありません。照合を掛ける場所が"
            f"無いため終わらせられません — 記述子の宣言を直してください "
            f"(ms-146 e-5336)")
    if not is_terminal_phase(desc, current_phase(rec)):
        _cur = current_phase(rec) or "(未設定)"
        _how = (f"--to {terminals[0]}" if len(terminals) == 1
                else f"--to <{' | '.join(terminals)} のどれか>")
        raise TargetEngineError(
            f"{target_id}: まだ最終フェーズに居ないため終わらせられません "
            f"(現在: '{_cur}' / 最終: "
            f"{' / '.join(terminals)})。\n"
            f"  先に beacon target advance --class {desc.get('kind')} "
            f"{target_id} {_how} で照合を通してください "
            f"(ms-146 e-5336)")

    status = require_completion_check(desc, rec, target_id, incoming=fields,
                                      reference_shown=reference_shown)
    if cfg["verdict_field"] in fields:
        rec[cfg["verdict_field"]] = fields[cfg["verdict_field"]]
        record_completion_check(rec, status, actor=actor, reason=reason)
    work_model.mark_done(rec, actor=actor, reason=reason,
                         acknowledge=acknowledge, verb="target close")
    return rec


def _apply_child_fields(declared: list, item: dict, fields: dict, *,
                        what: str, kind: str) -> None:
    visible = {(f.get("key") or "").strip()
               for f in declared if isinstance(f, dict)}
    visible.discard("")
    by_key = {(f.get("key") or "").strip(): f
              for f in declared if isinstance(f, dict)}
    for key in fields:
        if key not in visible:
            detail = (f"この arm で有効: {', '.join(sorted(visible))}" if visible
                      else f"記述子 '{kind}' は {what} の field を宣言していません")
            raise TargetEngineError(
                f"{what} に未知の field '{key}' です ({detail})")
        problem = td.check_field_value(by_key.get(key) or {}, fields[key])
        if problem:
            raise TargetEngineError(f"{what}: {problem}")
    for f in declared:
        if not isinstance(f, dict) or not f.get("required"):
            continue
        key = (f.get("key") or "").strip()
        val = fields[key] if key in fields else item.get(key)
        if not (val or "") and val not in (0, False):
            raise TargetEngineError(
                f"{what} には必須 field '{key}' "
                f"({f.get('label') or key}) が必要です "
                f"(--field {key}=... で指定してください)")
    for key, val in fields.items():
        item[key] = val


def list_work_items(rec: dict) -> list:
    got = rec.get(WORK_ITEMS_KEY) if isinstance(rec, dict) else None
    return got if isinstance(got, list) else []


def add_work_item(data: dict, desc: dict, target_id: str, description: str, *,
                  fields: Optional[dict] = None, actor: str = "",
                  at: str = "") -> dict:
    if not (description or "").strip():
        raise TargetEngineError("WorkItem の description は必須です")
    rec = find_target(data, desc, target_id)
    if rec is None:
        raise TargetEngineError(f"target が見つかりません: {target_id}")
    new_id = work_base.next_suffixed_id(
        work_model.collect_ids(list_work_items(rec)),
        f"{rec.get('id', target_id)}-w")
    item = work_model.new_work_item(new_id, description, created_at=at)
    if actor:
        item["created_by"] = actor
    _apply_child_fields(td.work_item_fields(desc), item, fields or {},
                        what="WorkItem", kind=desc.get("kind", ""))
    rec.setdefault(WORK_ITEMS_KEY, []).append(item)
    return item


def complete_work_item(data: dict, desc: dict, target_id: str, item_id: str, *,
                       actor: str = "", reason: str = "",
                       acknowledge: bool = False) -> dict:
    rec = find_target(data, desc, target_id)
    if rec is None:
        raise TargetEngineError(f"target が見つかりません: {target_id}")
    item = work_model.find_by_id(list_work_items(rec), (item_id or "").strip())
    if item is None:
        raise TargetEngineError(
            f"WorkItem が見つかりません: {item_id} (target {target_id})")
    work_model.mark_done(item, actor=actor, reason=reason,
                         acknowledge=acknowledge, verb="target work-item done")
    return item


def cancel_work_item(data: dict, desc: dict, target_id: str, item_id: str, *,
                     actor: str = "", reason: str = "",
                     acknowledge: bool = False) -> dict:
    rec = find_target(data, desc, target_id)
    if rec is None:
        raise TargetEngineError(f"target が見つかりません: {target_id}")
    item = work_model.find_by_id(list_work_items(rec), (item_id or "").strip())
    if item is None:
        raise TargetEngineError(
            f"WorkItem が見つかりません: {item_id} (target {target_id})")
    if work_model.is_cancelled(item):
        raise TargetEngineError(
            f"WorkItem '{item_id}' は既に取り消し済みです")
    work_base.stamp_cancel(item, reason=reason, actor=actor,
                           acknowledge=acknowledge,
                           verb="target work-item cancel")
    return item


def list_evidence(rec: dict) -> list:
    got = rec.get(EVIDENCE_KEY) if isinstance(rec, dict) else None
    return got if isinstance(got, list) else []


def add_evidence(data: dict, desc: dict, target_id: str, *, summary: str = "",
                 linked_id: str = "", fields: Optional[dict] = None,
                 actor: str = "", at: str = "", tool: str = "") -> dict:
    rec = find_target(data, desc, target_id)
    if rec is None:
        raise TargetEngineError(f"target が見つかりません: {target_id}")
    linked = (linked_id or "").strip()
    if linked and work_model.find_by_id(list_work_items(rec), linked) is None:
        raise TargetEngineError(
            f"指定された WorkItem '{linked}' が見つかりません "
            f"(target {target_id} の work-item list で確認してください)")
    new_id = work_base.next_suffixed_id(
        work_model.collect_ids(list_evidence(rec)),
        f"{rec.get('id', target_id)}-ev")
    ev = work_model.new_evidence(new_id, linked_id=linked, created_at=at)
    if summary:
        ev["summary"] = summary
    if actor:
        ev["created_by"] = actor
    if tool:
        ev["tool"] = tool
    _apply_child_fields(td.evidence_fields(desc), ev, fields or {},
                        what="Evidence", kind=desc.get("kind", ""))
    rec.setdefault(EVIDENCE_KEY, []).append(ev)
    return ev


SPLIT_FROM_KEY = "split_from"


def split_target(data: dict, desc: dict, origin_id: str, *, label: str,
                 fields=None, actor: str = "", at: str = "") -> dict:
    origin = find_target(data, desc, origin_id)
    if origin is None:
        raise TargetEngineError(f"target が見つかりません: {origin_id}")
    inherited = {}
    for f in td.base_fields(desc):
        key = (f.get("key") or "").strip()
        if not key:
            continue
        val = origin.get(key)
        if val not in (None, "") or val in (0, False):
            inherited[key] = val
    inherited.update(fields or {})
    rec = create_target(data, desc, label=label, fields=inherited, actor=actor,
                        at=at)
    rec[SPLIT_FROM_KEY] = origin.get("id", origin_id)
    return rec


def purge_target(data: dict, desc: dict, target_id: str) -> dict:
    coll = _collection(data, desc)
    want = (target_id or "").strip()
    id_field = (desc.get("decomposition") or {}).get("id_field", "id")
    for i, rec in enumerate(coll):
        if isinstance(rec, dict) and (rec.get(id_field) or "").strip() == want:
            return coll.pop(i)
    raise TargetEngineError(
        f"target が見つかりません: {target_id} "
        f"(class={desc.get('kind')})")


def set_ball(data: dict, desc: dict, target_id: str, ball: str, *,
             actor: str = "", reason: str = "") -> dict:
    rec = find_target(data, desc, target_id)
    if rec is None:
        raise TargetEngineError(f"target が見つかりません: {target_id}")
    want = "" if (ball or "").strip().lower() in ("none", "") else ball.strip()
    if want and want not in work_model.VALID_BALL:
        raise TargetEngineError(
            f"未知の ball '{ball}' です "
            f"(有効: {work_model.BALL_SELF} / {work_model.BALL_COUNTERPART} / none)")
    old = rec.get(BALL_KEY, "")
    rec[BALL_KEY] = want
    history = rec.setdefault("phase_history", [])
    work_base.record_audit_event(history, kind="ball_change", actor=actor,
                                 reason=reason, **{"from": old, "to": want})
    return rec


def _num(value) -> float:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return 0.0


def budget_status(desc: dict, rec: dict) -> dict:
    cfg = desc.get("budget_tracking")
    if not isinstance(cfg, dict) or not isinstance(rec, dict):
        return {}
    spend_key = (cfg.get("evidence_spend_field") or "").strip()
    item_key = (cfg.get("work_item_budget_field") or "").strip()
    target_key = (cfg.get("target_budget_field") or "").strip()

    spent_by_item: dict = {}
    spent_total = 0.0
    for ev in list_evidence(rec):
        if not isinstance(ev, dict) or not spend_key:
            continue
        amount = _num(ev.get(spend_key))
        if not amount:
            continue
        spent_total += amount
        linked = (ev.get("linked_id") or "").strip()
        if linked:
            spent_by_item[linked] = spent_by_item.get(linked, 0.0) + amount

    items = []
    for it in list_work_items(rec):
        if not isinstance(it, dict) or work_model.is_cancelled(it):
            continue
        budget = _num(it.get(item_key)) if item_key else 0.0
        spent = spent_by_item.get(it.get("id"), 0.0)
        items.append({"id": it.get("id"),
                      "description": it.get("description", ""),
                      "budget": budget, "spent": spent,
                      "over": bool(budget) and spent > budget})

    target_budget = _num(rec.get(target_key)) if target_key else 0.0
    return {
        "target_budget": target_budget,
        "spent_total": spent_total,
        "over_target": bool(target_budget) and spent_total > target_budget,
        "items": items,
        "over_items": [i for i in items if i["over"]],
    }


def is_over_budget(desc: dict, rec: dict) -> bool:
    status = budget_status(desc, rec)
    if not status:
        return False
    return bool(status["over_target"] or status["over_items"])


def stall_status(desc: dict, rec: dict) -> dict:
    cfg = desc.get("stall_signal")
    if not isinstance(cfg, dict) or not isinstance(rec, dict):
        return {}
    field = (cfg.get("evidence_field") or "").strip()
    marker = cfg.get("value")
    if not field or marker in (None, ""):
        return {}
    try:
        threshold = int(cfg.get("threshold") or 2)
    except (TypeError, ValueError):
        threshold = 2
    threshold = max(1, threshold)

    streak = 0
    for ev in reversed(list_evidence(rec)):
        if not isinstance(ev, dict):
            continue
        val = ev.get(field)
        if val in (None, ""):
            continue
        if str(val) == str(marker):
            streak += 1
            continue
        break
    return {"field": field, "value": marker, "threshold": threshold,
            "streak": streak, "stalled": streak >= threshold}


def stop_signals(desc: dict, rec: dict) -> list:
    out: list = []
    budget = budget_status(desc, rec)
    if budget:
        if budget["over_target"]:
            out.append({
                "kind": "budget_target",
                "message": (f"宣言した時間予算 {budget['target_budget']:g}h に対し "
                            f"{budget['spent_total']:g}h 使っています")})
        for item in budget["over_items"]:
            out.append({
                "kind": "budget_work_item",
                "message": (f"[{item['id']}] {item['description']} が "
                            f"予算 {item['budget']:g}h に対し "
                            f"{item['spent']:g}h 使っています")})
    stall = stall_status(desc, rec)
    if stall and stall["stalled"]:
        out.append({
            "kind": "stall",
            "message": (f"直近の証跡が {stall['streak']} 回連続で "
                        f"「{stall['value']}」です")})
    return out


def infer_next_move(desc: dict, rec: dict) -> str:
    if not isinstance(rec, dict):
        return ""
    if work_model.is_done(rec) or work_model.is_cancelled(rec):
        return ""
    for w in list_work_items(rec):
        if work_model.is_open(w):
            return f"WorkItem を進める: {w.get('description', '')}".rstrip()
    phases = td.phase_keys(desc)
    cur = current_phase(rec)
    if phases and cur in phases:
        if is_terminal_phase(desc, cur):
            return f"完了する (beacon target close --class {desc.get('kind', '')})"
        nxt = next_phase_after(desc, rec)
        if not nxt:
            return ""
        label = (td.get_phase(desc, nxt) or {}).get("label") or nxt
        return f"次フェーズへ進める: {label}"
    return ""


def project_target(desc: dict, rec: dict) -> dict:
    items = [w for w in list_work_items(rec)
             if not work_model.is_cancelled(w)]
    total = len(items)
    done = sum(1 for w in items if work_model.is_done(w))
    return {
        "id": rec.get("id", ""),
        "label": work_model.target_label(rec),
        "status": work_model.work_item_status(rec) or "todo",
        "kind": rec.get("kind") or desc.get("kind", ""),
        "work_items_total": total,
        "work_items_done": done,
        "detail": {
            "phase": current_phase(rec),
            "type": desc.get("type", ""),
            "who_has_the_ball": work_model.normalize_ball(rec.get(BALL_KEY, "")),
            "next_move": infer_next_move(desc, rec),
            "evidence_total": len(list_evidence(rec)),
            "stop_signals": stop_signals(desc, rec),
            "split_from": rec.get(SPLIT_FROM_KEY, ""),
        },
    }
