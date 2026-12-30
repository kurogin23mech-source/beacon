from __future__ import annotations

from typing import Optional


TARGET_CLASSES_KEY = "target_classes"

ADOPTED_TARGET_CLASSES_KEY = "adopted_target_classes"

WORK_ITEM_FIELDS_KEY = "work_item_fields"
EVIDENCE_FIELDS_KEY = "evidence_fields"

DELIVERABLE_KEY = "deliverable"

PHASE_NEXT_KEY = "next"

TYPE_SINGLE_SHOT = "single-shot"
TYPE_PERSISTENT = "persistent"
VALID_TYPES = (TYPE_SINGLE_SHOT, TYPE_PERSISTENT)

ALLOWED_FIELD_TYPES = ("string", "text", "number", "date", "bool", "money")


def load_descriptors(data: dict) -> list:
    descriptors = data.get(TARGET_CLASSES_KEY)
    return descriptors if isinstance(descriptors, list) else []


def descriptor_kinds(data: dict) -> list:
    out: list = []
    for desc in load_descriptors(data):
        if isinstance(desc, dict):
            kind = desc.get("kind")
            if isinstance(kind, str) and kind.strip():
                out.append(kind.strip())
    return out


def get_descriptor(data: dict, kind: str) -> Optional[dict]:
    want = (kind or "").strip()
    if not want:
        return None
    for desc in load_descriptors(data):
        if isinstance(desc, dict) and (desc.get("kind") or "").strip() == want:
            return desc
    return None


def phase_keys(desc: dict) -> list:
    out: list = []
    for phase in (desc.get("phases") or []):
        if isinstance(phase, dict):
            key = phase.get("key")
            if isinstance(key, str) and key.strip():
                out.append(key.strip())
    return out


def get_phase(desc: dict, phase_key: str) -> Optional[dict]:
    want = (phase_key or "").strip()
    if not want:
        return None
    for phase in (desc.get("phases") or []):
        if isinstance(phase, dict) and (phase.get("key") or "").strip() == want:
            return phase
    return None


def terminal_phase_keys(desc: dict) -> list:
    out: list = []
    for phase in (desc.get("phases") or []):
        if isinstance(phase, dict) and phase.get("terminal") is True:
            key = (phase.get("key") or "").strip()
            if key:
                out.append(key)
    return out


def _phase_next_list(phase: dict) -> Optional[list]:
    if not isinstance(phase, dict) or PHASE_NEXT_KEY not in phase:
        return None
    raw = phase.get(PHASE_NEXT_KEY)
    if not isinstance(raw, list):
        return None
    return [k.strip() for k in raw if isinstance(k, str) and k.strip()]


def has_explicit_adjacency(desc: dict) -> bool:
    for phase in (desc.get("phases") or []):
        if _phase_next_list(phase) is not None:
            return True
    return False


def phase_successors(desc: dict, phase_key: str) -> list:
    keys = phase_keys(desc)
    want = (phase_key or "").strip()
    if want not in keys:
        return []
    if has_explicit_adjacency(desc):
        return _phase_next_list(get_phase(desc, want) or {}) or []
    idx = keys.index(want)
    return [keys[idx + 1]] if idx + 1 < len(keys) else []


def phase_adjacency(desc: dict) -> dict:
    return {k: phase_successors(desc, k) for k in phase_keys(desc)}


def phase_graph_has_cycle(desc: dict) -> bool:
    adjacency = phase_adjacency(desc)
    WHITE, GREY, BLACK = 0, 1, 2
    colour = {k: WHITE for k in adjacency}

    def _visit(node: str) -> bool:
        colour[node] = GREY
        for nxt in adjacency.get(node, []):
            if nxt not in colour:
                continue
            if colour[nxt] == GREY:
                return True
            if colour[nxt] == WHITE and _visit(nxt):
                return True
        colour[node] = BLACK
        return False

    return any(colour[k] == WHITE and _visit(k) for k in adjacency)


def adjacency_allows(adjacency: dict, from_state: str, to_state: str) -> bool:
    src = (from_state or "").strip()
    dst = (to_state or "").strip()
    if src == dst:
        return True
    return dst in (adjacency.get(src) or ())


def is_legal_phase_transition(desc: dict, from_phase: str, to_phase: str) -> bool:
    return adjacency_allows(phase_adjacency(desc), from_phase, to_phase)


def field_choices(field: dict) -> list:
    got = field.get("choices") if isinstance(field, dict) else None
    if not isinstance(got, list):
        return []
    return [c for c in got if isinstance(c, str) and c.strip()]


def check_field_value(field: dict, value) -> str:
    allowed = field_choices(field)
    if not allowed:
        return ""
    if value in (None, ""):
        return ""
    if str(value) not in allowed:
        key = (field.get("key") or "").strip()
        return (f"field '{key}' の値 '{value}' は選べません "
                f"(選択肢: {' / '.join(allowed)})")
    return ""


def base_fields(desc: dict) -> list:
    return [f for f in (desc.get("fields") or []) if isinstance(f, dict)]


def work_item_fields(desc: dict) -> list:
    return [f for f in (desc.get(WORK_ITEM_FIELDS_KEY) or [])
            if isinstance(f, dict)]


def evidence_fields(desc: dict) -> list:
    return [f for f in (desc.get(EVIDENCE_FIELDS_KEY) or [])
            if isinstance(f, dict)]


PROJECTOR_DOC = "doc"
PROJECTOR_ROLLUP = "rollup"
PROJECTOR_CHANGELOG = "changelog"
DELIVERABLE_PROJECTORS = frozenset({PROJECTOR_DOC, PROJECTOR_ROLLUP,
                                    PROJECTOR_CHANGELOG})


def normalize_deliverable(raw) -> Optional[dict]:
    if not isinstance(raw, dict):
        return None
    kind = (raw.get("kind") or "").strip()
    projector = (raw.get("projector") or "").strip()
    if not kind or projector not in DELIVERABLE_PROJECTORS:
        return None
    ref = (raw.get("ref") or "").strip()
    if projector == PROJECTOR_DOC and not ref:
        return None
    return {
        "kind": kind,
        "label": (raw.get("label") or "").strip(),
        "projector": projector,
        "ref": ref,
    }


def deliverable_projection(desc: dict) -> Optional[dict]:
    raw = desc.get(DELIVERABLE_KEY) if isinstance(desc, dict) else None
    return normalize_deliverable(raw)


COMPLETION_CHECK_KEY = "completion_check"


def validate_completion_check(desc: dict, label: str) -> list:
    raw = desc.get(COMPLETION_CHECK_KEY) if isinstance(desc, dict) else None
    if raw is None:
        return []
    problems: list = []
    if not isinstance(raw, dict):
        return [f"[{label}] 'completion_check' は辞書である必要があります "
                f"(現在: {raw!r})"]
    field = (raw.get("verdict_field") or "").strip()
    if not field:
        problems.append(f"[{label}] 'completion_check.verdict_field' が未設定です")
    met_values = raw.get("met_values")
    if met_values is not None and not isinstance(met_values, list):
        problems.append(
            f"[{label}] 'completion_check.met_values' は配列である必要があります "
            f"(現在: {met_values!r})")
        met_values = None

    terminals = terminal_phase_keys(desc)
    if not terminals:
        problems.append(
            f"[{label}] 'completion_check' を宣言していますが終端 (terminal) "
            f"phase がありません。照合は完了主張の瞬間に行うものなので、終端が"
            f"無いと発火する場所がありません")
        return problems
    if not field:
        return problems

    decl = {}
    term_known = set()
    for pkey in terminals:
        phase = get_phase(desc, pkey) or {}
        for f in (phase.get("fields") or []):
            if not isinstance(f, dict):
                continue
            key = (f.get("key") or "").strip()
            term_known.add(key)
            if key == field:
                decl = f
    if field not in term_known:
        problems.append(
            f"[{label}] 'completion_check.verdict_field' の '{field}' は終端 phase "
            f"({' / '.join(terminals)}) に宣言されていません "
            f"(宣言済: {', '.join(sorted(x for x in term_known if x)) or 'なし'})")
        return problems

    allowed = field_choices(decl)
    if allowed and met_values:
        stray = [v for v in met_values if v not in allowed]
        if stray:
            problems.append(
                f"[{label}] 'completion_check.met_values' の "
                f"{' / '.join(str(s) for s in stray)} は field '{field}' の"
                f"選択肢にありません (選択肢: {' / '.join(allowed)})")
    return problems


def validate_deliverable(raw, label: str) -> list:
    if raw is None:
        return []
    if not isinstance(raw, dict):
        return [f"[{label}] '{DELIVERABLE_KEY}' は辞書である必要があります "
                f"(現在: {raw!r})"]
    problems: list = []
    dkind = (raw.get("kind") or "").strip()
    projector = (raw.get("projector") or "").strip()
    if not dkind:
        problems.append(f"[{label}] '{DELIVERABLE_KEY}.kind' が未設定です")
    if not projector:
        problems.append(f"[{label}] '{DELIVERABLE_KEY}.projector' が未設定です")
    elif projector not in DELIVERABLE_PROJECTORS:
        problems.append(
            f"[{label}] '{DELIVERABLE_KEY}.projector' は "
            f"{' / '.join(sorted(DELIVERABLE_PROJECTORS))} "
            f"のいずれか必要です (現在: {projector!r})")
    elif projector == PROJECTOR_DOC and not (raw.get("ref") or "").strip():
        problems.append(
            f"[{label}] '{DELIVERABLE_KEY}.ref' は '{PROJECTOR_DOC}' projector で"
            f"必須です (解決する文書が指定されていません)")
    return problems


def fields_at_phase(desc: dict, phase_key: str) -> list:
    result = list(base_fields(desc))
    phase = get_phase(desc, phase_key)
    if phase is not None:
        result.extend(
            f for f in (phase.get("fields") or []) if isinstance(f, dict)
        )
    return result


_REQUIRED_STRING_KEYS = ("kind", "label", "id_prefix", "collection")


def _validate_phase_adjacency(desc: dict, label: str) -> list:
    phases = [p for p in (desc.get("phases") or []) if isinstance(p, dict)]
    declared = set(phase_keys(desc))
    terminals = set(terminal_phase_keys(desc))
    problems: list = []
    saw_declaration = False
    for phase in phases:
        if PHASE_NEXT_KEY not in phase:
            continue
        saw_declaration = True
        pkey = (phase.get("key") or "?").strip() or "?"
        raw = phase.get(PHASE_NEXT_KEY)
        if not isinstance(raw, list):
            problems.append(
                f"[{label}] phase '{pkey}' の '{PHASE_NEXT_KEY}' は "
                f"phase key のリストである必要があります (現在: {raw!r})")
            continue
        seen: set = set()
        for entry in raw:
            if not isinstance(entry, str) or not entry.strip():
                problems.append(
                    f"[{label}] phase '{pkey}' の '{PHASE_NEXT_KEY}' に "
                    f"空または文字列でない値があります: {entry!r}")
                continue
            succ = entry.strip()
            if succ in seen:
                problems.append(
                    f"[{label}] phase '{pkey}' の '{PHASE_NEXT_KEY}' に "
                    f"'{succ}' が重複しています")
            seen.add(succ)
            if succ not in declared:
                problems.append(
                    f"[{label}] phase '{pkey}' の遷移先 '{succ}' は宣言されていない "
                    f"phase です (宣言済: {' / '.join(sorted(declared)) or 'なし'})")
        if (phase.get("key") or "").strip() in terminals and seen:
            problems.append(
                f"[{label}] 終端 phase '{pkey}' は '{PHASE_NEXT_KEY}' で遷移先を"
                f"持てません (終端は行き止まりです)。循環させたい場合は "
                f"'terminal' を外し、type を persistent にしてください")
    if saw_declaration and desc.get("type") == TYPE_SINGLE_SHOT \
            and phase_graph_has_cycle(desc):
        problems.append(
            f"[{label}] type が '{TYPE_SINGLE_SHOT}' (有限) なのに phase 遷移が"
            f"循環しています。有限 target は終端へ向かう非循環グラフである必要が"
            f"あります。回り続ける運用なら type を '{TYPE_PERSISTENT}' にしてください")
    return problems


def validate_descriptor(desc: dict) -> list:
    problems: list = []
    if not isinstance(desc, dict):
        return [f"記述子が辞書ではありません: {desc!r}"]

    label = (desc.get("kind") or "?").strip() or "?"

    for key in _REQUIRED_STRING_KEYS:
        val = desc.get(key)
        if not isinstance(val, str) or not val.strip():
            problems.append(f"[{label}] 必須項目 '{key}' が未設定です")

    dtype = desc.get("type")
    if dtype not in VALID_TYPES:
        problems.append(
            f"[{label}] 'type' は {' / '.join(VALID_TYPES)} のいずれか必要です "
            f"(現在: {dtype!r})")

    prefix = desc.get("id_prefix")
    if isinstance(prefix, str) and prefix.strip() and not prefix.endswith("-"):
        problems.append(
            f"[{label}] 'id_prefix' は '-' で終わるべきです (現在: {prefix!r})")

    problems.extend(_validate_fields(base_fields(desc), label, where="base"))

    problems.extend(
        _validate_fields(work_item_fields(desc), label, where="work_item"))
    problems.extend(
        _validate_fields(evidence_fields(desc), label, where="evidence"))

    seen_phases: set = set()
    for phase in (desc.get("phases") or []):
        if not isinstance(phase, dict):
            problems.append(f"[{label}] phase が辞書ではありません: {phase!r}")
            continue
        pkey = (phase.get("key") or "").strip()
        if not pkey:
            problems.append(f"[{label}] phase に 'key' がありません")
            continue
        if pkey in seen_phases:
            problems.append(f"[{label}] phase key '{pkey}' が重複しています")
        seen_phases.add(pkey)
        problems.extend(
            _validate_fields(
                [f for f in (phase.get("fields") or []) if isinstance(f, dict)],
                label, where=f"phase '{pkey}'"))

    _phase_order = [p for p in (desc.get("phases") or []) if isinstance(p, dict)]
    _terminal_at = [i for i, p in enumerate(_phase_order)
                    if p.get("terminal") is True]
    if _terminal_at:
        _last_terminal = max(_terminal_at)
        for later in _phase_order[_last_terminal + 1:]:
            lkey = (later.get("key") or "?").strip() or "?"
            problems.append(
                f"[{label}] phase '{lkey}' が終端 phase より後に宣言されています。"
                f"フェイズは順序付きの梯子なので、終端の上に段を置くと機構が"
                f"『そこまで登れ』と指示することになります。終端を最後にし、"
                f"やり過ぎた分は終端 phase の field として記録してください")

    problems.extend(_validate_phase_adjacency(desc, label))

    cl = desc.get("changelog")
    if cl is not None:
        if not isinstance(cl, dict):
            problems.append(
                f"[{label}] 'changelog' は辞書である必要があります (現在: {cl!r})")
        else:
            arm = (cl.get("arm") or "").strip()
            recorder = (cl.get("recorder") or "").strip()
            if not arm:
                problems.append(f"[{label}] 'changelog.arm' が未設定です")
            if not recorder:
                problems.append(f"[{label}] 'changelog.recorder' が未設定です")
            elif recorder not in DESCRIPTOR_SAFE_CHANGELOG_RECORDERS:
                problems.append(
                    f"[{label}] 'changelog.recorder' は "
                    f"{' / '.join(sorted(DESCRIPTOR_SAFE_CHANGELOG_RECORDERS))} "
                    f"のいずれか必要です (現在: {recorder!r})。'milestone' は"
                    f"マイルストーン専用の組み込み戦略で、記述子からは使えません")

    problems.extend(validate_deliverable(desc.get(DELIVERABLE_KEY), label))
    problems.extend(validate_completion_check(desc, label))

    return problems


def _validate_field_choices(field: dict, label: str, where: str) -> list:
    if "choices" not in field:
        return []
    raw = field.get("choices")
    key = (field.get("key") or "?").strip() or "?"
    if not isinstance(raw, list) or not raw:
        return [f"[{label}] {where} の field '{key}' の choices は "
                f"1 つ以上の値を持つリストである必要があります"]
    bad = [c for c in raw if not isinstance(c, str) or not c.strip()]
    if bad:
        return [f"[{label}] {where} の field '{key}' の choices に "
                f"空または文字列でない値があります: {bad!r}"]
    if len(set(raw)) != len(raw):
        return [f"[{label}] {where} の field '{key}' の choices が重複しています"]
    return []


def _validate_fields(fields: list, label: str, where: str) -> list:
    problems: list = []
    seen: set = set()
    for field in fields:
        fkey = (field.get("key") or "").strip()
        if not fkey:
            problems.append(f"[{label}] {where} の field に 'key' がありません")
            continue
        if fkey in seen:
            problems.append(
                f"[{label}] {where} の field key '{fkey}' が重複しています")
        seen.add(fkey)
        ftype = field.get("type")
        if ftype is not None and ftype not in ALLOWED_FIELD_TYPES:
            problems.append(
                f"[{label}] {where} の field '{fkey}' の type '{ftype}' は未知です "
                f"(許可: {' / '.join(ALLOWED_FIELD_TYPES)})")
        problems.extend(_validate_field_choices(field, label, where))
    return problems


_DEFAULT_ARMS = ["work_items", "evidence"]


DESCRIPTOR_SAFE_CHANGELOG_RECORDERS = frozenset({"plain"})


def _changelog_role(desc: dict) -> dict | None:
    raw = desc.get("changelog")
    if not isinstance(raw, dict):
        return None
    arm = (raw.get("arm") or "").strip()
    recorder = (raw.get("recorder") or "").strip()
    if arm and recorder in DESCRIPTOR_SAFE_CHANGELOG_RECORDERS:
        return {"arm": arm, "recorder": recorder}
    return None


def arm_roles(desc: dict) -> dict:
    if not isinstance(desc, dict):
        return {"work_item_arm": None, "evidence_arms": [], "changelog": None}
    changelog = _changelog_role(desc)
    wia_raw = desc.get("work_item_arm")
    ev_raw = desc.get("evidence_arms")
    if wia_raw is not None or ev_raw is not None:
        work_item_arm = None
        if isinstance(wia_raw, dict) and (wia_raw.get("arm") or "").strip():
            work_item_arm = {
                "arm": wia_raw["arm"],
                "item_type": wia_raw.get("item_type"),
                "kind": (wia_raw.get("kind") or "").strip() or "work_item",
            }
        evidence_arms = []
        for e in (ev_raw or []):
            if isinstance(e, dict) and (e.get("arm") or "").strip():
                evidence_arms.append(
                    {"arm": e["arm"], "item_type": e.get("item_type")})
        return {"work_item_arm": work_item_arm, "evidence_arms": evidence_arms,
                "changelog": changelog}
    arms = [a for a in ((desc.get("decomposition") or {}).get("arms") or [])
            if isinstance(a, str)]
    work_item_arm = {"arm": "work_items", "item_type": None, "kind": "work_item"} \
        if "work_items" in arms else None
    evidence_arms = [{"arm": "evidence", "item_type": None}] \
        if "evidence" in arms else []
    return {"work_item_arm": work_item_arm, "evidence_arms": evidence_arms,
            "changelog": changelog}


def build_descriptor(*, kind: str, label: str, dtype: str,
                     id_prefix: str, collection: str,
                     profession: str = "",
                     fields: Optional[list] = None,
                     phases: Optional[list] = None,
                     work_item_fields: Optional[list] = None,
                     evidence_fields: Optional[list] = None,
                     deliverable: Optional[dict] = None) -> dict:
    desc = {
        "kind": (kind or "").strip(),
        "label": (label or "").strip(),
        "type": (dtype or "").strip(),
        "id_prefix": (id_prefix or "").strip(),
        "collection": (collection or "").strip(),
        "decomposition": {"id_field": "id", "arms": list(_DEFAULT_ARMS)},
        "fields": list(fields or []),
        "phases": list(phases or []),
    }
    prof = (profession or "").strip()
    if prof:
        desc["profession"] = prof
    if work_item_fields:
        desc[WORK_ITEM_FIELDS_KEY] = list(work_item_fields)
    if evidence_fields:
        desc[EVIDENCE_FIELDS_KEY] = list(evidence_fields)
    if deliverable:
        desc[DELIVERABLE_KEY] = dict(deliverable)
    return desc


FIELD_ARM_BASE = "base"
FIELD_ARM_WORK_ITEM = "work_item"
FIELD_ARM_EVIDENCE = "evidence"
FIELD_ARM_PHASE = "phase"
VALID_FIELD_ARMS = (FIELD_ARM_BASE, FIELD_ARM_WORK_ITEM, FIELD_ARM_EVIDENCE,
                    FIELD_ARM_PHASE)

_ARM_FIELD_KEY = {
    FIELD_ARM_BASE: "fields",
    FIELD_ARM_WORK_ITEM: WORK_ITEM_FIELDS_KEY,
    FIELD_ARM_EVIDENCE: EVIDENCE_FIELDS_KEY,
}


def add_field(desc: dict, field: dict, *, arm: str = FIELD_ARM_BASE,
              phase_key: str = "") -> list:
    problems: list = []
    if not isinstance(desc, dict):
        return ["記述子が辞書ではありません"]
    if arm not in VALID_FIELD_ARMS:
        return [f"未知の arm '{arm}' です "
                f"(有効: {' / '.join(VALID_FIELD_ARMS)})"]
    label = (desc.get("kind") or "?").strip() or "?"

    if arm == FIELD_ARM_PHASE:
        pkey = (phase_key or "").strip()
        if not pkey:
            return [f"[{label}] phase の field を足すには phase key が必要です"]
        phase = get_phase(desc, pkey)
        if phase is None:
            return [f"[{label}] phase '{pkey}' は宣言されていません "
                    f"(宣言済: {' / '.join(phase_keys(desc)) or 'なし'})"]
        existing = [f for f in (phase.get("fields") or [])
                    if isinstance(f, dict)]
        base_keys = {(f.get("key") or "").strip() for f in base_fields(desc)}
        if (field.get("key") or "").strip() in base_keys:
            problems.append(
                f"[{label}] '{field.get('key')}' は基本 field と重複します "
                f"(phase field は基本 field を覆い隠せません)")
    else:
        existing = [f for f in (desc.get(_ARM_FIELD_KEY[arm]) or [])
                    if isinstance(f, dict)]
        phase = None

    where = arm if arm != FIELD_ARM_PHASE else f"phase '{phase_key}'"
    problems.extend(_validate_fields(existing + [field], label, where=where))
    if problems:
        return problems

    if arm == FIELD_ARM_PHASE:
        phase.setdefault("fields", []).append(field)
    else:
        desc.setdefault(_ARM_FIELD_KEY[arm], []).append(field)
    return []


def records_missing_field(data: dict, desc: dict, field_key: str, *,
                          arm: str = FIELD_ARM_BASE) -> int:
    key = (field_key or "").strip()
    if not key:
        return 0
    coll = data.get((desc.get("collection") or "").strip())
    if not isinstance(coll, list):
        return 0
    missing = 0
    for rec in coll:
        if not isinstance(rec, dict):
            continue
        if arm in (FIELD_ARM_BASE, FIELD_ARM_PHASE):
            if not (rec.get(key) or "") and rec.get(key) not in (0, False):
                missing += 1
            continue
        child_key = "work_items" if arm == FIELD_ARM_WORK_ITEM else "evidence"
        for child in (rec.get(child_key) or []):
            if not isinstance(child, dict):
                continue
            if not (child.get(key) or "") and child.get(key) not in (0, False):
                missing += 1
    return missing


def append_descriptor(data: dict, desc: dict) -> list:
    problems = validate_descriptor(desc)
    kind = (desc.get("kind") or "").strip()
    prefix = (desc.get("id_prefix") or "").strip()
    coll = (desc.get("collection") or "").strip()
    for existing in load_descriptors(data):
        if not isinstance(existing, dict):
            continue
        if kind and (existing.get("kind") or "").strip() == kind:
            problems.append(f"kind '{kind}' は既に宣言済みです")
        if prefix and (existing.get("id_prefix") or "").strip() == prefix:
            problems.append(f"id_prefix '{prefix}' は既に別の記述子が使用中です")
        if coll and (existing.get("collection") or "").strip() == coll:
            problems.append(f"collection '{coll}' は既に別の記述子が使用中です")
    if problems:
        return problems
    lst = data.get(TARGET_CLASSES_KEY)
    if not isinstance(lst, list):
        lst = []
        data[TARGET_CLASSES_KEY] = lst
    lst.append(desc)
    return []


RELEASE_DESCRIPTOR: dict = {
    "kind": "release",
    "label": "リリース",
    "type": TYPE_SINGLE_SHOT,
    "id_prefix": "rel-",
    "collection": "release_targets",
    "decomposition": {"id_field": "id", "arms": []},
    "work_item_arm": None,
    "evidence_arms": [],
    "fields": [
        {"key": "version", "type": "string", "label": "バージョン"},
    ],
    "phases": [
        {"key": "draft"},
        {"key": "published"},
        {"key": "deployed", "terminal": True},
    ],
}


_BUILTIN_DESCRIPTOR_LABELS = {
    "milestone": "マイルストーン",
    "operation": "オペレーション",
    "opportunity": "商談",
    "account": "顧客",
    "acquisition": "顧客獲得ターゲット",
}
_BUILTIN_DESCRIPTOR_TYPES = {
    "milestone": TYPE_SINGLE_SHOT,
    "operation": TYPE_PERSISTENT,
    "opportunity": TYPE_SINGLE_SHOT,
    "account": TYPE_PERSISTENT,
    "acquisition": TYPE_SINGLE_SHOT,
}

_BUILTIN_ADOPTABLE_KINDS = ("milestone", "operation", "opportunity",
                            "account", "acquisition")


def _builtin_descriptor_from_state(kind: str) -> dict:
    import target_state as _ts
    import work_model as _wm
    cls = _ts.BUILTIN_TARGET_CLASSES[kind]
    roles = cls.get("arm_roles") or {}
    wia = roles.get("work_item_arm")
    id_prefix = _wm.target_id_prefix(kind)
    arms: list = []
    if wia and wia.get("arm"):
        arms.append(wia["arm"])
    for a in (roles.get("evidence_arms") or []):
        if a.get("arm") and a["arm"] not in arms:
            arms.append(a["arm"])
    return {
        "kind": kind,
        "label": _BUILTIN_DESCRIPTOR_LABELS.get(kind, kind),
        "type": _BUILTIN_DESCRIPTOR_TYPES.get(kind, TYPE_SINGLE_SHOT),
        "id_prefix": id_prefix,
        "collection": cls["collection"],
        "aggregatable": cls.get("aggregatable", True),
        "decomposition": {"id_field": "id", "arms": arms},
        "work_item_arm": ({"arm": wia["arm"], "item_type": wia.get("item_type")}
                          if wia and wia.get("arm") else None),
        "evidence_arms": [{"arm": a["arm"], "item_type": a.get("item_type")}
                          for a in (roles.get("evidence_arms") or [])
                          if a.get("arm")],
        "fields": [],
        "phases": [],
    }


BUILTIN_DESCRIPTOR_CATALOG: dict = {
    **{k: _builtin_descriptor_from_state(k) for k in _BUILTIN_ADOPTABLE_KINDS},
    "release": RELEASE_DESCRIPTOR,
}


def _assert_builtin_catalog_coverage() -> None:
    adoptable = set(_BUILTIN_ADOPTABLE_KINDS)
    missing_prefix = [k for k in _BUILTIN_ADOPTABLE_KINDS
                      if not BUILTIN_DESCRIPTOR_CATALOG[k].get("id_prefix")]
    if missing_prefix:
        raise ImportError(
            f"built-in catalog: kind(s) {missing_prefix} have no id-prefix — add them "
            f"to work_model._TARGET_PREFIX_KIND (id-prefix は work_model が単一真実源)")
    if set(_BUILTIN_DESCRIPTOR_LABELS) != adoptable:
        raise ImportError(
            f"built-in catalog: _BUILTIN_DESCRIPTOR_LABELS keys "
            f"{sorted(_BUILTIN_DESCRIPTOR_LABELS)} != adoptable kinds {sorted(adoptable)} "
            f"— every built-in must declare its label (silent kind-as-label fallback 禁止)")
    if set(_BUILTIN_DESCRIPTOR_TYPES) != adoptable:
        raise ImportError(
            f"built-in catalog: _BUILTIN_DESCRIPTOR_TYPES keys "
            f"{sorted(_BUILTIN_DESCRIPTOR_TYPES)} != adoptable kinds {sorted(adoptable)} "
            f"— every built-in must declare its 有限/persistent nature (silent "
            f"single-shot fallback 禁止)")


_assert_builtin_catalog_coverage()

PROFESSION_DEFAULT_DESCRIPTORS: dict = {
    "dev": [BUILTIN_DESCRIPTOR_CATALOG["milestone"],
            BUILTIN_DESCRIPTOR_CATALOG["operation"],
            RELEASE_DESCRIPTOR],
    "sales": [BUILTIN_DESCRIPTOR_CATALOG["opportunity"],
              BUILTIN_DESCRIPTOR_CATALOG["account"],
              BUILTIN_DESCRIPTOR_CATALOG["acquisition"]],
}


def profession_default_descriptors(profession: str) -> list:
    return list(PROFESSION_DEFAULT_DESCRIPTORS.get(
        (profession or "").strip().lower(), []))


def builtin_descriptor_catalog() -> dict:
    return dict(BUILTIN_DESCRIPTOR_CATALOG)


def profession_adopted_kinds(profession: str) -> list:
    return [d["kind"] for d in profession_default_descriptors(profession)
            if isinstance(d, dict) and (d.get("kind") or "").strip()]


def load_adopted_kinds(data: dict):
    raw = (data or {}).get(ADOPTED_TARGET_CLASSES_KEY)
    if not isinstance(raw, list):
        return None
    return [k.strip() for k in raw if isinstance(k, str) and k.strip()]


def resolve_adopted_descriptors(data: dict) -> list:
    kinds = load_adopted_kinds(data)
    if not kinds:
        return []
    catalog = builtin_descriptor_catalog()
    out: list = []
    for kind in kinds:
        desc = catalog.get(kind)
        if desc is not None:
            out.append(desc)
    return out


def validate_target_classes(data: dict) -> dict:
    result: dict = {}
    descriptors = load_descriptors(data)

    for desc in descriptors:
        problems = validate_descriptor(desc)
        if problems:
            key = ((desc.get("kind") if isinstance(desc, dict) else None)
                   or "(kind未設定)")
            result.setdefault(str(key), []).extend(problems)

    for attr, human in (("kind", "kind"),
                        ("id_prefix", "id_prefix"),
                        ("collection", "collection")):
        seen: dict = {}
        for desc in descriptors:
            if not isinstance(desc, dict):
                continue
            val = (desc.get(attr) or "").strip()
            if not val:
                continue
            seen[val] = seen.get(val, 0) + 1
        for val, count in seen.items():
            if count > 1:
                result.setdefault("(重複)", []).append(
                    f"{human} '{val}' が {count} 個の記述子で重複しています")

    return result
