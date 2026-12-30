from __future__ import annotations

import core
import sales_entities
import backoffice_seed
import work_base
import work_model as _wm
import target_descriptor as _td
import target_engine as _te
import target_state as _tstate


DEFAULT_PROFESSION = "dev"

_PROFESSION_ALIASES = {"back-office": "backoffice"}


def normalize_profession(profession: str | None) -> str:
    prof = (profession or "").strip().lower() or DEFAULT_PROFESSION
    return _PROFESSION_ALIASES.get(prof, prof)


def _descriptors_owned_by(data: dict) -> list:
    return [d for d in effective_descriptors(data) if isinstance(d, dict)]


def resolve_profession(data: dict) -> str:
    return normalize_profession(data.get("profession"))


def build_new_project(name: str, objective: str, profession: str, *,
                      retro_day: str = "monday",
                      disclosure_policy: dict | None = None) -> dict:
    profession = normalize_profession(profession)
    if profession == "sales":
        data = sales_entities.build_sales_project(
            name, objective, retro_day=retro_day,
            disclosure_policy=disclosure_policy)
    elif profession == "backoffice":
        data = backoffice_seed.build_backoffice_project(
            name, objective, retro_day=retro_day,
            disclosure_policy=disclosure_policy)
    elif profession == "dev":
        data = {
            "name": name,
            "objective": objective,
            "profession": "dev",
            "milestones": [],
            "retro_day": retro_day,
            "disclosure_policy": disclosure_policy,
        }
    else:
        data = {
            "name": name,
            "objective": objective,
            "profession": profession,
            "milestones": [],
            "target_classes": [],
            "retro_day": retro_day,
            "disclosure_policy": disclosure_policy,
        }
    data["adopted_target_classes"] = _td.profession_adopted_kinds(profession)
    data.setdefault("objective", objective)
    data.setdefault("summary", "")
    return data


def profession_next_hint(profession: str) -> str:
    prof = normalize_profession(profession)
    entry = _PROFESSION_FRONT_DOOR.get(prof)
    if entry is not None:
        return entry["next_hint"]
    return ("beacon target-class add --kind <種類> --label <名前> "
            f"--profession {prof} --type single-shot "
            "--id-prefix <pfx-> --collection <coll>")


def init_display(profession: str) -> dict:
    prof = normalize_profession(profession)
    next_hint = "Next: " + profession_next_hint(prof)
    entry = _PROFESSION_FRONT_DOOR.get(prof)
    if entry is not None:
        return {"schema_label": entry["schema_label"], "next_hint": next_hint}
    return {
        "schema_label": f"profession = {prof} (記述子で定義: target-class 未登録)",
        "next_hint": next_hint,
    }


def effective_descriptors(data: dict | None) -> list:
    data = data or {}
    if _td.load_adopted_kinds(data) is not None:
        return _td.resolve_adopted_descriptors(data) + _td.load_descriptors(data)
    prof = resolve_profession(data)
    return _td.profession_default_descriptors(prof) + _td.load_descriptors(data)


def effective_get_descriptor(data: dict | None, kind: str) -> dict | None:
    want = (kind or "").strip()
    if not want:
        return None
    for desc in effective_descriptors(data):
        if isinstance(desc, dict) and (desc.get("kind") or "").strip() == want:
            return desc
    return None


PROJECTION_ADAPTERS = {
    "dev": core.project_targets,
    "sales": sales_entities.project_targets,
}


def project_targets(data: dict) -> list:
    prof = resolve_profession(data)
    rows: list = []
    adapter = PROJECTION_ADAPTERS.get(prof)
    if adapter is not None:
        rows.extend(adapter(data))
    adapter_covered = set(PROFESSION_ADAPTER_KINDS.get(prof, ())) \
        if adapter is not None else set()
    for desc in _descriptors_owned_by(data):
        if (desc.get("kind") or "").strip() in adapter_covered:
            continue
        for rec in _te.list_targets(data, desc):
            if _wm.is_cancelled(rec):
                continue
            rows.append(_te.project_target(desc, rec))
    if not rows and adapter is None:
        rows = core.project_targets(data)
    return rows


def project_target_count(data: dict) -> int:
    try:
        return len(project_targets(data))
    except (TypeError, KeyError, AttributeError, ValueError):
        return 0


def stop_signal_rows(data: dict) -> list:
    rows: list = []
    for desc in _descriptors_owned_by(data):
        for rec in _te.list_targets(data, desc):
            if _wm.is_cancelled(rec) or _wm.is_done(rec):
                continue
            signals = _te.stop_signals(desc, rec)
            if not signals:
                continue
            rows.append({
                "id": rec.get("id", ""),
                "label": _wm.target_label(rec),
                "kind": rec.get("kind") or desc.get("kind", ""),
                "signals": signals,
            })
    return rows


def resolve_deliverable(data: dict | None, kind: str) -> dict | None:
    want = (kind or "").strip()
    if not want:
        return None
    builtin = _tstate.BUILTIN_TARGET_CLASSES.get(want)
    if builtin is not None:
        return _td.normalize_deliverable(builtin.get("deliverable"))
    desc = effective_get_descriptor(data, want)
    if desc is not None:
        return _td.deliverable_projection(desc)
    return None


def project_deliverables(data: dict) -> list:
    if data is None:
        return []
    out: list = []
    for kind in owned_target_classes(data):
        proj = resolve_deliverable(data, kind)
        if proj is not None:
            out.append({"target_class": kind, **proj})
    return out


CLASS_MILESTONE = "milestone"
assert CLASS_MILESTONE in _tstate.BUILTIN_TARGET_CLASSES, \
    "CLASS_MILESTONE drifted from target_state.BUILTIN_TARGET_CLASSES"


def deliverable_bearing_classes(data: dict) -> list:
    return [d["target_class"] for d in project_deliverables(data)]


def _changelog_via_milestone(data: dict, target_id: str, *, arm: str,
                             collection: str, kind: str, description: str,
                             source: str, date: str, revision_id: str,
                             url: str, hash: str, progress: str,
                             tool: str = "") -> dict:
    if collection != "milestones":
        return {"recorded": False, "reason": f"{kind or 'unknown'}-changelog-misrouted"}
    if core.resolve_recordable_milestone(data, target_id) is None:
        return {"recorded": False, "reason": "no-milestone"}
    result = core.save_entry(data, ms_id=target_id, description=description,
                             source=source, date=date, url=url,
                             revision_id=revision_id, hash=hash,
                             progress=progress, tool=tool)
    return {"recorded": True, "target": result.get("milestone", target_id),
            "result": result}


def _changelog_via_plain(data: dict, target_id: str, *, arm: str, collection: str,
                         kind: str, description: str, source: str, date: str,
                         revision_id: str, url: str, hash: str,
                         progress: str, tool: str = "") -> dict:
    now = date or work_base.now_iso()
    for record in data.get(collection, []) or []:
        if record.get("id") == target_id:
            meta = {"source": source}
            if revision_id:
                meta["revision_id"] = revision_id
            if tool:
                meta["tool"] = tool
            record.setdefault(arm, []).append({
                "id": core.next_entry_id(data),
                "type": "save",
                "description": description,
                "status": "done",
                "created_at": now,
                "done_at": now,
                "meta": meta,
            })
            return {"recorded": True, "target": target_id}
    return {"recorded": False, "reason": f"{kind or 'unknown'}-not-found"}


_CHANGELOG_RECORDERS = {
    "milestone": _changelog_via_milestone,
    "plain": _changelog_via_plain,
}


def record_target_entry(data: dict, target_id: str = "", *, description: str,
                        source: str = "auto", date: str = "",
                        revision_id: str = "", url: str = "", hash: str = "",
                        progress: str = "", tool: str = "") -> dict:
    if not target_id:
        if core.resolve_recordable_milestone(data, "") is None:
            return {"recorded": False, "reason": "no-milestone"}
        result = core.save_entry(data, ms_id="", description=description,
                                 source=source, date=date, url=url,
                                 revision_id=revision_id, hash=hash,
                                 progress=progress, tool=tool)
        return {"recorded": True, "target": result.get("milestone", ""),
                "result": result}
    kind = narrowing_kind_for_ref(target_id, data) or _wm.target_kind(target_id)
    decl = changelog_recorder_for(data, kind)
    if decl is None:
        return {"recorded": False, "reason": f"{kind or 'unknown'}-no-changelog"}
    return _CHANGELOG_RECORDERS[decl["recorder"]](
        data, target_id, arm=decl["arm"], collection=decl["collection"], kind=kind,
        description=description, source=source, date=date,
        revision_id=revision_id, url=url, hash=hash, progress=progress, tool=tool)


_HARD_VALIDATED_COLLECTION = {
    "account": "accounts",
    "opportunity": "opportunities",
    "acquisition": "acquisitions",
}


def is_valid_link_target(data: dict, target_id: str) -> bool:
    kind = _wm.target_kind(target_id or "")
    coll = _HARD_VALIDATED_COLLECTION.get(kind)
    if not coll:
        return True
    return (target_id or "") in {x.get("id") for x in data.get(coll, [])}


_PROFESSION_FRONT_DOOR: dict = {
    "dev": {
        "schema_label": "",
        "next_hint": "beacon milestone add",
        "vision_role": "何を作り、誰をどんな状態にするか — プロダクトの北極星"
                       "（セッションをまたいで判断の基準になるゴール宣言）",
        "ask": [
            {
                "key": "objective",
                "label": "プロジェクトの大目的",
                "help": "このプロジェクトで最終的に何を実現したいですか？"
                        "「何を作るか」ではなく「誰がどんな状態になるか」で。",
                "required": True,
            },
            {
                "key": "target",
                "label": "ターゲット（任意）",
                "help": "誰のためのプロダクトか。空でも OK、後で /beacon-vision で深掘りできます。",
                "required": False,
            },
            {
                "key": "non_goals",
                "label": "やらないこと（任意）",
                "help": "スコープ外を先に決めておくと迷子になりにくい。空でも OK。",
                "required": False,
            },
        ],
    },
    "sales": {
        "schema_label": "profession = sales (営業スキーマ: opportunities / accounts)",
        "next_hint": "beacon account add / beacon opportunity add",
        "vision_role": "営業の狙い — 対象顧客・注力領域・達成したい成果"
                       "（商談を前に進める判断の基準）",
        "ask": [
            {
                "key": "objective",
                "label": "この営業活動のゴール",
                "help": "何を達成したいですか？（例: 対象市場での売上・獲得件数・"
                        "開拓したい顧客層）。プロダクトの作り込みではなく営業成果で。",
                "required": True,
            },
            {
                "key": "focus",
                "label": "注力領域（任意）",
                "help": "どの顧客層・商材・地域に注力するか。空でも OK。",
                "required": False,
            },
        ],
    },
    "backoffice": {
        "schema_label": "profession = backoffice (記述子で定義: 契約 / 評価 / "
                        "月次決算 / 勤怠ウォッチ)",
        "next_hint": "beacon target create --class contract --label <名前> "
                     "--field counterparty=<相手方>",
        "vision_role": "担当業務の範囲と目的 — 何を回し、何を守るか",
        "ask": [
            {
                "key": "objective",
                "label": "この業務の目的",
                "help": "担当する業務で何を成立させたいか（例: 契約・評価・月次決算を"
                        "滞りなく回す）。プロダクト開発ではなく業務運営の言葉で。",
                "required": True,
            },
            {
                "key": "scope",
                "label": "対象業務（任意）",
                "help": "扱う業務領域（契約 / 評価 / 月次決算 / 勤怠 等）。空でも OK。",
                "required": False,
            },
        ],
    },
}

_GENERIC_ONBOARDING_PLAN: dict = {
    "vision_role": "この職種の目的 — 何を前に進めるための場か",
    "ask": [
        {
            "key": "objective",
            "label": "この職種のゴール",
            "help": "この職種で何を達成したいか（あなたの言葉で 1 行）。",
            "required": True,
        },
    ],
}


def onboarding_plan(profession: str) -> dict:
    prof = normalize_profession(profession)
    plan = _PROFESSION_FRONT_DOOR.get(prof, _GENERIC_ONBOARDING_PLAN)
    return {
        "profession": prof,
        "vision_role": plan["vision_role"],
        "ask": [dict(f) for f in plan["ask"]],
        "next_hint": profession_next_hint(prof),
    }


PROFESSION_ADAPTER_KINDS = {
    "dev": ("milestone", "operation"),
    "sales": ("opportunity", "account", "acquisition"),
}

_TARGET_CLASS_ADD_HINT = {
    "milestone": "beacon milestone add",
    "operation": "beacon operation open",
    "opportunity": "beacon opportunity add",
    "account": "beacon account add",
    "acquisition": "beacon acquisition add",
}


class TargetClassProfessionError(ValueError):
    pass


def owned_target_classes(data: dict) -> tuple:
    out: list = []
    for desc in _descriptors_owned_by(data):
        kind = (desc.get("kind") or "").strip()
        if kind and kind not in out:
            out.append(kind)
    return tuple(out)


def target_class_owner(kind: str, data: dict | None = None) -> str:
    for prof, kinds in PROFESSION_ADAPTER_KINDS.items():
        if kind in kinds:
            return prof
    if data is not None:
        for desc in effective_descriptors(data):
            if isinstance(desc, dict) and (desc.get("kind") or "").strip() == kind:
                return (desc.get("profession") or "").strip().lower()
    return ""


def assert_target_class_owned(data: dict, kind: str) -> None:
    prof = resolve_profession(data)
    owned = owned_target_classes(data)
    if kind in owned:
        return
    owner = target_class_owner(kind, data)
    owned_hints = " / ".join(
        _TARGET_CLASS_ADD_HINT.get(k, f"beacon target create --class {k}")
        for k in owned)
    owner_note = f"{owner} 職種の対象" if owner else "別職種の対象"
    raise TargetClassProfessionError(
        f"'{kind}' は{owner_note}です。このプロジェクトの職種は '{prof}' なので作成できません "
        f"(職種はそれぞれ自分の対象だけを持ちます)。\n"
        f"  '{prof}' で作れる対象: {', '.join(owned) if owned else '(なし)'}\n"
        f"  使うコマンド: {owned_hints or '(なし)'}")


TARGET_COLLECTIONS = tuple(
    c["collection"] for c in _tstate.BUILTIN_TARGET_CLASSES.values()
    if c["aggregatable"])


def target_collections(data: dict | None = None) -> tuple:
    out = list(TARGET_COLLECTIONS)
    for desc in effective_descriptors(data):
        if not isinstance(desc, dict):
            continue
        if desc.get("aggregatable") is False:
            continue
        coll = (desc.get("collection") or "").strip()
        if coll and coll not in out:
            out.append(coll)
    return tuple(out)


def iter_target_records(data: dict) -> list:
    records = []
    for coll in target_collections(data):
        records.extend(data.get(coll, []) or [])
    return records


def resolve_worked_targets(
    data: dict,
    *,
    entry_target_ids: list | None = None,
    fork_target_id: str = "",
) -> dict:
    entries = [t for t in dict.fromkeys(entry_target_ids or []) if t]
    fork_tid = (fork_target_id or "").strip()
    if fork_tid:
        known = {r.get("id") for r in iter_target_records(data) if r.get("id")}
        if fork_tid in known:
            ordered = [fork_tid] + [t for t in entries if t != fork_tid]
            return {"target_ids": ordered, "target_source": "fork"}
    if entries:
        return {"target_ids": entries, "target_source": "inferred"}
    active = [r.get("id") for r in iter_target_records(data)
              if r.get("status") == "in_progress" and r.get("id")]
    active = [t for t in dict.fromkeys(active) if t]
    if active:
        return {"target_ids": active, "target_source": "active"}
    return {"target_ids": [], "target_source": "none"}


_CLAIM_SECONDARY_COLLECTIONS = ("acquisitions",)


def claim_target_collections(data: dict | None = None) -> tuple:
    cols = [tc["collection"]
            for tc in profession_manifest(data or {})["target_classes"]]
    for extra in _CLAIM_SECONDARY_COLLECTIONS:
        if extra not in cols:
            cols.append(extra)
    return tuple(cols)


def claim_target_kinds(data: dict | None = None) -> tuple:
    out: list = []
    for coll in claim_target_collections(data):
        kind = collection_kind(data, coll, include_non_aggregatable=True)
        if kind and kind not in out:
            out.append(kind)
    return tuple(out)


def canonical_claim_kind(token: str, data: dict | None = None) -> str:
    tok = (token or "").strip().lower()
    if not tok:
        return ""
    claimable = set(claim_target_kinds(data))
    if tok in claimable:
        return tok
    prefixes: dict = {}
    for pfx in _wm.known_target_prefixes():
        k = _wm.target_kind(pfx + "0")
        if k:
            prefixes.setdefault(pfx.rstrip("-"), k)
    for kind, pfx in narrowing_id_prefixes(data).items():
        prefixes.setdefault(pfx.rstrip("-"), kind)
    kind = prefixes.get(tok)
    return kind if kind in claimable else ""


TARGET_DECOMPOSITION = {
    "milestones":    {"id_field": "id", "arms": ("entries",)},
    "opportunities": {"id_field": "id", "arms": ("activities", "communications")},
    "accounts":      {"id_field": "id", "arms": ("nurturings", "communications")},
    "acquisitions":  {"id_field": "id", "arms": ()},
}


def target_decomposition(data: dict | None = None) -> dict:
    merged = dict(TARGET_DECOMPOSITION)
    for desc in effective_descriptors(data):
        if not isinstance(desc, dict):
            continue
        coll = (desc.get("collection") or "").strip()
        if not coll or coll in merged:
            continue
        dec = desc.get("decomposition") or {}
        merged[coll] = {
            "id_field": dec.get("id_field", "id"),
            "arms": tuple(dec.get("arms") or ()),
        }
    return merged


def target_child_tables(data: dict | None = None) -> tuple:
    seen: list = []
    for spec in target_decomposition(data).values():
        for arm in spec["arms"]:
            if arm not in seen:
                seen.append(arm)
    return tuple(seen)


_ARM_ROLES = {
    c["collection"]: c["arm_roles"]
    for c in _tstate.BUILTIN_TARGET_CLASSES.values() if c["aggregatable"]
}

_COLLECTION_KIND = {
    c["collection"]: c["kind"]
    for c in _tstate.BUILTIN_TARGET_CLASSES.values() if c["aggregatable"]
}


def collection_kind(data: dict | None, collection: str, *,
                    include_non_aggregatable: bool = False) -> str:
    if include_non_aggregatable:
        for c in _tstate.BUILTIN_TARGET_CLASSES.values():
            if c["collection"] == collection:
                return c["kind"]
    kind = _COLLECTION_KIND.get(collection, "")
    if kind:
        return kind
    for desc in effective_descriptors(data):
        if isinstance(desc, dict) \
                and (desc.get("collection") or "").strip() == collection:
            return (desc.get("kind") or "").strip()
    return ""


def non_claimable_protocol_kinds(data: dict | None = None) -> tuple:
    import claims
    return tuple(sorted(k for k in claims.valid_target_kinds()
                        if not canonical_claim_kind(k, data)))


def _arm_roles_for(data: dict | None, collection: str) -> dict:
    seed = _ARM_ROLES.get(collection)
    if seed is not None:
        cl = seed.get("changelog")
        return {
            "work_item_arm": dict(seed["work_item_arm"])
            if seed["work_item_arm"] else None,
            "evidence_arms": [dict(a) for a in seed["evidence_arms"]],
            "changelog": dict(cl) if cl else None,
        }
    for desc in effective_descriptors(data):
        if isinstance(desc, dict) \
                and (desc.get("collection") or "").strip() == collection:
            return _td.arm_roles(desc)
    return {"work_item_arm": None, "evidence_arms": [], "changelog": None}


def profession_manifest(data: dict, profession: str | None = None) -> dict:
    prof = (profession or resolve_profession(data)) if data is not None \
        else DEFAULT_PROFESSION
    decomposition = target_decomposition(data)
    narrowing = set(all_narrowing_kinds(data))
    prefixes = narrowing_id_prefixes(data)
    target_classes = []
    for collection in target_collections(data):
        spec = decomposition.get(collection, {"id_field": "id", "arms": ()})
        arms = tuple(spec.get("arms") or ())
        kind = collection_kind(data, collection)
        roles = _arm_roles_for(data, collection)
        model = _tstate.state_model_for(data, kind)
        target_classes.append({
            "kind": kind,
            "collection": collection,
            "id_field": spec.get("id_field", "id"),
            "id_prefix": prefixes.get(kind, ""),
            "narrowing": kind in narrowing,
            "arms": arms,
            "work_item_arm": roles["work_item_arm"],
            "evidence_arms": roles["evidence_arms"],
            "changelog": roles["changelog"],
            "phase_ball": _tstate.derive_phase_ball(model),
            "state_model": _tstate.public_state_model(model),
        })
    return {"profession": prof, "target_classes": target_classes}


def target_class(data: dict, kind: str) -> dict:
    classes = profession_manifest(data)["target_classes"]
    for tc in classes:
        if tc["kind"] == kind:
            return tc
    valid = [tc["kind"] for tc in classes]
    raise ValueError(
        f"No target-class {kind!r} in this project's profession "
        f"(valid kinds: {valid})")


def next_target_id(data: dict, kind: str) -> str:
    tc = target_class(data, kind)
    id_field = tc.get("id_field", "id")
    ids = [rec.get(id_field, "") for rec in data.get(tc["collection"], []) or []]
    return work_base.next_suffixed_id(ids, tc["id_prefix"])


def create_target(data: dict, kind: str, *, label: str,
                  status: str = "", created_at: str = "", created_by: str = "",
                  assignee: str = "", stamp_created_by: bool = True,
                  **extra) -> dict:
    tc = target_class(data, kind)
    collection = tc["collection"]
    target_id = next_target_id(data, kind)
    id_field = tc.get("id_field", "id")
    if any(rec.get(id_field) == target_id
           for rec in data.get(collection, []) or []):
        raise ValueError(
            f"Target ID collision: {target_id} already exists in "
            f"{collection!r}. Corrupted ids — run `beacon doctor`.")
    rec = _wm.new_target(
        target_id, label, status=status or _wm.TODO_STATUS,
        created_at=created_at, created_by=created_by, assignee=assignee, **extra)
    if not stamp_created_by:
        rec.pop("created_by", None)
    data.setdefault(collection, []).append(rec)
    return rec


def _find_in_entry_list(entries: list, entry_id: str, target: dict):
    for i, entry in enumerate(entries):
        if entry.get("id") == entry_id:
            return (target, entries, entry, i)
        hit = _find_in_entry_list(entry.get("entries", []) or [], entry_id, target)
        if hit:
            return hit
    return None


def find_target_entry(data: dict, entry_id: str):
    for tc in profession_manifest(data)["target_classes"]:
        arm = (tc.get("work_item_arm") or {}).get("arm")
        if not arm:
            continue
        for target in data.get(tc["collection"], []) or []:
            hit = _find_in_entry_list(target.get(arm, []) or [], entry_id, target)
            if hit:
                return hit
    return None


def set_entry_state(data: dict, entry_id: str, status: str, *,
                    at: str = "", actor: str = "",
                    reason: str = "", outcome: str = "",
                    acknowledge: bool = False,
                    ac_verdicts: list = None, ac_waive: str = "",
                    ac_flag_names: tuple = (),
                    verb: str = "done") -> tuple[dict, dict]:
    hit = find_target_entry(data, entry_id)
    if not hit:
        raise ValueError(f"Entry not found: {entry_id}")
    target, _arm_list, entry, _idx = hit
    if status == _wm.DONE_STATUS:
        _wm.mark_done(entry, at=at, actor=actor, reason=reason, outcome=outcome,
                      acknowledge=acknowledge, ac_verdicts=ac_verdicts,
                      ac_waive=ac_waive, ac_flag_names=ac_flag_names,
                      verb=verb)
    elif status == _wm.TODO_STATUS:
        entry["status"] = status
    else:
        raise ValueError(
            f"status must be 'todo' or 'done' (cancel has its own audit-stamped "
            f"path), got {status!r}")
    return target, entry


def update_entry(data: dict, record_id: str, **fields) -> dict:
    record = find_target(data, record_id)
    if record is None:
        hit = find_target_entry(data, record_id)
        record = hit[2] if hit else None
    if record is None:
        raise ValueError(f"Record not found: {record_id}")
    for key, value in fields.items():
        record[key] = value
    return record


def target_records(data: dict, kind: str) -> list:
    try:
        tc = target_class(data, kind)
    except ValueError:
        return []
    return data.get(tc["collection"], []) or []


_KIND_DISPLAY_LABEL = {
    "milestone": "MS",
    "task": "タスク",
    "activity": "活動",
}


def kind_display_label(data: dict | None, kind: str) -> str:
    label = _KIND_DISPLAY_LABEL.get(kind)
    if label:
        return label
    for desc in effective_descriptors(data):
        if isinstance(desc, dict) and (desc.get("kind") or "").strip() == kind:
            lbl = (desc.get("display_label")
                   or desc.get("label_jp") or "").strip()
            if lbl:
                return lbl
    return kind


def resolve_target(data: dict, target_id: str = "", *,
                   index: int | None = None) -> dict:
    records = iter_target_records(data)
    if target_id:
        matches = [r for r in records if r.get("id") == target_id]
        if not matches:
            raise ValueError(f"Target not found: {target_id}")
        if len(matches) == 1:
            if index is not None and index != 1:
                raise ValueError(
                    f"Target '{target_id}' has only 1 record but "
                    f"--index {index} was given.")
            return matches[0]
        if index is None:
            raise ValueError(
                f"Ambiguous target '{target_id}': {len(matches)} records exist "
                f"(data corruption). Specify which with `--index <n>` where n is "
                f"1..{len(matches)}.")
        if index < 1 or index > len(matches):
            raise ValueError(
                f"--index {index} is out of range for '{target_id}' "
                f"(valid: 1..{len(matches)}).")
        return matches[index - 1]
    active = [r for r in records if r.get("status") == "in_progress"]
    if len(active) == 0:
        prof = resolve_profession(data)
        hint = ("beacon milestone start <ms-id>" if prof == "dev"
                else "activate an in-progress target for this project")
        raise ValueError(f"No active target. Run: {hint}")
    if len(active) > 1:
        ids = ", ".join(r.get("id", "") for r in active)
        raise ValueError(f"Multiple active targets. Specify with -m <id>: {ids}")
    return active[0]


def _scan_collection_for_id(records, id_field: str, target_id: str) -> dict | None:
    for rec in records or []:
        if isinstance(rec, dict) and rec.get(id_field) == target_id:
            return rec
    return None


def find_target(data: dict, target_id: str, kind: str | None = None) -> dict | None:
    if kind:
        try:
            tc = target_class(data, kind)
        except ValueError:
            return None
        return _scan_collection_for_id(
            data.get(tc["collection"], []), tc.get("id_field", "id"), target_id)
    prefix_kind = _wm.target_kind(target_id)
    tc = None
    if prefix_kind:
        try:
            tc = target_class(data, prefix_kind)
        except ValueError:
            tc = None
    if tc is not None:
        return _scan_collection_for_id(
            data.get(tc["collection"], []), tc.get("id_field", "id"), target_id)
    decomposition = target_decomposition(data)
    for coll in target_collections(data):
        found = _scan_collection_for_id(
            data.get(coll, []),
            decomposition.get(coll, {}).get("id_field", "id"), target_id)
        if found is not None:
            return found
    return None


BUNDLE_FIELD = "bundled_target_ids"


def bundled_targets(data: dict, target) -> list:
    rec = find_target(data, target) if isinstance(target, str) else target
    if not isinstance(rec, dict):
        return []
    out: list = []
    for ref in (rec.get(BUNDLE_FIELD) or []):
        ref_id = ref if isinstance(ref, str) \
            else (ref.get("id") if isinstance(ref, dict) else "")
        ref_id = (ref_id or "").strip()
        if not ref_id:
            continue
        found = find_target(data, ref_id)
        if found is not None:
            out.append(found)
    return out


def _collect_item_ids(entries: list, out: list) -> None:
    for it in entries:
        out.append(it.get("id", ""))
        _collect_item_ids(it.get("entries", []) or [], out)


def _all_work_item_ids(data: dict) -> list:
    ids: list = []
    for tc in profession_manifest(data)["target_classes"]:
        arm = (tc.get("work_item_arm") or {}).get("arm")
        if not arm:
            continue
        for rec in data.get(tc["collection"], []) or []:
            _collect_item_ids(rec.get(arm, []) or [], ids)
    for op in data.get("operations", []) or []:
        _collect_item_ids(op.get("entries", []) or [], ids)
    return ids


_ARM_DEFAULT_ITEM_TYPE = object()


def _work_item_arm_meta(data: dict, target_id: str) -> tuple:
    tc = target_class(data, _wm.target_kind(target_id))
    wia = tc.get("work_item_arm") or {}
    return tc, wia.get("arm"), tc.get("id_field", "id")


def add_work_item(data: dict, target_id: str, *, description: str,
                  status: str = "", item_type=_ARM_DEFAULT_ITEM_TYPE,
                  **extra) -> dict:
    tc, arm, id_field = _work_item_arm_meta(data, target_id)
    if not arm:
        raise ValueError(
            f"target-class {_wm.target_kind(target_id)!r} has no work-item arm")
    wia = tc.get("work_item_arm") or {}
    target = next((r for r in data.get(tc["collection"], []) or []
                   if r.get(id_field) == target_id), None)
    if target is None:
        raise ValueError(f"Target not found: {target_id}")
    item_id = work_base.next_suffixed_id(
        _all_work_item_ids(data), wia.get("id_prefix", ""))
    resolved_type = (wia.get("item_type")
                     if item_type is _ARM_DEFAULT_ITEM_TYPE else item_type)
    item: dict = {"id": item_id, "description": description}
    if resolved_type:
        item["type"] = resolved_type
    item["status"] = status or _wm.TODO_STATUS
    item.update(extra)
    item.setdefault("created_at", work_base.now_iso())
    target.setdefault(arm, []).append(item)
    return item


def _find_work_item(data: dict, target_id: str, item_id: str) -> dict | None:
    tc, arm, id_field = _work_item_arm_meta(data, target_id)
    if not arm:
        return None
    target = next((r for r in data.get(tc.get("collection", ""), []) or []
                   if r.get(id_field) == target_id), None)
    if target is None:
        return None
    return next((it for it in target.get(arm, []) or []
                 if it.get("id") == item_id), None)


def _frontend_dev_task(data, target_id, *, description, status, author, extra):
    import core
    eid = core.task_add(data, target_id, description, author=author, **extra)
    return _find_work_item(data, target_id, eid) or {"id": eid}


def _frontend_sales_activity(data, target_id, *, description, status, author, extra):
    import sales_entities
    aid = sales_entities.activity_add(data, target_id, description,
                                      author=author, **extra)
    return _find_work_item(data, target_id, aid) or {"id": aid}


_WORK_ITEM_FRONTENDS = {
    "milestone": _frontend_dev_task,
    "opportunity": _frontend_sales_activity,
}


def add_work_item_via_frontend(data: dict, target_id: str, *, description: str,
                               status: str = "", author: dict | None = None,
                               **extra) -> dict:
    frontend = _WORK_ITEM_FRONTENDS.get(_wm.target_kind(target_id))
    if frontend is None:
        return add_work_item(data, target_id, description=description,
                             status=status, **extra)
    if status and status != _wm.TODO_STATUS:
        raise ValueError(
            f"target-class {_wm.target_kind(target_id)!r} creates work items in the "
            f"default state; status={status!r} is not settable at creation (omit it, "
            f"then update the work item to change its status)")
    return frontend(data, target_id, description=description, status=status,
                    author=author, extra=extra)


def _resolve_evidence_parent(data: dict, parent_id: str):
    container, linked_id = sales_entities.resolve_communication_target(
        data, parent_id)
    if container is None:
        return None, None, None, None
    if linked_id.startswith("act-"):
        _, node = sales_entities.find_activity(data, linked_id)
    elif linked_id.startswith("nrt-"):
        _, node = sales_entities.find_nurturing(data, linked_id)
    else:
        node = container
    return node, "communications", linked_id, container


def evidence_arm_for(data: dict, kind: str) -> str:
    for tc in profession_manifest(data)["target_classes"]:
        if tc["kind"] == kind:
            arms = tc.get("evidence_arms") or []
            return arms[0]["arm"] if arms else ""
    return ""


def changelog_recorder_for(data: dict, kind: str) -> dict | None:
    for tc in profession_manifest(data)["target_classes"]:
        if tc["kind"] == kind:
            decl = tc.get("changelog")
            if isinstance(decl, dict) \
                    and decl.get("recorder") in _CHANGELOG_RECORDERS:
                return {"arm": decl["arm"], "recorder": decl["recorder"],
                        "collection": tc["collection"]}
            return None
    return None


def add_evidence(data: dict, parent_id: str, *, summary: str, direction: str,
                 channel: str = "other", body: str = "",
                 source: dict | None = None, occurred_at: str = "",
                 created_at: str = "", created_in_phase: str = "",
                 tool: str = "") -> dict:
    node, arm, linked_id, container = _resolve_evidence_parent(data, parent_id)
    if node is None:
        raise ValueError(
            "Communication target not found (opp-…/acc-… target or "
            f"act-…/nrt-… work item): {parent_id}")
    declared_arm = evidence_arm_for(data, _wm.target_kind(container.get("id", "")))
    arm = declared_arm or arm
    if not summary or not summary.strip():
        raise ValueError("Communication summary is required")
    if direction not in sales_entities.VALID_COMM_DIRECTION:
        raise ValueError(
            f"direction must be one of "
            f"{sorted(sales_entities.VALID_COMM_DIRECTION)}, got {direction!r}")
    ch = (channel or "").strip().lower() or "other"
    ev_id = sales_entities.next_communication_id(data)
    record = {
        "id": ev_id,
        "direction": direction,
        "channel": ch,
        "summary": summary.strip(),
        "source": dict(source) if source else {},
        "linked_id": linked_id,
        "occurred_at": occurred_at,
        "created_at": created_at,
        "created_in_phase": created_in_phase or container.get("phase", ""),
    }
    if tool:
        record["tool"] = tool
    body_txt = (body or "").strip()
    if body_txt:
        record["body"] = body_txt
    node.setdefault(arm, []).append(record)
    return record


_NON_MANIFEST_WORK_ITEM_ARMS = {"account": "nurturings"}


_EFFECT_TO_DIRECTION = {
    "read-only": sales_entities.COMM_INBOUND,
    "state-change": sales_entities.COMM_OUTBOUND,
    "outward": sales_entities.COMM_OUTBOUND,
}


def record_evidence(data: dict, parent_id: str = "", *, summary: str,
                    tool: str = "", effect: str = "", direction: str = "",
                    channel: str = "", body: str = "", source: dict | None = None,
                    occurred_at: str = "", created_at: str = "",
                    url: str = "") -> dict:
    target_id = (parent_id or "").strip()
    if not target_id:
        worked = resolve_worked_targets(data)
        ids = worked.get("target_ids") or []
        if not ids:
            return {"recorded": False, "reason": "no-target", "target": "",
                    "arm": ""}
        target_id = ids[0]

    kind = narrowing_kind_for_ref(target_id, data) or _wm.target_kind(target_id)
    arm = evidence_arm_for(data, kind)
    decl = changelog_recorder_for(data, kind)
    if not arm:
        if decl is not None:
            arm = decl.get("arm") or ""
        else:
            sales_container, _ = sales_entities.resolve_communication_target(
                data, target_id)
            if sales_container is None:
                return {"recorded": False, "reason": f"{kind}-no-evidence-arm",
                        "target": target_id, "arm": ""}
            arm = "communications"

    text = (summary or "").strip()
    if not text:
        return {"recorded": False, "reason": "empty-summary",
                "target": target_id, "arm": arm}

    if decl is not None and decl.get("arm") == arm:
        result = record_target_entry(data, target_id, description=text,
                                     source="auto", date=created_at, url=url,
                                     tool=tool)
        return {"recorded": bool(result.get("recorded")),
                "reason": result.get("reason", ""),
                "target": target_id, "arm": arm, "via": "changelog",
                "result": result}

    if arm == _te.EVIDENCE_KEY:
        desc = effective_get_descriptor(data, kind)
        if desc is not None:
            rec = _te.add_evidence(data, desc, target_id, summary=text,
                                   tool=tool, at=created_at)
            return {"recorded": True, "reason": "", "target": target_id,
                    "arm": arm, "via": "descriptor", "record": rec}

    if arm == "communications":
        rec = add_evidence(
            data, target_id, summary=text, tool=tool,
            direction=(direction or _EFFECT_TO_DIRECTION.get(
                effect, sales_entities.COMM_OUTBOUND)),
            channel=channel or "other", body=body, source=source,
            occurred_at=occurred_at, created_at=created_at)
        return {"recorded": True, "reason": "", "target": target_id, "arm": arm,
                "via": "evidence", "record": rec}

    return {"recorded": False, "reason": f"{kind}-arm-{arm}-no-writer",
            "target": target_id, "arm": arm}


def _evidence_work_item_arm(data: dict, container_id: str) -> tuple:
    kind = _wm.target_kind(container_id)
    try:
        tc = target_class(data, kind)
    except ValueError:
        return _NON_MANIFEST_WORK_ITEM_ARMS.get(kind, ""), None
    wia = tc.get("work_item_arm") or {}
    return wia.get("arm") or "", wia.get("item_type")


def evidence_link_candidates(data: dict, parent_id: str) -> dict:
    container, linked_id = sales_entities.resolve_communication_target(
        data, parent_id)
    if container is None:
        return {"grain": "", "container_id": "", "arm": "", "candidates": []}
    container_id = container.get("id", "")
    if linked_id:
        return {"grain": "work-item", "container_id": container_id,
                "arm": "", "candidates": []}
    arm, item_type = _evidence_work_item_arm(data, container_id)
    candidates = []
    for item in (container.get(arm, []) or []) if arm else []:
        if not isinstance(item, dict):
            continue
        if item_type is not None and item.get("type") != item_type:
            continue
        if not _wm.is_open(item):
            continue
        candidates.append({"id": item.get("id", ""),
                           "description": item.get("description", ""),
                           "status": _wm.work_item_status(item)})
    return {"grain": "target", "container_id": container_id, "arm": arm,
            "candidates": candidates}


def format_evidence_link_echo(result: dict, *, evidence_id: str,
                              limit: int = 8) -> str:
    if result.get("grain") != "target":
        return ""
    candidates = result.get("candidates") or []
    if not candidates:
        return ""
    container_id = result.get("container_id", "")
    lines = [f"ℹ この証跡 ({evidence_id}) は {container_id} 直付けで記録しました "
             f"(満たした予定に紐づいていません)。"]
    for c in candidates[:limit]:
        lines.append(f"    [{c['id']}] {c['description']} ({c['status']})")
    if len(candidates) > limit:
        lines.append(f"    … 他 {len(candidates) - limit} 件")
    lines.append(f"  → 満たした予定があるなら綴じ直してください: "
                 f"beacon communication retarget {evidence_id} <act-/nrt-id> "
                 f"--reason \"<この証跡がその予定を満たした理由>\"")
    lines.append("  → どの予定も満たさない連絡ならこのままで正しい "
                 "(直付けも有効な選択)。")
    return "\n".join(lines)


def iter_work_items(data: dict):
    for tc in profession_manifest(data)["target_classes"]:
        wia = tc["work_item_arm"]
        if not wia:
            continue
        arm, item_type = wia["arm"], wia["item_type"]
        for target in data.get(tc["collection"], []) or []:
            for item in target.get(arm, []) or []:
                if not isinstance(item, dict):
                    continue
                if item_type is not None and item.get("type") != item_type:
                    continue
                yield item, target, arm


def iter_evidence(data: dict):
    def _match(item, item_type):
        return (isinstance(item, dict)
                and (item_type is None or item.get("type") == item_type))

    for tc in profession_manifest(data)["target_classes"]:
        ev_arms = tc["evidence_arms"]
        if not ev_arms:
            continue
        wia = tc["work_item_arm"] or {}
        wi_arm = wia.get("arm")
        for target in data.get(tc["collection"], []) or []:
            for ea in ev_arms:
                arm, item_type = ea["arm"], ea.get("item_type")
                for item in target.get(arm, []) or []:
                    if _match(item, item_type):
                        yield item, target, arm
                shares_work_item_arm = bool(wi_arm) and wi_arm == arm
                if wi_arm and not shares_work_item_arm:
                    for wi in target.get(wi_arm, []) or []:
                        if not isinstance(wi, dict):
                            continue
                        for item in wi.get(arm, []) or []:
                            if _match(item, item_type):
                                yield item, target, arm


def iter_deadline_candidates(data: dict):
    for target in iter_target_records(data):
        recipient = (target.get("occupation") or {}).get("session_id", "") or ""
        tid = target.get("id", "")
        yield {
            "item": target,
            "kind": _wm.target_kind(tid) or "target",
            "label": target.get("title") or target.get("label") or tid,
            "target_id": tid,
            "target_status": target.get("status", ""),
            "recipient": recipient,
            "context": tid,
        }
    arm_kind = {tc["work_item_arm"]["arm"]: tc["work_item_arm"]["kind"]
                for tc in profession_manifest(data)["target_classes"]
                if tc["work_item_arm"]}
    for item, target, arm in iter_work_items(data):
        recipient = (target.get("occupation") or {}).get("session_id", "") or ""
        tid, iid = target.get("id", ""), item.get("id", "")
        yield {
            "item": item,
            "kind": arm_kind.get(arm, arm),
            "label": item.get("description") or iid,
            "target_id": tid,
            "target_status": target.get("status", ""),
            "recipient": recipient,
            "context": f"{tid} / {iid}" if iid else tid,
        }


NARROWING_KINDS = {
    "dev": ("milestone", "operation", "task"),
    "sales": ("opportunity", "account"),
}


def all_narrowing_kinds(data: dict | None = None) -> tuple:
    out: list = []
    for kinds in NARROWING_KINDS.values():
        for k in kinds:
            if k not in out:
                out.append(k)
    for desc in effective_descriptors(data):
        k = (desc.get("kind") or "").strip() if isinstance(desc, dict) else ""
        if k and k not in out:
            out.append(k)
    return tuple(out)


NARROWING_ID_PREFIXES = {
    "milestone": "ms-",
    "operation": "op-",
    "task": "e-",
    "opportunity": "opp-",
    "account": "acc-",
}


def narrowing_id_prefixes(data: dict | None = None) -> dict:
    merged = dict(NARROWING_ID_PREFIXES)
    for desc in effective_descriptors(data):
        if not isinstance(desc, dict):
            continue
        kind = (desc.get("kind") or "").strip()
        prefix = (desc.get("id_prefix") or "").strip()
        if kind and prefix and kind not in merged:
            merged[kind] = prefix
    return merged


def narrowing_kind_for_ref(ref: str, data: dict | None = None) -> str:
    ref = (ref or "").strip()
    best_kind, best_len = "", -1
    for kind, prefix in narrowing_id_prefixes(data).items():
        if ref.startswith(prefix) and len(prefix) > best_len:
            best_kind, best_len = kind, len(prefix)
    return best_kind
