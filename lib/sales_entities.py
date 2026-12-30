from __future__ import annotations

from typing import Optional

import work_base
import work_model
import deadline
import disclosure
import org
import master_projection
import attack_list

CANCELLED_STATUS = work_base.CANCELLED_STATUS

DEFAULT_ACCOUNT_PHASES = [
    {"name": "未接触"},
    {"name": "リード"},
    {"name": "未成約顧客"},
    {"name": "成約顧客"},
]

DEFAULT_OPPORTUNITY_PHASES = [
    {"name": "商談準備", "probability": 10, "terminal": False,
     "allowed_terminals": ["不成立"],
     "goal": "初回面談の実施により、商談として進行可能な状態にする",
     "activity_template": ["初回面談を打診（相手の課題を聞く場をもらう）",
                           {"desc": "初回面談を実施", "kind": "meeting"},
                           "提案の方向性を確定（聞いた課題のどれに応えるかを決める）"],
     "default_lead": 7},
    {"name": "提案準備", "probability": 20, "terminal": False,
     "allowed_terminals": ["成約", "失注"],
     "goal": "企画を作り提案を終え、先方が検討フェーズに入った状態にする",
     "require_amount": True,
     "activity_template": ["提案面談を打診（提案を聞いてもらう場をもらう）",
                           {"desc": "提案面談を実施", "kind": "meeting"},
                           "提案内容を準備（課題への答え・規模・進め方を形にする）"],
     "default_lead": 14},
    {"name": "先方検討中", "probability": 40, "terminal": False,
     "allowed_terminals": ["成約", "失注"],
     "goal": "先方の実行合意を取る",
     "require_amount": True,
     "activity_template": ["回答期限を先方と決める（待ちを無期限にしない）",
                           "実行合意の可否を確認する（合意なら合意済みへ、難色なら論点を持ち帰る）"],
     "default_lead": 14},
    {"name": "合意済み", "probability": 80, "terminal": False,
     "allowed_terminals": ["成約", "失注"],
     "goal": "契約を締結する",
     "require_amount": True,
     "activity_template": ["契約書を送付（合意した条件を書面にする）",
                           "締結を記録（署名済み契約を beacon opportunity contract sign で残す。成約判定の前提）"],
     "default_lead": 7},
    {"name": "成約",       "probability": 100,  "terminal": True,  "outcome": "won"},
    {"name": "失注",       "probability": 0,    "terminal": True,  "outcome": "lost"},
    {"name": "不成立",     "probability": 0,    "terminal": True,  "outcome": "abandoned"},
]

def default_prospect_phase_defs() -> list:
    return [{"name": n} for n in attack_list.DEFAULT_PROSPECT_PHASES]

BALL_SELF = "self"
BALL_COUNTERPART = "counterpart"
VALID_BALL = {BALL_SELF, BALL_COUNTERPART}


def _next_prefixed_id(ids: list, prefix: str) -> str:
    return work_base.next_suffixed_id(ids, prefix)


def next_account_id(data: dict) -> str:
    return _next_prefixed_id([a.get("id", "") for a in data.get("accounts", [])], "acc-")


def next_activity_id(data: dict) -> str:
    ids = []
    for opp in data.get("opportunities", []):
        ids.extend(act.get("id", "") for act in opp.get("activities", []))
    return _next_prefixed_id(ids, "act-")


def account_phases(data: dict) -> list:
    return data.get("account_phases", [])


def opportunity_phases(data: dict) -> list:
    return data.get("opportunity_phases", [])


def prospect_phases(data: dict) -> list:
    return data.get("prospect_phases", [])


PHASE_SOURCE_CONFIGURED = "configured"
PHASE_SOURCE_DEFAULT = "builtin_default"
PHASE_SOURCE_NONE = "none"


def effective_phases(data: dict) -> dict:
    profession = (data.get("profession") or "").strip().lower()
    if profession != "sales":
        none = {"account": PHASE_SOURCE_NONE, "opportunity": PHASE_SOURCE_NONE,
                "prospect": PHASE_SOURCE_NONE}
        return {"account": [], "opportunity": [], "prospect": [],
                "source": none, "using_builtin_default": False}

    def _resolve(configured, default_list):
        if configured:
            return list(configured), PHASE_SOURCE_CONFIGURED
        return [dict(p) for p in default_list], PHASE_SOURCE_DEFAULT

    acc, acc_src = _resolve(account_phases(data), DEFAULT_ACCOUNT_PHASES)
    opp, opp_src = _resolve(opportunity_phases(data), DEFAULT_OPPORTUNITY_PHASES)
    pros_cfg = prospect_phases(data)
    if pros_cfg:
        pros, pros_src = list(pros_cfg), PHASE_SOURCE_CONFIGURED
    else:
        pros, pros_src = default_prospect_phase_defs(), PHASE_SOURCE_DEFAULT
    source = {"account": acc_src, "opportunity": opp_src, "prospect": pros_src}
    return {"account": acc, "opportunity": opp, "prospect": pros,
            "source": source,
            "using_builtin_default": PHASE_SOURCE_DEFAULT in source.values()}


OPPORTUNITY_PHASE_MACRO_FRAME = (
    "各フェーズは、そこに留まるための箱ではなく『次へ抜けさせるためのステージ』です。"
    "仕事を進めるとは、いま進行中(open)のフェーズを前進ゲート(= 次へ進めてよいかを"
    "判定する関門)を通して次のフェーズへ抜けさせること。前進ゲートに work-item(面談/"
    "活動)を紐づけ、その完了で判定を促し、人が 前進 / やり直し / 決着 を決めます。"
    "滞留は『放置してよい』ではなく『まだ抜けていない』状態を意味します。"
)


def opportunity_phase_frame(data: dict) -> str:
    return (data.get("opportunity_phase_frame") or "").strip() or \
        OPPORTUNITY_PHASE_MACRO_FRAME


def _phase_names(phases: list) -> list:
    return [p.get("name") for p in phases]


def _find_phase_def(phases: list, name: str) -> Optional[dict]:
    for p in phases:
        if p.get("name") == name:
            return p
    return None


def default_account_phase(data: dict) -> str:
    ps = account_phases(data)
    return ps[0]["name"] if ps else DEFAULT_ACCOUNT_PHASES[0]["name"]


def default_opportunity_phase(data: dict) -> str:
    ps = opportunity_phases(data)
    for p in ps:
        if not p.get("terminal"):
            return p["name"]
    if ps:
        return ps[0]["name"]
    return DEFAULT_OPPORTUNITY_PHASES[0]["name"]


def default_prospect_phase(data: dict) -> str:
    ps = prospect_phases(data)
    return ps[0]["name"] if ps else attack_list.INITIAL_PROSPECT_PHASE


SEND_BATCH_PENDING = "pending"
SEND_BATCH_AUTHORIZED = "authorized"
SEND_BATCH_SENT = "sent"
SEND_BATCH_CANCELLED = "cancelled"
_SEND_BATCHES_KEY = "attack_list_send_batches"


def _send_batches(data: dict) -> list:
    return data.setdefault(_SEND_BATCHES_KEY, [])


def next_send_batch_id(data: dict) -> str:
    return _next_prefixed_id(
        [b.get("id", "") for b in data.get(_SEND_BATCHES_KEY, [])], "sendb-")


def find_send_batch(data: dict, batch_id: str) -> Optional[dict]:
    for b in data.get(_SEND_BATCHES_KEY, []):
        if b.get("id") == batch_id:
            return b
    return None


def pending_send_batch_for_doc(data: dict, doc_id: str) -> Optional[dict]:
    for b in data.get(_SEND_BATCHES_KEY, []):
        if b.get("doc_id") == doc_id and b.get("status") == SEND_BATCH_PENDING:
            return b
    return None


def authorized_send_batch_for_doc(data: dict, doc_id: str) -> Optional[dict]:
    for b in data.get(_SEND_BATCHES_KEY, []):
        if b.get("doc_id") == doc_id and b.get("status") in (
                SEND_BATCH_AUTHORIZED, SEND_BATCH_SENT):
            return b
    return None


def create_send_batch(data: dict, *, doc_id: str, recipients: list,
                      message_digest: str, message_preview: str,
                      created_at: str, created_by: str = "") -> dict:
    for b in _send_batches(data):
        if b.get("doc_id") == doc_id and b.get("status") == SEND_BATCH_PENDING:
            b["status"] = SEND_BATCH_CANCELLED
    batch = {
        "id": next_send_batch_id(data),
        "doc_id": doc_id,
        "status": SEND_BATCH_PENDING,
        "message_digest": message_digest,
        "message_preview": message_preview,
        "recipients": [{"acc_id": r["acc_id"], "row_id": r.get("row_id", ""),
                        "email": r.get("email", ""), "sent_at": None,
                        "message_id": "", "comm_id": ""} for r in recipients],
        "created_at": created_at,
        "created_by": created_by,
        "authorized_at": None,
        "authorized_by": "",
    }
    _send_batches(data).append(batch)
    return batch


def authorize_send_batch(data: dict, batch_id: str, *, at: str, by: str = "") -> dict:
    b = find_send_batch(data, batch_id)
    if b is None:
        raise ValueError(f"send batch not found: {batch_id}")
    if b.get("status") == SEND_BATCH_AUTHORIZED:
        return b
    if b.get("status") != SEND_BATCH_PENDING:
        raise ValueError(
            f"batch {batch_id} is {b.get('status')}; only a pending batch can be "
            f"authorized")
    b["status"] = SEND_BATCH_AUTHORIZED
    b["authorized_at"] = at
    b["authorized_by"] = by
    return b


def batch_recipient(batch: dict, acc_id: str) -> Optional[dict]:
    for r in batch.get("recipients", []):
        if r.get("acc_id") == acc_id:
            return r
    return None


def record_batch_send(data: dict, doc_id: str, acc_id: str, *, at: str,
                      message_id: str = "") -> dict:
    b = authorized_send_batch_for_doc(data, doc_id)
    if b is None:
        raise ValueError(
            f"{doc_id} に authorized な送信バッチがありません "
            f"(先に `attack-list-send <doc> --confirm` で人間が承認する必要があります)")
    r = batch_recipient(b, acc_id)
    if r is None:
        raise ValueError(f"{acc_id} は承認済みバッチ {b['id']} の宛先ではありません")
    if r.get("sent_at"):
        raise ValueError(f"{acc_id} は既にバッチ {b['id']} で送信記録済みです")
    r["sent_at"] = at
    r["message_id"] = message_id
    if all(x.get("sent_at") for x in b.get("recipients", [])):
        b["status"] = SEND_BATCH_SENT
    return r


def sent_message_ids_for_doc(data: dict, doc_id: str) -> dict:
    out = {}
    for b in data.get(_SEND_BATCHES_KEY, []):
        if b.get("doc_id") != doc_id:
            continue
        for r in b.get("recipients", []):
            if r.get("message_id"):
                out[r.get("acc_id")] = r["message_id"]
    return out


def filter_accounts(data: dict, *, phase=None, assignee=None,
                    name_contains=None) -> list:
    out = []
    for a in data.get("accounts", []):
        if a.get("status") == CANCELLED_STATUS:
            continue
        if phase is not None and a.get("phase") != phase:
            continue
        if assignee is not None and a.get("assignee") != assignee:
            continue
        if name_contains is not None and name_contains not in (a.get("name") or ""):
            continue
        out.append(a)
    return out


def _opportunity_status_for_phase(data: dict, phase: str) -> str:
    pdef = _find_phase_def(opportunity_phases(data), phase)
    if pdef and pdef.get("terminal"):
        return pdef.get("outcome") or "closed"
    return "open"


def advance_funnel_phase(data: dict, opp: dict, new_phase: str) -> str:
    old = opp.get("phase", "")
    opp["phase"] = new_phase
    opp["status"] = _opportunity_status_for_phase(data, new_phase)
    return old


def opportunity_phase_warnings(data: dict, current_phase: str, new_phase: str,
                               *, goal_amount=None, amount=None) -> list:
    warnings: list = []
    phases = opportunity_phases(data)
    if not phases:
        return warnings
    names = _phase_names(phases)
    if new_phase not in names:
        warnings.append(
            f"'{new_phase}' は opportunity_phases の語彙にありません "
            f"(既知: {', '.join(names)})")
        return warnings
    new_def = _find_phase_def(phases, new_phase)
    cur_def = _find_phase_def(phases, current_phase)
    if new_def and new_def.get("terminal") and cur_def is not None:
        allowed = cur_def.get("allowed_terminals")
        if allowed is not None and new_phase not in allowed:
            warnings.append(
                f"'{current_phase}' から決着できるのは {allowed} のみです "
                f"('{new_phase}' はルール外)")
    if _phase_requires_amount(new_def, new_phase) and \
            _amount_is_unset(goal_amount) and _amount_is_unset(amount):
        warnings.append(
            f"'{new_phase}' に進むには想定金額 (goal_amount) を設定すべきです "
            f"(提案の規模が未確定)。`beacon opportunity add --goal <円>` または "
            f"既存商談は金額設定で入れてください")
    return warnings


_DEFAULT_REQUIRE_AMOUNT_PHASES = {
    p["name"] for p in DEFAULT_OPPORTUNITY_PHASES if p.get("require_amount")
}


def _phase_requires_amount(new_def, new_phase: str) -> bool:
    if new_def is not None and "require_amount" in new_def:
        return bool(new_def["require_amount"])
    return new_phase in _DEFAULT_REQUIRE_AMOUNT_PHASES


def _amount_is_unset(goal_amount) -> bool:
    if goal_amount is None or goal_amount == "":
        return True
    try:
        return float(goal_amount) <= 0
    except (TypeError, ValueError):
        return True


def opportunity_set_description(data: dict, opportunity_id: str,
                               description: str) -> dict:
    import occupation
    return occupation.update_entry(
        data, opportunity_id, description=(description or "").strip())


def opportunity_set_title(data: dict, opportunity_id: str, title: str) -> dict:
    import occupation
    new_title = (title or "").strip()
    if not new_title:
        raise ValueError("title must not be empty (an opportunity always needs a name)")
    return occupation.update_entry(data, opportunity_id, title=new_title)


def account_phase_warnings(data: dict, new_phase: str) -> list:
    warnings: list = []
    phases = account_phases(data)
    if not phases:
        return warnings
    names = _phase_names(phases)
    if new_phase not in names:
        warnings.append(
            f"'{new_phase}' は account_phases の語彙にありません "
            f"(既知: {', '.join(names)})")
    return warnings


PHASE_METHODOLOGY_FIELDS = (
    "goal", "activity_template", "on_fail", "default_lead")


def phase_goal(phase_def: Optional[dict]) -> str:
    return (phase_def or {}).get("goal", "") or ""


ANCHOR_KIND_MEETING = "meeting"


def _anchor_desc(anchor) -> str:
    if isinstance(anchor, dict):
        return str(anchor.get("desc", "")).strip()
    return str(anchor or "").strip()


def _anchor_kind(anchor) -> str:
    if isinstance(anchor, dict):
        return str(anchor.get("kind", "")).strip()
    return ""


def phase_activity_anchors(phase_def: Optional[dict]) -> list:
    out = []
    for a in (phase_def or {}).get("activity_template") or []:
        desc = _anchor_desc(a)
        if desc:
            out.append({"desc": desc, "kind": _anchor_kind(a)})
    return out


def phase_activity_template(phase_def: Optional[dict]) -> list:
    return [a["desc"] for a in phase_activity_anchors(phase_def)]


def phase_on_fail(phase_def: Optional[dict]) -> Optional[dict]:
    of = (phase_def or {}).get("on_fail")
    return of if isinstance(of, dict) else None


def phase_default_lead(phase_def: Optional[dict]) -> Optional[int]:
    lead = (phase_def or {}).get("default_lead")
    if lead is None:
        return None
    try:
        return int(lead)
    except (TypeError, ValueError):
        return None


def phase_methodology(phase_def: Optional[dict]) -> dict:
    return {
        "goal": phase_goal(phase_def),
        "activity_template": phase_activity_template(phase_def),
        "on_fail": phase_on_fail(phase_def),
        "default_lead": phase_default_lead(phase_def),
    }


def opportunity_phase_methodology(data: dict, phase_name: str) -> dict:
    pdef = _find_phase_def(opportunity_phases(data), phase_name)
    return phase_methodology(pdef)


def opportunity_phase_is_terminal(data: dict, phase_name: str) -> bool:
    pdef = _find_phase_def(opportunity_phases(data), phase_name)
    return bool(pdef and pdef.get("terminal"))


def find_account(data: dict, account_id: str) -> Optional[dict]:
    for a in data.get("accounts", []):
        if a.get("id") == account_id:
            return a
    return None


def find_opportunity(data: dict, opportunity_id: str) -> Optional[dict]:
    for o in data.get("opportunities", []):
        if o.get("id") == opportunity_id:
            return o
    return None


def account_add(data: dict, name: str, *, health: str = "", phase: str = "",
                assignee: str = "", created_at: str = "",
                owner_org_id: str = "", master_adapter=None) -> str:
    if not name or not name.strip():
        raise ValueError("Account name is required")
    data.setdefault("accounts", [])
    acc_id = next_account_id(data)
    initial_phase = phase or default_account_phase(data)
    created_at = created_at or work_base.now_iso()
    owner_org = owner_org_id or org.project_org_id(data)
    data["accounts"].append({
        "id": acc_id,
        "name": name.strip(),
        "label": name.strip(),
        "phase": initial_phase,
        "phase_history": [{"phase": initial_phase, "at": created_at, "note": "initial"}],
        "health": health,
        "assignee": assignee,
        "contacts": [],
        "nurturings": [],
        "created_at": created_at,
        disclosure.OWNER_ORG_FIELD: owner_org,
        disclosure.PROJECT_LINKS_FIELD: [],
    })
    if master_adapter is not None:
        master_projection.link_new_account_to_master(
            data["accounts"][-1], master_adapter, org_id=owner_org, now=created_at)
    return acc_id


def accounts_disclosable_from(accounts: list, requesting_project_id: str,
                              *, is_home: bool = False) -> list:
    if is_home:
        return list(accounts or [])
    scope = {requesting_project_id} if requesting_project_id else set()
    return disclosure.filter_disclosable(accounts or [], scope)


def contact_add(data: dict, account_id: str, name: str, *,
                role: str = "", email: str = "", phone: str = "",
                master_adapter=None, now: str = "") -> dict:
    acc = find_account(data, account_id)
    if acc is None:
        raise ValueError(f"Account not found: {account_id}")
    if not name or not name.strip():
        raise ValueError("Contact name is required")
    contact = {"name": name.strip(), "role": role, "email": email, "phone": phone}
    acc.setdefault("contacts", []).append(contact)
    if master_adapter is not None:
        contact_org = acc.get(disclosure.OWNER_ORG_FIELD) or org.project_org_id(data)
        master_projection.link_new_contact_to_master(
            contact, master_adapter,
            org_id=contact_org,
            master_account_id=master_projection.linked_master_account_id(acc),
            now=now or work_base.now_iso())
    return contact


def account_rename(data: dict, account_id: str, new_name: str) -> dict:
    acc = find_account(data, account_id)
    if acc is None:
        raise ValueError(f"Account not found: {account_id}")
    if not new_name or not new_name.strip():
        raise ValueError("Account name is required")
    work_model.set_target_label(acc, new_name.strip(), dual_write=True)
    return acc


VALID_TRANSCRIPT_SOURCE_TYPES = (
    "meet_calendar",
    "drive_folder",
    "external",
    "manual",
)


def set_account_transcript_source(data: dict, account_id: str, source_type: str, *,
                                  folder_id: str = "", naming: str = "",
                                  tool: str = "", clear: bool = False) -> dict:
    acc = find_account(data, account_id)
    if acc is None:
        raise ValueError(f"Account not found: {account_id}")
    st = (source_type or "").strip()
    fid = (folder_id or "").strip()
    nm = (naming or "").strip()
    tl = (tool or "").strip()
    if clear:
        if st or fid or nm or tl:
            raise ValueError(
                "clear と設定値が同時に渡されています — どちらか一方にしてください "
                "(clear は宣言を消すだけ、設定は clear なしで)")
        acc.pop("transcript_source", None)
        return acc
    if not st:
        raise ValueError(
            "transcript_source type が空です — 宣言するなら type を渡してください。"
            "宣言を消すのは明示 clear のときだけです (空 type では消しません)")
    if st not in VALID_TRANSCRIPT_SOURCE_TYPES:
        raise ValueError(
            f"transcript_source type must be one of "
            f"{list(VALID_TRANSCRIPT_SOURCE_TYPES)}, got {st!r}")
    if st == "drive_folder" and not fid:
        raise ValueError(
            "transcript_source type='drive_folder' には folder_id が必須です "
            "(場所を特定できない宣言は脆い Drive 総当たりに落ちるため)")
    if st == "external" and not tl:
        raise ValueError(
            "transcript_source type='external' には tool が必須です "
            "(道具を特定できない external は manual と同挙動なので manual を使ってください)")
    ts = {"type": st}
    if fid:
        ts["folder_id"] = fid
    if nm:
        ts["naming"] = nm
    if tl:
        ts["tool"] = tl
    acc["transcript_source"] = ts
    return acc


def get_account_transcript_source(data: dict, account_id: str) -> Optional[dict]:
    acc = find_account(data, account_id)
    if acc is None:
        raise ValueError(f"Account not found: {account_id}")
    ts = acc.get("transcript_source")
    return dict(ts) if ts else None


def set_assignee(data: dict, target_id: str, assignee: str) -> dict:
    if target_id.startswith("opp-"):
        target = find_opportunity(data, target_id)
    elif target_id.startswith("acc-"):
        target = find_account(data, target_id)
    else:
        raise ValueError(
            f"target id must start with 'opp-' or 'acc-', got {target_id!r}")
    if target is None:
        raise ValueError(f"Target not found: {target_id}")
    target["assignee"] = assignee
    return target


def opportunity_add(data: dict, title: str, *, account_id: str = "",
                    phase: str = "", goal_amount=None, probability=None,
                    deadline: str = "", who_has_the_ball: str = BALL_SELF,
                    transition_date: str = "", assignee: str = "",
                    description: str = "", created_at: str = "") -> str:
    if not title or not title.strip():
        raise ValueError("Opportunity title is required")
    if account_id:
        if find_account(data, account_id) is None:
            raise ValueError(f"Account not found: {account_id}")
    if who_has_the_ball not in VALID_BALL:
        raise ValueError(
            f"who_has_the_ball must be one of {sorted(VALID_BALL)}, got {who_has_the_ball!r}")
    initial_phase = phase or default_opportunity_phase(data)
    created_at = created_at or work_base.now_iso()
    import occupation
    opp = occupation.create_target(
        data, "opportunity", label=title.strip(),
        status=_opportunity_status_for_phase(data, initial_phase),
        created_at=created_at, assignee=assignee, stamp_created_by=False,
        title=title.strip(),
        account_id=account_id or None,
        phase=initial_phase,
        goal_amount=goal_amount,
        probability=probability,
        deadline=deadline,
        who_has_the_ball=who_has_the_ball,
        description=(description or "").strip(),
        activities=[],
        gates=[],
    )
    opp_id = opp["id"]
    if not opportunity_phase_is_terminal(data, initial_phase):
        open_advance_gate(data, opp_id, phase=initial_phase,
                          transition_date=transition_date or "", at=created_at)
    if account_id:
        _auto_advance_account_phase(data, account_id, at=created_at)
    return opp_id


def phase_set(data: dict, target_id: str, new_phase: str, *,
              note: str = "", at: str = "") -> dict:
    if not new_phase or not new_phase.strip():
        raise ValueError("new_phase is required")
    new_phase = new_phase.strip()
    if target_id.startswith("opp-"):
        opp = find_opportunity(data, target_id)
        if opp is None:
            raise ValueError(f"Opportunity not found: {target_id}")
        record = {"phase": new_phase, "at": at, "note": note}
        if opportunity_phase_is_terminal(data, new_phase):
            advance_funnel_phase(data, opp, new_phase)
        else:
            import target_state
            target_state.set_target_state(data, target_id, new_phase, reason=note)
        if opp.get("account_id"):
            _auto_advance_account_phase(data, opp["account_id"], at=at)
        return record
    if target_id.startswith("acc-"):
        acc = find_account(data, target_id)
        if acc is None:
            raise ValueError(f"Account not found: {target_id}")
        record = {"phase": new_phase, "at": at, "note": note}
        acc.setdefault("phase_history", []).append(record)
        acc["phase"] = new_phase
        return record
    raise ValueError(
        f"target id must start with 'opp-' or 'acc-', got {target_id!r}")


def _opp_progress_signals(data: dict, opp: dict) -> tuple:
    _migrate_opp_gates(data, opp)
    phases = opportunity_phases(data)
    nonterm = [p.get("name") for p in phases if not p.get("terminal")]
    won = lost = False
    max_nt = -1
    names = [g.get("phase") for g in opp.get("gates", [])]
    if opp.get("phase"):
        names.append(opp.get("phase"))
    for name in names:
        pdef = _find_phase_def(phases, name)
        if pdef and pdef.get("terminal"):
            outcome = pdef.get("outcome")
            if outcome == "won":
                won = True
            elif outcome == "lost":
                lost = True
        elif name in nonterm:
            max_nt = max(max_nt, nonterm.index(name))
    return won, lost, max_nt


def _account_phase_idx(data: dict, phase_name: str) -> int:
    aps = effective_phases(data)["account"]
    for i, p in enumerate(aps):
        if p.get("name") == phase_name:
            return i
    return -1


def derive_account_phase(data: dict, account_id: str) -> Optional[str]:
    aps = effective_phases(data)["account"]
    if not aps:
        return None
    n = len(aps)
    won = lost = progressed = has_opp = False
    for o in live_opportunities(data):
        if o.get("account_id") != account_id:
            continue
        has_opp = True
        w, l, max_nt = _opp_progress_signals(data, o)
        won = won or w
        lost = lost or l
        if max_nt >= 1:
            progressed = True
    if won:
        idx = n - 1
    elif lost or progressed:
        idx = n - 2
    elif has_opp:
        idx = n - 3
    else:
        idx = 0
    idx = max(0, min(idx, n - 1))
    return aps[idx].get("name")


def _auto_advance_account_phase(data: dict, account_id: str, *, at: str = "") -> Optional[dict]:
    acc = find_account(data, account_id)
    if acc is None:
        return None
    derived = derive_account_phase(data, account_id)
    if not derived:
        return None
    cur_idx = _account_phase_idx(data, acc.get("phase"))
    new_idx = _account_phase_idx(data, derived)
    if new_idx > cur_idx:
        record = {"phase": derived, "at": at,
                  "note": "商談の進行により自動昇格 (derive_account_phase)"}
        acc.setdefault("phase_history", []).append(record)
        acc["phase"] = derived
        return record
    return None


def set_opportunity_amount(data: dict, opp_id: str, amount) -> dict:
    import occupation
    return occupation.update_entry(data, opp_id, goal_amount=amount)


def set_opportunity_deadline(data: dict, opp_id: str, date_str: str) -> dict:
    import datetime
    import occupation
    txt = (date_str or "").strip()
    if txt:
        try:
            datetime.date.fromisoformat(txt)
        except ValueError:
            raise ValueError(
                f"deadline must be YYYY-MM-DD (got {date_str!r})") from None
    return occupation.update_entry(data, opp_id, deadline=txt)


def set_phase_probability(data: dict, phase_name: str, probability) -> dict:
    pdef = _find_phase_def(opportunity_phases(data), phase_name)
    if pdef is None:
        raise ValueError(f"Opportunity phase not found: {phase_name}")
    pdef["probability"] = probability
    return pdef


_FUNNEL_KEYS = {"account": "account_phases", "opportunity": "opportunity_phases",
                "prospect": "prospect_phases"}


def _funnel_key(kind: str) -> str:
    try:
        return _FUNNEL_KEYS[kind]
    except KeyError:
        raise ValueError(
            f"unknown funnel kind: {kind!r} "
            f"(expected 'account', 'opportunity' or 'prospect')")


def payload_funnels(data: dict) -> dict:
    eff = effective_phases(data)
    return {key: eff[kind] for kind, key in _FUNNEL_KEYS.items() if eff[kind]}


def _funnel_targets(data: dict, kind: str) -> list:
    if kind == "account":
        return data.get("accounts", [])
    if kind == "opportunity":
        return data.get("opportunities", [])
    return []


def phase_occupants(data: dict, kind: str, name: str) -> list:
    return [t.get("id", "") for t in _funnel_targets(data, kind)
            if t.get("phase") == name and t.get("status") != CANCELLED_STATUS]


def insert_phase(data: dict, kind: str, name: str,
                 index: Optional[int] = None, **attrs) -> dict:
    key = _funnel_key(kind)
    nm = (name or "").strip()
    if not nm:
        raise ValueError("phase name is required")
    phases = data.setdefault(key, [])
    if _find_phase_def(phases, nm) is not None:
        raise ValueError(f"phase already exists: {nm}")
    pdef = {"name": nm}
    pdef.update({k: v for k, v in attrs.items() if v is not None})
    if index is None or index >= len(phases):
        phases.append(pdef)
    elif index < 0:
        raise ValueError(f"index out of range: {index}")
    else:
        phases.insert(index, pdef)
    return pdef


def add_phase(data: dict, kind: str, name: str, **attrs) -> dict:
    return insert_phase(data, kind, name, index=None, **attrs)


def rename_phase(data: dict, kind: str, old: str, new: str) -> dict:
    key = _funnel_key(kind)
    nm = (new or "").strip()
    if not nm:
        raise ValueError("new phase name is required")
    phases = data.get(key, [])
    pdef = _find_phase_def(phases, old)
    if pdef is None:
        raise ValueError(f"phase not found: {old}")
    if nm == old:
        return pdef
    if _find_phase_def(phases, nm) is not None:
        raise ValueError(f"phase already exists: {nm}")
    pdef["name"] = nm
    for t in _funnel_targets(data, kind):
        if t.get("phase") == old:
            t["phase"] = nm
    return pdef


def move_phase(data: dict, kind: str, name: str, to_index: int) -> list:
    key = _funnel_key(kind)
    phases = data.get(key, [])
    idx = next((i for i, p in enumerate(phases) if p.get("name") == name), None)
    if idx is None:
        raise ValueError(f"phase not found: {name}")
    if to_index < 0 or to_index >= len(phases):
        raise ValueError(f"index out of range: {to_index}")
    phases.insert(to_index, phases.pop(idx))
    return phases


def remove_phase(data: dict, kind: str, name: str) -> dict:
    key = _funnel_key(kind)
    phases = data.get(key, [])
    pdef = _find_phase_def(phases, name)
    if pdef is None:
        raise ValueError(f"phase not found: {name}")
    occ = phase_occupants(data, kind, name)
    if occ:
        shown = ", ".join(occ[:8]) + ("…" if len(occ) > 8 else "")
        raise ValueError(
            f"cannot delete non-empty phase {name!r}: "
            f"{len(occ)} target(s) still there ({shown}). Move them first.")
    phases.remove(pdef)
    return pdef


def sales_targets(data: dict) -> dict:
    return data.get("sales_targets", {})


def set_sales_target(data: dict, member: str, amount) -> dict:
    if not member or not str(member).strip():
        raise ValueError("member is required")
    key = str(member).strip()
    targets = data.setdefault("sales_targets", {})
    if amount is None:
        targets.pop(key, None)
    else:
        targets[key] = amount
    return targets


def get_sales_target(data: dict, member: str):
    return sales_targets(data).get(member)


def _phase_probability(data: dict, phase_name: str) -> float:
    pdef = _find_phase_def(opportunity_phases(data), phase_name)
    p = pdef.get("probability") if pdef else None
    return float(p) if isinstance(p, (int, float)) else 0.0


def weighted_pipeline(data: dict, *, assignee: Optional[str] = None) -> float:
    phases = opportunity_phases(data)
    term = {p.get("name") for p in phases if p.get("terminal")}
    total = 0.0
    for o in live_opportunities(data):
        if o.get("phase") in term:
            continue
        if assignee is not None and (o.get("assignee") or "") != assignee:
            continue
        amt = o.get("goal_amount")
        if isinstance(amt, (int, float)):
            total += amt * _phase_probability(data, o.get("phase")) / 100.0
    return total


def get_transition_date(data: dict, target_id: str) -> str:
    if target_id.startswith("opp-"):
        if find_opportunity(data, target_id) is None:
            raise ValueError(f"Opportunity not found: {target_id}")
        gate = current_gate(data, target_id)
        return (gate.get("transition_date", "") or "") if gate else ""
    raise ValueError(
        f"transition_date targets an opportunity (opp-…), got {target_id!r}")


def set_transition_date(data: dict, target_id: str, transition_date: str, *,
                        note: str = "", at: str = "") -> dict:
    if target_id.startswith("opp-"):
        opp = find_opportunity(data, target_id)
        if opp is None:
            raise ValueError(f"Opportunity not found: {target_id}")
        gate = current_gate(data, target_id)
        if gate is None:
            raise ValueError(
                f"{target_id} has no open advance gate to place a 遷移日 on "
                "(terminal / not yet opened)")
        value = (transition_date or "").strip()
        record = {"at": at, "action": "transition-date",
                  "transition_date": value, "note": note}
        gate.setdefault("history", []).append(record)
        gate["transition_date"] = value
        return record
    raise ValueError(
        f"transition_date targets an opportunity (opp-…), got {target_id!r}")


def _open_advance_gate(data: dict, target_id: str) -> Optional[dict]:
    if not target_id.startswith("opp-"):
        return None
    opp = find_opportunity(data, target_id)
    if opp is None:
        return None
    if opportunity_phase_is_terminal(data, opp.get("phase", "")):
        return None
    return current_gate(data, target_id)


def needs_transition_date(data: dict, target_id: str) -> bool:
    gate = _open_advance_gate(data, target_id)
    return gate is not None and not (gate.get("transition_date") or "").strip()


def gate_needs_anchor(data: dict, target_id: str) -> bool:
    gate = _open_advance_gate(data, target_id)
    return gate is not None and not (gate.get("anchor") or "").strip()


TRANSITION_UNSET = deadline.TRANSITION_UNSET
TRANSITION_SCHEDULED = deadline.TRANSITION_SCHEDULED
TRANSITION_DUE = deadline.TRANSITION_DUE
TRANSITION_OVERDUE = deadline.TRANSITION_OVERDUE
TRANSITION_SETTLED = deadline.TRANSITION_SETTLED
temporal_status = deadline.temporal_status
scan_overdue = deadline.scan_overdue


def transition_status(data: dict, target_id: str, today: str) -> str:
    opp = find_opportunity(data, target_id)
    if opp is None:
        raise ValueError(f"Opportunity not found: {target_id}")
    return temporal_status(
        get_transition_date(data, target_id), today,
        settled=opportunity_phase_is_terminal(data, opp.get("phase", "")))


def next_opportunity_phase(data: dict, phase_name: str) -> Optional[str]:
    phases = opportunity_phases(data)
    names = _phase_names(phases)
    if phase_name not in names:
        return None
    idx = names.index(phase_name)
    for p in phases[idx + 1:]:
        if not p.get("terminal"):
            return p.get("name")
    return None


def advance_transition(data: dict, target_id: str, *,
                       next_transition_date: str = "", note: str = "",
                       at: str = "", actor: str = "") -> dict:
    opp = find_opportunity(data, target_id)
    if opp is None:
        raise ValueError(f"Opportunity not found: {target_id}")
    cur = opp.get("phase", "")
    nxt = next_opportunity_phase(data, cur)
    if nxt is None:
        raise ValueError(
            f"'{cur}' は最終ステージです (次の非terminalフェーズがありません)。"
            "advance ではなく terminal (決着) を宣言してください")
    settle_current_gate(data, target_id, outcome=GATE_ADVANCE, reason=note, at=at,
                        actor=actor)
    fold = fold_phase_activities(data, target_id, cur, at=at, actor=actor)
    phase_set(data, target_id, nxt, note=note, at=at)
    open_advance_gate(data, target_id, phase=nxt,
                      transition_date=next_transition_date, at=at)
    created = instantiate_phase_activities(data, target_id, at=at)
    return {"phase": nxt, "transition_date": get_transition_date(data, target_id),
            "activities": created, "fold": fold}


def retry_transition(data: dict, target_id: str, new_transition_date: str, *,
                     note: str = "", at: str = "", actor: str = "") -> dict:
    if not (new_transition_date or "").strip():
        raise ValueError("retry requires a new transition_date (置き直す日付)")
    opp = find_opportunity(data, target_id)
    if opp is None:
        raise ValueError(f"Opportunity not found: {target_id}")
    cur = opp.get("phase", "")
    settle_current_gate(data, target_id, outcome=GATE_RETRY, reason=note, at=at,
                        actor=actor)
    open_advance_gate(data, target_id, phase=cur,
                      transition_date=new_transition_date, at=at)
    return {"phase": cur, "transition_date": get_transition_date(data, target_id)}


def allowed_terminals_for(data: dict, target_id: str) -> list:
    opp = find_opportunity(data, target_id)
    if opp is None:
        raise ValueError(f"Opportunity not found: {target_id}")
    cur_def = _find_phase_def(opportunity_phases(data), opp.get("phase", ""))
    return list((cur_def or {}).get("allowed_terminals") or [])


def terminal_transition(data: dict, target_id: str, terminal_phase: str, *,
                        note: str = "", at: str = "", actor: str = "") -> dict:
    if not opportunity_phase_is_terminal(data, terminal_phase):
        raise ValueError(
            f"'{terminal_phase}' は terminal (決着) フェーズではありません "
            f"(既知の決着: {[p['name'] for p in opportunity_phases(data) if p.get('terminal')]})")
    block = won_terminal_contract_block_reason(data, target_id, terminal_phase)
    if block:
        raise ValueError(block)
    opp = find_opportunity(data, target_id)
    cur = opp.get("phase", "") if opp else ""
    settle_current_gate(data, target_id, outcome=GATE_TERMINAL, reason=note, at=at,
                        actor=actor)
    fold = fold_phase_activities(data, target_id, cur, at=at, actor=actor)
    rec = phase_set(data, target_id, terminal_phase, note=note or "terminal", at=at)
    rec["fold"] = fold
    return rec


def jump_transition(data: dict, target_id: str, new_phase: str, *,
                    note: str = "", at: str = "", actor: str = "") -> dict:
    opp = find_opportunity(data, target_id)
    if opp is None:
        raise ValueError(f"Opportunity not found: {target_id}")
    if not new_phase or not new_phase.strip():
        raise ValueError("new_phase is required")
    new_phase = new_phase.strip()
    block = won_terminal_contract_block_reason(data, target_id, new_phase)
    if block:
        raise ValueError(block)
    terminal = opportunity_phase_is_terminal(data, new_phase)
    settle_current_gate(data, target_id,
                        outcome=(GATE_TERMINAL if terminal else GATE_ADVANCE),
                        reason=note or "manual phase jump", at=at, actor=actor)
    rec = phase_set(data, target_id, new_phase, note=note, at=at)
    if not terminal:
        open_advance_gate(data, target_id, phase=new_phase, at=at)
    return rec


def fold_phase_activities(data: dict, opportunity_id: str, leaving_phase: str, *,
                          at: str = "", actor: str = "") -> dict:
    opp = find_opportunity(data, opportunity_id)
    if opp is None:
        raise ValueError(f"Opportunity not found: {opportunity_id}")
    auto_done: list = []
    needs_decision: list = []
    for act in opp.get("activities", []):
        if not work_model.is_open(act):
            continue
        born = act.get("created_in_phase", "") or leaving_phase
        if born != leaving_phase:
            continue
        act_id = act.get("id", "")
        has_evidence = bool(communications_of(opp, linked_id=act_id,
                                              include_cancelled=False))
        if has_evidence:
            work_model.mark_done(
                act, at=at, actor=actor or work_base.current_actor(),
                reason="evidence-based close on phase fold (e-3553)")
            auto_done.append(act_id)
        else:
            needs_decision.append({
                "id": act_id,
                "description": act.get("description", ""),
                "reason": ("証跡が無い活動です。ゴール達成済みなら done、"
                           "余計なら cancel、次フェーズに要るなら carry を人が選ぶ"),
            })
    return {"auto_done": auto_done, "needs_decision": needs_decision}


def suggest_transition_date(data: dict, phase_name: str,
                            base_date: str) -> Optional[str]:
    pdef = _find_phase_def(opportunity_phases(data), phase_name)
    lead = phase_default_lead(pdef)
    if lead is None:
        return None
    import datetime
    try:
        base = datetime.date.fromisoformat(base_date)
    except (TypeError, ValueError):
        return None
    return (base + datetime.timedelta(days=lead)).isoformat()


def opportunities_awaiting_judgement(data: dict, today: str) -> list:
    def due_of(o):
        return get_transition_date(data, o["id"])

    def settled_of(o):
        return opportunity_phase_is_terminal(data, o.get("phase", ""))

    pairs = scan_overdue(live_opportunities(data), due_of, settled_of, today)
    return [{
        "id": o["id"],
        "title": work_model.target_label(o),
        "phase": o.get("phase", ""),
        "transition_date": get_transition_date(data, o["id"]),
        "transition_status": st,
        "who_has_the_ball": effective_ball(o),
    } for o, st in pairs]


def overdue_activities(data: dict, today: str) -> list:
    out = []
    for opp in live_opportunities(data):
        acts = opp.get("activities", []) or []
        for act, st in deadline.overdue_work_items(acts, today):
            out.append({
                "opp_id": opp.get("id", ""),
                "opp_title": work_model.target_label(opp),
                "act_id": act.get("id", ""),
                "description": act.get("description", ""),
                "deadline": act.get("deadline", ""),
                "activity_status": st,
                "who_has_the_ball": effective_ball(opp, act),
            })
    out.sort(key=lambda r: r["deadline"] or "")
    return out


GATE_OPEN = "open"
GATE_DONE = "done"
GATE_CANCELLED = work_base.CANCELLED_STATUS

GATE_UNANCHORED_LABEL = "発火源 未紐づけ"

GATE_ADVANCE = "advance"
GATE_RETRY = "retry"
GATE_TERMINAL = "terminal"
VALID_GATE_OUTCOMES = {GATE_ADVANCE, GATE_RETRY, GATE_TERMINAL}


def next_gate_id(data: dict) -> str:
    ids = []
    for opp in data.get("opportunities", []):
        ids.extend(g.get("id", "") for g in opp.get("gates", []))
    return work_base.next_suffixed_id(ids, "adv-")


def _migrate_opp_gates(data: dict, opp: dict) -> None:
    if "gates" in opp:
        return
    ph = opp.get("phase_history") or []
    seq = [e.get("phase") for e in ph if e.get("phase")]
    times = [e.get("at", "") for e in ph]
    cur = opp.get("phase", "")
    if cur and (not seq or seq[-1] != cur):
        seq.append(cur)
        times.append("")
    cur_td = (opp.get("transition_date", "") or "").strip()
    cur_terminal = opportunity_phase_is_terminal(data, cur)
    existing_ids = []
    for o in data.get("opportunities", []):
        existing_ids.extend(g.get("id", "") for g in o.get("gates", []))

    def _alloc():
        gid = work_base.next_suffixed_id(existing_ids, "adv-")
        existing_ids.append(gid)
        return gid

    gates = []
    for i, phase in enumerate(seq):
        at = times[i] if i < len(times) else ""
        is_last = (i == len(seq) - 1)
        if is_last and not cur_terminal:
            gates.append({
                "id": _alloc(), "status": GATE_OPEN, "phase": phase, "anchor": "",
                "transition_date": cur_td, "outcome": None, "created_at": at,
                "history": [{"at": at, "action": "opened"},
                            {"at": at, "action": "migrated"}], "meta": {}})
        elif is_last and cur_terminal:
            if gates:
                gates[-1]["status"] = GATE_DONE
                gates[-1]["outcome"] = GATE_TERMINAL
                gates[-1]["history"].append(
                    {"kind": "settled", "outcome": GATE_TERMINAL, "at": at})
        else:
            gates.append({
                "id": _alloc(), "status": GATE_DONE, "phase": phase, "anchor": "",
                "transition_date": "", "outcome": GATE_ADVANCE, "created_at": at,
                "history": [{"at": at, "action": "opened"},
                            {"kind": "settled", "outcome": GATE_ADVANCE, "at": at}],
                "meta": {}})
    opp["gates"] = gates
    legacy = {k: opp[k] for k in ("phase_history", "transition_date",
                                  "transition_date_history") if k in opp}
    if legacy:
        opp.setdefault("meta", {})["legacy_pre_gate_fold"] = legacy
    for k in ("phase_history", "transition_date", "transition_date_history"):
        opp.pop(k, None)


def opportunity_gates(opp: dict) -> list:
    return opp.get("gates", []) or []


def find_gate(data: dict, gate_id: str):
    for opp in data.get("opportunities", []):
        for g in opp.get("gates", []):
            if g.get("id") == gate_id:
                return opp, g
    return None, None


def current_gate(data: dict, opportunity_id: str) -> Optional[dict]:
    opp = find_opportunity(data, opportunity_id)
    if opp is None:
        raise ValueError(f"Opportunity not found: {opportunity_id}")
    _migrate_opp_gates(data, opp)
    for g in opp.get("gates", []):
        if g.get("status") == GATE_OPEN:
            return g
    return None


def open_advance_gate(data: dict, opportunity_id: str, *, phase: str = "",
                      anchor: str = "", transition_date: str = "",
                      at: str = "") -> str:
    opp = find_opportunity(data, opportunity_id)
    if opp is None:
        raise ValueError(f"Opportunity not found: {opportunity_id}")
    _migrate_opp_gates(data, opp)
    if any(g.get("status") == GATE_OPEN for g in opp.get("gates", [])):
        raise ValueError(
            f"{opportunity_id} already has an open advance gate — a商談は同時に"
            "1フェーズだけ進行中 (settle or cancel it before opening another)")
    gate_id = next_gate_id(data)
    opp.setdefault("gates", []).append({
        "id": gate_id,
        "status": GATE_OPEN,
        "phase": phase or opp.get("phase", ""),
        "anchor": anchor or "",
        "transition_date": transition_date or "",
        "outcome": None,
        "created_at": at,
        "history": [{"at": at, "action": "opened"}],
        "meta": {},
    })
    return gate_id


def ensure_open_gate(data: dict, opportunity_id: str, *, phase: str = "",
                     at: str = "") -> dict:
    existing = current_gate(data, opportunity_id)
    if existing is not None:
        return existing
    gate_id = open_advance_gate(data, opportunity_id, phase=phase, at=at)
    _, gate = find_gate(data, gate_id)
    return gate


KIND_MEETING = "meeting"
KIND_ACTIVITY = "activity"
KIND_NURTURING = "nurturing"
WORK_ITEM_KINDS = {"mtg-": KIND_MEETING, "act-": KIND_ACTIVITY, "nrt-": KIND_NURTURING}
WORK_ITEM_PREFIXES = tuple(WORK_ITEM_KINDS)
OPPORTUNITY_ANCHOR_PREFIXES = ("mtg-", "act-")


def is_work_item_id(work_item_id: str) -> bool:
    return (work_item_id or "").strip().startswith(WORK_ITEM_PREFIXES)


def resolve_work_item(data: dict, work_item_id: str):
    wi = (work_item_id or "").strip()
    for prefix, kind in WORK_ITEM_KINDS.items():
        if wi.startswith(prefix):
            if kind == KIND_MEETING:
                owner, found = find_meeting(data, wi)
            elif kind == KIND_ACTIVITY:
                owner, found = find_activity(data, wi)
            else:
                owner, found = find_nurturing(data, wi)
            return owner, found, kind
    return None, None, ""


def anchor_gate(data: dict, gate_id: str, work_item_id: str, *,
                at: str = "") -> dict:
    opp, gate = find_gate(data, gate_id)
    if gate is None:
        raise ValueError(f"Advance gate not found: {gate_id}")
    if gate.get("status") != GATE_OPEN:
        raise ValueError(
            f"{gate_id} is {gate.get('status')!r}, only an open gate can be anchored")
    wi = (work_item_id or "").strip()
    if not is_work_item_id(wi):
        raise ValueError(
            f"anchor must be a work item (mtg-/act-/nrt-), got {work_item_id!r}")
    _, found, _ = resolve_work_item(data, wi)
    if found is None:
        raise ValueError(f"anchor work item not found: {work_item_id}")
    gate["anchor"] = wi
    anchor_date = _work_item_date(data, wi)
    if anchor_date:
        gate["transition_date"] = anchor_date
    gate.setdefault("history", []).append(
        {"at": at, "action": "anchored", "anchor": wi,
         "transition_date": anchor_date} if anchor_date
        else {"at": at, "action": "anchored", "anchor": wi})
    return gate


def _anchor_open_gate_to_meeting(data: dict, opportunity_id: str,
                                 meeting_id: str, *, at: str = "") -> None:
    if current_gate(data, opportunity_id) is None:
        return
    anchor_opportunity_gate(data, opportunity_id, meeting_id, at=at)


def anchor_opportunity_gate(data: dict, opportunity_id: str,
                            work_item_id: str, *, at: str = ""):
    gate = current_gate(data, opportunity_id)
    if gate is None:
        raise ValueError(
            f"{opportunity_id} has no open advance gate to anchor "
            f"(the phase is terminal, or no gate is open)")
    wi = (work_item_id or "").strip()
    if wi.startswith("nrt-"):
        raise ValueError(
            f"{work_item_id} is a nurturing (nrt-), which lives under an Account, "
            f"not an Opportunity — it cannot anchor a商談's前進ゲート. "
            f"Anchor a meeting (mtg-) or activity (act-) on {opportunity_id} instead")
    if not wi.startswith(OPPORTUNITY_ANCHOR_PREFIXES):
        raise ValueError(
            f"anchor must be a meeting or activity (mtg-/act-), got {work_item_id!r}")
    owner, found, _ = resolve_work_item(data, wi)
    if found is None:
        raise ValueError(f"anchor work item not found: {work_item_id}")
    if owner is None or owner.get("id") != opportunity_id:
        raise ValueError(
            f"{work_item_id} belongs to "
            f"{owner.get('id') if owner else 'another target'}, "
            f"not {opportunity_id} — a gate can only anchor its own商談's work item")
    if (gate.get("anchor") or "") == wi:
        return gate, False, ""
    prev_date = (gate.get("transition_date") or "").strip()
    anchor_gate(data, gate["id"], wi, at=at)
    new_date = (gate.get("transition_date") or "").strip()
    synced_date = new_date if new_date != prev_date else ""
    return gate, True, synced_date


def settle_current_gate(data: dict, target_id: str, *, outcome: str, reason: str = "",
                        actor: str = "", at: str = "") -> Optional[dict]:
    gate = current_gate(data, target_id)
    if gate is not None:
        return settle_gate(data, gate["id"], outcome=outcome, reason=reason,
                           actor=actor, at=at)
    stage_gate_judgement_decision(find_opportunity(data, target_id), {},
                                  outcome=outcome, reason=reason, actor=actor)
    return None


def settle_gate(data: dict, gate_id: str, *, outcome: str, reason: str = "",
                actor: str = "", at: str = "") -> dict:
    if outcome not in VALID_GATE_OUTCOMES:
        raise ValueError(
            f"outcome must be one of {sorted(VALID_GATE_OUTCOMES)}, got {outcome!r}")
    opp, gate = find_gate(data, gate_id)
    if gate is None:
        raise ValueError(f"Advance gate not found: {gate_id}")
    if gate.get("status") != GATE_OPEN:
        raise ValueError(
            f"{gate_id} is already {gate.get('status')!r} — only an open gate settles")
    gate["status"] = GATE_DONE
    gate["outcome"] = outcome
    work_base.record_audit_event(
        gate.setdefault("history", []), kind="settled",
        reason=reason, actor=actor, at=at, outcome=outcome)
    stage_gate_judgement_decision(opp, gate, outcome=outcome, reason=reason, actor=actor)
    return gate


def stage_gate_judgement_decision(opp: dict, gate: dict, *, outcome: str,
                                  reason: str = "", actor: str = "") -> dict:
    import decision_outbox
    gate = gate or {}
    gate_id = (gate.get("id") or "").strip()
    opp_id = ((opp or {}).get("id") or "").strip()
    phase = (gate.get("phase") or (opp or {}).get("phase") or "").strip()
    anchor = (gate.get("anchor") or "").strip()
    payload = {
        "kind": decision_outbox.GATE_JUDGEMENT_KIND,
        "decision": outcome,
        "context": (f"opportunity={opp_id or '?'} phase={phase or '?'} "
                    f"gate={gate_id or 'none-open'}"),
        "rationale": (reason or None),
        "decided_by": decision_outbox.decided_by_for_actor(actor),
        "evidence": ([f"work-item:{anchor}"] if anchor else []),
        "related": {"target_id": opp_id or None},
    }
    verify = (lambda d, _g=gate_id: _gate_is_settled(d, _g)) if gate_id else None
    return decision_outbox.stage(payload, verify=verify)


def _gate_is_settled(data: dict, gate_id: str) -> bool:
    if not gate_id:
        return False
    _, gate = find_gate(data, gate_id)
    return bool(gate is not None and gate.get("status") == GATE_DONE)


def cancel_gate(data: dict, gate_id: str, *, reason: str = "",
                acknowledge: bool = False) -> dict:
    _, gate = find_gate(data, gate_id)
    if gate is None:
        raise ValueError(f"Advance gate not found: {gate_id}")
    return work_base.stamp_cancel(gate, reason=reason,
                                 acknowledge=acknowledge,
                                 verb="gate cancel")


def gate_history(data: dict, opportunity_id: str) -> list:
    opp = find_opportunity(data, opportunity_id)
    if opp is None:
        raise ValueError(f"Opportunity not found: {opportunity_id}")
    _migrate_opp_gates(data, opp)
    return [g for g in opp.get("gates", []) if g.get("status") == GATE_DONE]


def phase_change_history(data: dict, opportunity_id: str) -> list:
    return [g for g in gate_history(data, opportunity_id)
            if g.get("outcome") in (GATE_ADVANCE, GATE_TERMINAL)]


def _work_item_date(data: dict, work_item_id: str) -> str:
    _, found, kind = resolve_work_item(data, work_item_id)
    if found is None:
        return ""
    if kind == KIND_MEETING:
        return (found.get("scheduled_at", "") or "")[:10]
    return (found.get("deadline", "") or "")


def work_item_completed(data: dict, work_item_id: str, now: str = "") -> bool:
    _, found, kind = resolve_work_item(data, work_item_id)
    if found is None:
        return False
    if kind == KIND_MEETING:
        if found.get("status") == MEETING_ENDED:
            return True
        if found.get("status") == MEETING_SCHEDULED and now:
            end = meeting_effective_end(found)
            now_dt = _parse_dt(now)
            return bool(end is not None and now_dt is not None and end <= now_dt)
        return False
    return work_model.is_done(found)


def gate_judgement_ready(data: dict, opportunity_id: str, now: str = "") -> bool:
    gate = current_gate(data, opportunity_id)
    if gate is None:
        return False
    anchor = (gate.get("anchor") or "").strip()
    if anchor:
        return work_item_completed(data, anchor, now)
    td = (gate.get("transition_date") or "").strip()
    if not td or not now:
        return False
    today = now[:10]
    return temporal_status(td, today, settled=False) in (
        TRANSITION_DUE, TRANSITION_OVERDUE)


def meeting_is_gate_anchor(data: dict, meeting_id: str) -> bool:
    opp, m = find_meeting(data, meeting_id)
    if m is None:
        return False
    gate = current_gate(data, opp["id"])
    return gate is not None and (gate.get("anchor") or "") == meeting_id


def opportunities_awaiting_gate_judgement(data: dict, now: str) -> list:
    out = []
    for opp in live_opportunities(data):
        oid = opp["id"]
        if not gate_judgement_ready(data, oid, now):
            continue
        gate = current_gate(data, oid)
        out.append({
            "id": oid, "title": work_model.target_label(opp), "phase": opp.get("phase", ""),
            "anchor": (gate or {}).get("anchor", ""),
            "transition_date": (gate or {}).get("transition_date", ""),
            "who_has_the_ball": effective_ball(opp),
        })
    out.sort(key=lambda r: (r["transition_date"] or "9999-99-99"))
    return out


def activity_add(data: dict, opportunity_id: str, description: str, *,
                 deadline: str = "", who_has_the_ball: str = BALL_SELF,
                 source: str = "", created_at: str = "",
                 created_in_phase: str = "",
                 author: dict | None = None) -> str:
    import occupation
    opp = occupation.find_target(data, opportunity_id, kind="opportunity")
    if opp is None:
        raise ValueError(f"Opportunity not found: {opportunity_id}")
    if not description or not description.strip():
        raise ValueError("Activity description is required")
    if who_has_the_ball not in VALID_BALL:
        raise ValueError(
            f"who_has_the_ball must be one of {sorted(VALID_BALL)}, got {who_has_the_ball!r}")
    import core
    meta_fields: dict = {}
    author_clean = core._clean_author(author)
    if author_clean:
        meta_fields["meta"] = {"author": author_clean,
                               "created_by": core._get_actor()}
    act = occupation.add_work_item(
        data, opportunity_id, description=description.strip(),
        deadline=deadline, who_has_the_ball=who_has_the_ball, source=source,
        created_at=created_at,
        created_in_phase=created_in_phase or opp.get("phase", ""),
        **meta_fields)
    return act["id"]


def next_nurturing_id(data: dict) -> str:
    ids = []
    for acc in data.get("accounts", []):
        ids.extend(n.get("id", "") for n in acc.get("nurturings", []))
    return _next_prefixed_id(ids, "nrt-")


def nurturing_add(data: dict, account_id: str, description: str, *,
                  deadline: str = "", who_has_the_ball: str = BALL_SELF,
                  source: str = "", created_at: str = "",
                  created_in_phase: str = "") -> str:
    acc = find_account(data, account_id)
    if acc is None:
        raise ValueError(f"Account not found: {account_id}")
    if not description or not description.strip():
        raise ValueError("Nurturing description is required")
    if who_has_the_ball not in VALID_BALL:
        raise ValueError(
            f"who_has_the_ball must be one of {sorted(VALID_BALL)}, got {who_has_the_ball!r}")
    nrt_id = next_nurturing_id(data)
    acc.setdefault("nurturings", []).append({
        "id": nrt_id,
        "description": description.strip(),
        "deadline": deadline,
        "status": "todo",
        "who_has_the_ball": who_has_the_ball,
        "source": source,
        "created_at": created_at,
        "created_in_phase": created_in_phase or acc.get("phase", ""),
    })
    return nrt_id


CONTRACT_UNSIGNED = "unsigned"
CONTRACT_SIGNED = "signed"
VALID_CONTRACT_STATUS = {CONTRACT_UNSIGNED, CONTRACT_SIGNED}

import re as _re
_CONTRACT_DATE_RE = _re.compile(r"^\d{4}-\d{2}-\d{2}$")


def live_contracts(opp: dict) -> list:
    return [c for c in (opp or {}).get("contracts", [])
            if not work_model.is_cancelled(c)]


def next_contract_id(data: dict) -> str:
    ids = []
    for opp in data.get("opportunities", []):
        ids.extend(c.get("id", "") for c in opp.get("contracts", []))
    return _next_prefixed_id(ids, "ctr-")


def contract_add(data: dict, opportunity_id: str, description: str, *,
                 gating: bool = False, ref: str = "", created_at: str = "",
                 created_in_phase: str = "") -> str:
    opp = find_opportunity(data, opportunity_id)
    if opp is None:
        raise ValueError(f"Opportunity not found: {opportunity_id}")
    if not description or not description.strip():
        raise ValueError("Contract description is required")
    ctr_id = next_contract_id(data)
    opp.setdefault("contracts", []).append({
        "id": ctr_id,
        "description": description.strip(),
        "gating": bool(gating),
        "status": CONTRACT_UNSIGNED,
        "signed_date": "",
        "ref": (ref or "").strip(),
        "created_at": created_at or work_base.now_iso(),
        "created_in_phase": created_in_phase or opp.get("phase", ""),
    })
    return ctr_id


def find_contract(data: dict, contract_id: str):
    for opp in data.get("opportunities", []):
        for c in opp.get("contracts", []):
            if c.get("id") == contract_id:
                return opp, c
    return None, None


def contracts_of(data: dict, opportunity_id: str, *,
                 include_cancelled: bool = False) -> list:
    opp = find_opportunity(data, opportunity_id)
    if opp is None:
        raise ValueError(f"Opportunity not found: {opportunity_id}")
    if include_cancelled:
        return list(opp.get("contracts", []))
    return live_contracts(opp)


def contract_sign(data: dict, contract_id: str, *, signed_date: str = "",
                  ref: str = "", at: str = "") -> dict:
    _opp, ctr = find_contract(data, contract_id)
    if ctr is None:
        raise ValueError(f"Contract not found: {contract_id}")
    if work_model.is_cancelled(ctr):
        raise ValueError(f"Contract {contract_id} is cancelled; cannot sign")
    new_date = (signed_date or "").strip()
    if new_date and not _CONTRACT_DATE_RE.match(new_date):
        raise ValueError(f"signed_date must be YYYY-MM-DD, got {new_date!r}")
    ctr["status"] = CONTRACT_SIGNED
    if new_date or not ctr.get("signed_date"):
        ctr["signed_date"] = new_date or (at or work_base.now_iso())[:10]
    if (ref or "").strip():
        ctr["ref"] = ref.strip()
    return ctr


def contract_cancel(data: dict, contract_id: str, *, reason: str = "",
                    acknowledge: bool = False) -> dict:
    _opp, ctr = find_contract(data, contract_id)
    if ctr is None:
        raise ValueError(f"Contract not found: {contract_id}")
    return work_base.stamp_cancel(ctr, reason=reason,
                                 acknowledge=acknowledge,
                                 verb="contract cancel")


def has_gating_signed_contract(data: dict, opportunity_id: str) -> bool:
    for c in contracts_of(data, opportunity_id):
        if c.get("gating") and c.get("status") == CONTRACT_SIGNED:
            return True
    return False


def won_terminal_contract_block_reason(data: dict, opportunity_id: str,
                                       terminal_phase: str):
    pdef = _find_phase_def(opportunity_phases(data), terminal_phase)
    if (pdef or {}).get("outcome") != "won":
        return None
    if has_gating_signed_contract(data, opportunity_id):
        return None
    opp = find_opportunity(data, opportunity_id) or {}
    unsigned_gating = [c for c in live_contracts(opp)
                       if c.get("gating") and c.get("status") != CONTRACT_SIGNED]
    head = ("成約にするには「成約の前提 (gating)」の締結済み契約が 1 つ以上必要です "
            "(商談は合意済みのまま留まります)。")
    if unsigned_gating:
        ids = " / ".join(c.get("id", "") for c in unsigned_gating)
        first = unsigned_gating[0].get("id", "<ctr-id>")
        return (head + "成約の前提となる本契約は起票済みですが未締結です。締結を記録してから"
                f"再判定してください: `beacon opportunity contract sign {first} "
                f"--date <YYYY-MM-DD>` (未締結の本契約: {ids})。")
    return (head + "成約の前提となる本契約 (gating) がまだありません。起票して締結してください: "
            f"`beacon opportunity contract add {opportunity_id} \"<契約名>\" --gating` "
            "→ 起票後に `beacon opportunity contract sign <ctr-id> --date <YYYY-MM-DD>`。"
            "(NDA 等 gating でない契約は成約の前提になりません)")


def instantiate_phase_activities(data: dict, target_id: str, *,
                                 at: str = "") -> list:
    opp = find_opportunity(data, target_id)
    if opp is None:
        raise ValueError(f"Opportunity not found: {target_id}")
    pdef = _find_phase_def(opportunity_phases(data), opp.get("phase", ""))
    anchors = phase_activity_anchors(pdef)
    existing = {(_norm(a.get("description")))
                for a in opp.get("activities", []) if not work_model.is_done(a)}
    created = []
    for anchor in anchors:
        text = anchor["desc"]
        if not text or _norm(text) in existing:
            continue
        act_id = activity_add(data, target_id, text,
                              source="template-anchor", created_at=at)
        created.append(act_id)
        existing.add(_norm(text))
        if anchor["kind"] == ANCHOR_KIND_MEETING:
            mtg_id = meeting_seed(data, target_id, linked_id=act_id, at=at)
            gate = current_gate(data, target_id)
            if gate is not None and not (gate.get("anchor") or "").strip():
                anchor_gate(data, gate["id"], mtg_id, at=at)
    return created


def live_opportunities(data: dict) -> list:
    return [o for o in data.get("opportunities", [])
            if not work_model.is_cancelled(o)]


def opportunity_cancel(data: dict, opportunity_id: str, *, reason: str = "",
                       actor: str = "", at: str = "",
                       acknowledge: bool = False) -> dict:
    opp = find_opportunity(data, opportunity_id)
    if opp is None:
        raise ValueError(f"Opportunity not found: {opportunity_id}")
    gate = current_gate(data, opportunity_id)
    if gate is not None:
        work_base.stamp_cancel(gate, reason=reason or "商談取消",
                               verb="opportunity cancel (gate)",
                               actor=actor, at=at)
    return work_base.stamp_cancel(opp, reason=reason, actor=actor, at=at,
                                 acknowledge=acknowledge,
                                 verb="opportunity cancel")


def account_cancel(data: dict, account_id: str, *, reason: str = "",
                   actor: str = "", at: str = "", force: bool = False,
                   acknowledge: bool = False) -> list:
    acc = find_account(data, account_id)
    if acc is None:
        raise ValueError(f"Account not found: {account_id}")
    referencing = [o["id"] for o in live_opportunities(data)
                   if o.get("account_id") == account_id]
    if referencing and not force:
        raise ValueError(
            f"Account {account_id} is referenced by live opportunities "
            f"{referencing}; reassign/cancel those or pass force=True to orphan them")
    if referencing and force:
        for o in data.get("opportunities", []):
            if o.get("account_id") == account_id:
                o["account_id"] = None
    work_base.stamp_cancel(acc, reason=reason, actor=actor, at=at,
                           acknowledge=acknowledge, verb="account cancel")
    return referencing


COMM_INBOUND = "inbound"
COMM_OUTBOUND = "outbound"
VALID_COMM_DIRECTION = {COMM_INBOUND, COMM_OUTBOUND}

KNOWN_COMM_CHANNELS = ("email", "slack", "meeting", "calendar", "phone",
                       "messenger", "line", "in-person", "sms", "other")
COMM_CHANNELS = KNOWN_COMM_CHANNELS


def _gather_communications(target: dict) -> list:
    out = list((target or {}).get("communications", []) or [])
    for child in (target or {}).get("activities", []) or []:
        out.extend(child.get("communications", []) or [])
    for child in (target or {}).get("nurturings", []) or []:
        out.extend(child.get("communications", []) or [])
    return out


def next_communication_id(data: dict) -> str:
    ids = []
    for opp in data.get("opportunities", []):
        ids.extend(c.get("id", "") for c in _gather_communications(opp))
    for acc in data.get("accounts", []):
        ids.extend(c.get("id", "") for c in _gather_communications(acc))
    return _next_prefixed_id(ids, "comm-")


def find_activity(data: dict, activity_id: str):
    for opp in data.get("opportunities", []):
        for a in opp.get("activities", []):
            if a.get("id") == activity_id:
                return opp, a
    return None, None


VALID_ACTIVITY_STATUS = {
    work_model.TODO_STATUS, work_model.DONE_STATUS, work_model.CANCELLED_STATUS}
_SETTABLE_ACTIVITY_STATUS = {work_model.TODO_STATUS, work_model.DONE_STATUS}


def activity_set_status(data: dict, activity_id: str, status: str, *,
                        at: str = "", reason: str = "",
                        outcome: str = "") -> dict:
    if status not in _SETTABLE_ACTIVITY_STATUS:
        hint = " (cancel via activity_cancel)" if status == work_model.CANCELLED_STATUS else ""
        raise ValueError(
            f"status must be one of {sorted(_SETTABLE_ACTIVITY_STATUS)}{hint}, got {status!r}")
    import occupation
    if occupation.find_target_entry(data, activity_id) is None:
        raise ValueError(f"Activity not found: {activity_id}")
    _opp, act = occupation.set_entry_state(
        data, activity_id, status, at=at, actor=work_base.current_actor(),
        reason=reason, outcome=outcome)
    return act


def activity_cancel(data: dict, activity_id: str, *, reason: str = "",
                    outcome: str = "", acknowledge: bool = False) -> dict:
    _, act = find_activity(data, activity_id)
    if act is None:
        raise ValueError(f"Activity not found: {activity_id}")
    return work_base.stamp_cancel(act, reason=reason, outcome=outcome,
                                 acknowledge=acknowledge,
                                 verb="activity cancel")


def activity_update(data: dict, activity_id: str, *, description: str = "",
                    deadline: str = "", who_has_the_ball: str = "") -> dict:
    _, act = find_activity(data, activity_id)
    if act is None:
        raise ValueError(f"Activity not found: {activity_id}")
    if description.strip():
        act["description"] = description.strip()
    if deadline.strip():
        act["deadline"] = deadline.strip()
    if who_has_the_ball.strip():
        ball = who_has_the_ball.strip()
        if ball not in (BALL_SELF, BALL_COUNTERPART):
            raise ValueError(
                f"ball must be {BALL_SELF!r} or {BALL_COUNTERPART!r}, got {ball!r}")
        act["who_has_the_ball"] = ball
    return act


def find_nurturing(data: dict, nurturing_id: str):
    for acc in data.get("accounts", []):
        for n in acc.get("nurturings", []):
            if n.get("id") == nurturing_id:
                return acc, n
    return None, None


def find_work_item(data: dict, work_item_id: str):
    owner, found, kind = resolve_work_item(data, work_item_id)
    if kind in (KIND_ACTIVITY, KIND_NURTURING):
        return owner, found
    return None, None


def set_watch(data: dict, work_item_id: str, *, channel: str,
              thread_ref: str = "", cadence_minutes: int = 60,
              at: str = "") -> dict:
    target, wi = find_work_item(data, work_item_id)
    if wi is None:
        raise ValueError(f"Work item not found (act-/nrt-): {work_item_id}")
    if not channel or not channel.strip():
        raise ValueError("watch channel is required")
    wi["watch"] = {
        "enabled": True,
        "channel": channel.strip().lower(),
        "thread_ref": thread_ref,
        "cadence_minutes": int(cadence_minutes) if cadence_minutes else 60,
        "armed_at": at,
        "last_checked_at": "",
    }
    return wi["watch"]


def clear_watch(data: dict, work_item_id: str, *, at: str = "") -> None:
    target, wi = find_work_item(data, work_item_id)
    if wi is None:
        raise ValueError(f"Work item not found (act-/nrt-): {work_item_id}")
    w = wi.get("watch")
    if w:
        w["enabled"] = False
        w["cleared_at"] = at


def watched_work_items(data: dict, *, awaiting_reply_only: bool = False) -> list:
    out = []
    for opp in data.get("opportunities", []):
        if work_model.is_cancelled(opp):
            continue
        for a in opp.get("activities", []):
            if a.get("status") == CANCELLED_STATUS:
                continue
            w = a.get("watch")
            if w and w.get("enabled"):
                if awaiting_reply_only and derive_ball(opp) != BALL_COUNTERPART:
                    continue
                out.append((opp, a))
    for acc in data.get("accounts", []):
        for n in acc.get("nurturings", []):
            if n.get("status") == CANCELLED_STATUS:
                continue
            w = n.get("watch")
            if w and w.get("enabled"):
                if awaiting_reply_only and derive_ball(acc) != BALL_COUNTERPART:
                    continue
                out.append((acc, n))
    return out


def resolve_communication_target(data: dict, target_id: str):
    if target_id.startswith("opp-"):
        opp = find_opportunity(data, target_id)
        return (opp, "") if opp is not None else (None, None)
    if target_id.startswith("acc-"):
        acc = find_account(data, target_id)
        return (acc, "") if acc is not None else (None, None)
    if target_id.startswith("act-"):
        opp, act = find_activity(data, target_id)
        return (opp, target_id) if act is not None else (None, None)
    if target_id.startswith("nrt-"):
        acc, nrt = find_nurturing(data, target_id)
        return (acc, target_id) if nrt is not None else (None, None)
    return None, None


def find_communication_target(data: dict, target_id: str) -> Optional[dict]:
    container, _ = resolve_communication_target(data, target_id)
    return container


def find_communication(data: dict, comm_id: str):
    def _scan(container):
        for c in container.get("communications", []) or []:
            if c.get("id") == comm_id:
                return container, container, c
        for child_key in ("activities", "nurturings"):
            for child in container.get(child_key, []) or []:
                for c in child.get("communications", []) or []:
                    if c.get("id") == comm_id:
                        return container, child, c
        return None
    for opp in data.get("opportunities", []):
        hit = _scan(opp)
        if hit:
            return hit
    for acc in data.get("accounts", []):
        hit = _scan(acc)
        if hit:
            return hit
    return None, None, None


def communication_cancel(data: dict, comm_id: str, *, reason: str = "",
                         acknowledge: bool = False) -> dict:
    _, _, comm = find_communication(data, comm_id)
    if comm is None:
        raise ValueError(f"Communication not found: {comm_id}")
    return work_base.stamp_cancel(comm, reason=reason,
                                 acknowledge=acknowledge,
                                 verb="communication cancel")


def communication_retarget(data: dict, comm_id: str, new_target_id: str, *,
                           reason: str = "", actor: str = "", at: str = "") -> dict:
    _, node, comm = find_communication(data, comm_id)
    if comm is None:
        raise ValueError(f"Communication not found: {comm_id}")
    new_container, new_linked = resolve_communication_target(data, new_target_id)
    if new_container is None:
        raise ValueError(
            "Communication target not found (opp-…/acc-… target or "
            f"act-…/nrt-… work item): {new_target_id}")
    prev_linked = comm.get("linked_id") or ""
    node["communications"] = [c for c in node.get("communications", [])
                              if c.get("id") != comm_id]
    comm["linked_id"] = new_linked
    if new_linked.startswith("act-"):
        _, dest = find_activity(data, new_linked)
    elif new_linked.startswith("nrt-"):
        _, dest = find_nurturing(data, new_linked)
    else:
        dest = new_container
    dest.setdefault("communications", []).append(comm)
    work_base.record_audit_event(
        comm.setdefault("meta", {}).setdefault("retarget_history", []),
        kind="retarget", reason=reason, actor=actor, at=at,
        from_linked=prev_linked, to_linked=new_linked)
    return comm


def communication_add(data: dict, target_id: str, summary: str, *,
                      direction: str, channel: str = "other",
                      body: str = "",
                      source: Optional[dict] = None,
                      occurred_at: str = "", created_at: str = "",
                      created_in_phase: str = "") -> str:
    import occupation
    return occupation.add_evidence(
        data, target_id, summary=summary, direction=direction, channel=channel,
        body=body, source=source, occurred_at=occurred_at,
        created_at=created_at, created_in_phase=created_in_phase)["id"]


def communications_of(target: dict, *, linked_id: Optional[str] = None,
                      include_cancelled: bool = True) -> list:
    comms = _gather_communications(target)
    if not include_cancelled:
        comms = [c for c in comms if c.get("status") != CANCELLED_STATUS]
    if linked_id is not None:
        comms = [c for c in comms if c.get("linked_id") == linked_id]

    def key(pair):
        idx, c = pair
        t = c.get("occurred_at") or c.get("created_at") or ""
        return (t == "", t, idx)

    ordered = sorted(enumerate(comms), key=key)
    return [c for _, c in ordered]


def derive_ball(target: dict, *, linked_id: Optional[str] = None) -> Optional[str]:
    comms = communications_of(target, include_cancelled=False)
    if linked_id is not None:
        comms = [c for c in comms if c.get("linked_id") == linked_id]
    if not comms:
        return None
    latest = comms[-1]
    if latest.get("direction") == COMM_INBOUND:
        return BALL_SELF
    if latest.get("direction") == COMM_OUTBOUND:
        return BALL_COUNTERPART
    return None


def effective_ball(target: dict, work_item: Optional[dict] = None) -> str:
    if work_item is None:
        return derive_ball(target) or target.get(work_model.BALL_FIELD, "") or ""
    return (derive_ball(target, linked_id=work_item.get("id", ""))
            or work_item.get(work_model.BALL_FIELD, "") or "")


MEETING_UNSCHEDULED = "unscheduled"
MEETING_SCHEDULED = "scheduled"
MEETING_ENDED = "ended"
MEETING_CANCELLED = "cancelled"
VALID_MEETING_STATUS = {MEETING_UNSCHEDULED, MEETING_SCHEDULED, MEETING_ENDED,
                        MEETING_CANCELLED}

_MEETING_TAG_PREFIX = "beacon-meeting-id:"


def meeting_calendar_tag(meeting_id: str) -> str:
    return f"{_MEETING_TAG_PREFIX} {meeting_id}"


def parse_meeting_tag(text: str) -> Optional[str]:
    if not text:
        return None
    marker = text.find(_MEETING_TAG_PREFIX)
    if marker < 0:
        return None
    rest = text[marker + len(_MEETING_TAG_PREFIX):].strip()
    token = rest.split()[0] if rest.split() else ""
    return token if token.startswith("mtg-") else None


def next_meeting_id(data: dict) -> str:
    ids = []
    for opp in data.get("opportunities", []):
        ids.extend(m.get("id", "") for m in opp.get("meetings", []))
    return _next_prefixed_id(ids, "mtg-")


def find_meeting(data: dict, meeting_id: str):
    for opp in data.get("opportunities", []):
        for m in opp.get("meetings", []):
            if m.get("id") == meeting_id:
                return opp, m
    return None, None


def opportunity_meetings(opp: dict) -> list:
    meetings = (opp or {}).get("meetings", [])
    ordered = sorted(
        enumerate(meetings),
        key=lambda pair: (not (pair[1].get("scheduled_at") or ""),
                          pair[1].get("scheduled_at") or "", pair[0]),
    )
    return [m for _, m in ordered]


def _parse_dt(value: str):
    if not value or not str(value).strip():
        return None
    import datetime
    txt = str(value).strip().replace("Z", "+00:00")
    try:
        dt = datetime.datetime.fromisoformat(txt)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def meeting_effective_end(meeting: dict):
    return _parse_dt(meeting.get("end_at")) or _parse_dt(meeting.get("scheduled_at"))


def scan_ended_meetings(data: dict, now: str) -> list:
    now_dt = _parse_dt(now)
    if now_dt is None:
        return []
    hits = []
    for opp in data.get("opportunities", []):
        if work_model.is_cancelled(opp):
            continue
        for m in opp.get("meetings", []):
            if m.get("status") != MEETING_SCHEDULED:
                continue
            end = meeting_effective_end(m)
            if end is not None and end <= now_dt:
                hits.append((opp, m, end))
    hits.sort(key=lambda t: t[2])
    return [(opp, m) for opp, m, _ in hits]


def meeting_schedule(data: dict, opportunity_id: str, scheduled_at: str, *,
                     end_at: str = "", location: str = "",
                     calendar_event_id: str = "", calendar_namespace: str = "",
                     calendar_account: str = "", set_transition: bool = False,
                     at: str = "") -> str:
    opp = find_opportunity(data, opportunity_id)
    if opp is None:
        raise ValueError(f"Opportunity not found: {opportunity_id}")
    if not scheduled_at or not scheduled_at.strip():
        raise ValueError("Meeting scheduled_at is required")
    mtg_id = next_meeting_id(data)
    when = scheduled_at.strip()
    opp.setdefault("meetings", []).append({
        "id": mtg_id,
        "scheduled_at": when,
        "end_at": end_at,
        "location": location,
        "calendar_event_id": calendar_event_id,
        "calendar_namespace": calendar_namespace,
        "calendar_account": calendar_account,
        "status": MEETING_SCHEDULED,
        "linked_id": "",
        "created_at": at,
        "history": [{"at": at, "action": "scheduled", "scheduled_at": when}],
    })
    if set_transition:
        set_transition_date(data, opportunity_id, when[:10],
                            note=f"面談確定 ({mtg_id})", at=at)
        _anchor_open_gate_to_meeting(data, opportunity_id, mtg_id, at=at)
    return mtg_id


def meeting_seed(data: dict, opportunity_id: str, *, linked_id: str = "",
                 at: str = "") -> str:
    opp = find_opportunity(data, opportunity_id)
    if opp is None:
        raise ValueError(f"Opportunity not found: {opportunity_id}")
    mtg_id = next_meeting_id(data)
    opp.setdefault("meetings", []).append({
        "id": mtg_id,
        "scheduled_at": "",
        "end_at": "",
        "location": "",
        "calendar_event_id": "",
        "calendar_namespace": "",
        "calendar_account": "",
        "status": MEETING_UNSCHEDULED,
        "linked_id": linked_id,
        "created_at": at,
        "history": [{"at": at, "action": "seeded", "linked_id": linked_id}],
    })
    return mtg_id


def find_meeting_by_linked(data: dict, activity_id: str):
    for opp in data.get("opportunities", []):
        for m in opp.get("meetings", []) or []:
            if m.get("linked_id") == activity_id:
                return opp, m
    return None, None


def meeting_reschedule(data: dict, meeting_id: str, scheduled_at: str, *,
                       end_at: Optional[str] = None, location: Optional[str] = None,
                       calendar_event_id: Optional[str] = None,
                       calendar_namespace: Optional[str] = None,
                       calendar_account: Optional[str] = None,
                       set_transition: bool = False, at: str = "") -> dict:
    opp, m = find_meeting(data, meeting_id)
    if m is None:
        raise ValueError(f"Meeting not found: {meeting_id}")
    if not scheduled_at or not scheduled_at.strip():
        raise ValueError("Meeting scheduled_at is required")
    when = scheduled_at.strip()
    m["scheduled_at"] = when
    if end_at is not None:
        m["end_at"] = end_at
    if location is not None:
        m["location"] = location
    if calendar_event_id is not None:
        m["calendar_event_id"] = calendar_event_id
    if calendar_namespace is not None:
        m["calendar_namespace"] = calendar_namespace
    if calendar_account is not None:
        m["calendar_account"] = calendar_account
    m["status"] = MEETING_SCHEDULED
    m.setdefault("history", []).append(
        {"at": at, "action": "rescheduled", "scheduled_at": when})
    if set_transition:
        set_transition_date(data, opp["id"], when[:10],
                            note=f"面談再調整 ({meeting_id})", at=at)
        _anchor_open_gate_to_meeting(data, opp["id"], meeting_id, at=at)
    return m


def meeting_mark_ended(data: dict, meeting_id: str, *, at: str = "") -> dict:
    opp, m = find_meeting(data, meeting_id)
    if m is None:
        raise ValueError(f"Meeting not found: {meeting_id}")
    if m.get("status") == MEETING_ENDED:
        return m
    m["status"] = MEETING_ENDED
    m.setdefault("history", []).append({"at": at, "action": "ended"})
    return m


def meeting_cancel(data: dict, meeting_id: str, *, at: str = "",
                   reason: str = "", actor: str = "",
                   acknowledge: bool = False) -> dict:
    opp, m = find_meeting(data, meeting_id)
    if m is None:
        raise ValueError(f"Meeting not found: {meeting_id}")
    work_base.stamp_cancel(m, reason=reason, actor=actor, at=at,
                           acknowledge=acknowledge, verb="meeting cancel")
    m.setdefault("history", []).append(
        {"at": at, "action": "cancelled",
         "reason": (m.get("meta") or {}).get("cancel_reason", "")})
    return m


SEND_IDENTITY_KEY = "send_identity"
SEND_ACCOUNTS_KEY = "send_accounts"

SEND_SERVICES = ("gmail", "calendar", "drive", "slack")


def _norm(value) -> str:
    return (value or "").strip().lower()


def get_send_identity(data: dict) -> str:
    return data.get(SEND_IDENTITY_KEY, "") or ""


def set_send_identity(data: dict, identity: str) -> str:
    if not identity or not identity.strip():
        raise ValueError("send identity is required (email address or account label)")
    data[SEND_IDENTITY_KEY] = identity.strip()
    return data[SEND_IDENTITY_KEY]


def list_send_accounts(data: dict) -> list:
    return list(data.get(SEND_ACCOUNTS_KEY, []) or [])


def get_send_account(data: dict, label_or_email: str):
    key = _norm(label_or_email)
    if not key:
        return None
    for a in list_send_accounts(data):
        if _norm(a.get("label")) == key or _norm(a.get("email")) == key:
            return a
    return None


def _clean_routes(routes) -> dict:
    out = {}
    for svc, r in (routes or {}).items():
        if svc not in SEND_SERVICES or not isinstance(r, dict):
            continue
        ns = (r.get("namespace") or "").strip()
        if not ns:
            continue
        entry = {"namespace": ns}
        alias = (r.get("alias") or "").strip()
        if alias:
            entry["alias"] = alias
        out[svc] = entry
    return out


def add_send_account(data: dict, label: str, email: str, routes=None) -> dict:
    label = (label or "").strip()
    email = (email or "").strip()
    if not label:
        raise ValueError("account label is required")
    if not email:
        raise ValueError("account email is required")
    ledger = data.setdefault(SEND_ACCOUNTS_KEY, [])
    for a in ledger:
        if _norm(a.get("label")) == _norm(label):
            a["email"] = email
            if routes is not None:
                a["routes"] = _clean_routes(routes)
            return a
    entry = {"label": label, "email": email, "routes": _clean_routes(routes or {})}
    ledger.append(entry)
    return entry


def set_account_route(data: dict, label: str, service: str,
                      namespace: str, alias: str = "") -> dict:
    if service not in SEND_SERVICES:
        raise ValueError(f"unknown service '{service}' (expected one of {list(SEND_SERVICES)})")
    a = get_send_account(data, label)
    if a is None:
        raise ValueError(f"send account not found: {label}")
    ns = (namespace or "").strip()
    if not ns:
        raise ValueError("namespace is required")
    route = {"namespace": ns}
    alias = (alias or "").strip()
    if alias:
        route["alias"] = alias
    a.setdefault("routes", {})[service] = route
    return route


def set_account_signature(data: dict, label: str, signature: str, *,
                          clear: bool = False) -> dict:
    a = get_send_account(data, label)
    if a is None:
        raise ValueError(f"send account not found: {label}")
    sig = (signature or "").strip()
    if clear:
        if sig:
            raise ValueError(
                "clear と署名の値が同時に渡されています — どちらか一方にしてください "
                "(clear は署名を消すだけ、設定は clear なしで)")
        a.pop("signature", None)
        return a
    if not sig:
        raise ValueError(
            "signature が空です — 設定するなら値を渡してください。"
            "署名を消すのは明示 clear のときだけです (空文字では消しません)")
    a["signature"] = sig
    return a


def remove_send_account(data: dict, label: str) -> None:
    key = _norm(label)
    ledger = list_send_accounts(data)
    kept = [a for a in ledger
            if _norm(a.get("label")) != key and _norm(a.get("email")) != key]
    if len(kept) == len(ledger):
        raise ValueError(f"send account not found: {label}")
    data[SEND_ACCOUNTS_KEY] = kept


def resolve_route(data: dict, service: str, label: str = "") -> Optional[dict]:
    if service not in SEND_SERVICES:
        raise ValueError(f"unknown service '{service}' (expected one of {list(SEND_SERVICES)})")
    target = label.strip() if (label and label.strip()) else get_send_identity(data)
    a = get_send_account(data, target)
    if a is None:
        return None
    route = (a.get("routes") or {}).get(service)
    if not route or not route.get("namespace"):
        return None
    return {
        "label": a.get("label"),
        "email": a.get("email"),
        "service": service,
        "namespace": route.get("namespace"),
        "alias": route.get("alias"),
        "signature": a.get("signature", ""),
    }


class PermalinkIdentityMissing(ValueError):
    pass


def build_gmail_permalink(from_addr: str, message_id: str) -> str:
    frm = (from_addr or "").strip()
    if not frm:
        raise PermalinkIdentityMissing(
            "from_addr (送信 identity) が空です — 送信元は証跡記録前に台帳解決済みのはず。"
            "呼び出し側の配線ミスの可能性があります")
    mid = (message_id or "").strip().strip("<>").strip()
    if not mid or "@" not in mid:
        return ""
    from urllib.parse import quote
    query = quote("rfc822msgid:" + mid, safe="")
    return f"https://mail.google.com/mail/u/{frm}/#search/{query}"


def check_send_from(data: dict, from_value: str, label: str = "") -> tuple:
    if not list_send_accounts(data):
        return (False,
                "送信アカウント台帳が空です。取り違え照合の土台が無いまま送信はしません "
                "(ms-176 e-6608 = 外部発行は取り消せないため、ここは止めます)。"
                "登録は /beacon-sales-email の Step 2 (送信アカウントの登録) が正規の経路です。"
                "その Step が叩くコマンドは "
                "beacon sales identity add \"<会社/個人など呼び名>\" "
                "--email \"<アドレス>\" です (ms-160 e-5981 で CLI 動詞になりました)")
    target = label.strip() if (label and label.strip()) else get_send_identity(data)
    entry = get_send_account(data, target) if target else None
    if entry is not None:
        expected = entry.get("email", "")
        who = entry.get("label", "")
        if not from_value or not from_value.strip():
            return (False, f"from が空です。台帳 '{who}' の identity は '{expected}'。"
                           "from を明示してください")
        if _norm(from_value) == _norm(expected):
            return (True, f"from='{from_value}' は台帳 '{who}' ({expected}) と一致")
        return (False, f"from='{from_value}' が台帳 '{who}' ({expected}) と"
                       "一致しません。取り違えの恐れ。送信を止めます")
    pinned = get_send_identity(data)
    if not pinned:
        return (False, "送信 identity が未設定です。先に pin してください "
                       "(取り違え防止のため、from を明示せず送信しません)")
    if not from_value or not from_value.strip():
        return (False, f"from が空です。pin された identity は '{pinned}'。"
                       "from を明示してください")
    if from_value.strip().lower() == pinned.strip().lower():
        return (True, f"from='{from_value}' は pin された identity と一致")
    return (False, f"from='{from_value}' が pin された identity '{pinned}' と"
                   "一致しません。取り違えの恐れ。送信を止めます")


def skeleton_field_gaps(data: dict, opp: dict) -> list:
    gaps = []
    if _amount_is_unset(opp.get("goal_amount")) and _amount_is_unset(opp.get("amount")):
        gaps.append({
            "field": "goal_amount",
            "label": "想定金額",
            "why": "見込み売上 (金額 × フェーズ成約率) に 0 円として積まれ、"
                   "パイプラインが実態より小さく見えます",
            "how": f"beacon opportunity amount {opp.get('id', '<opp-id>')} <円>",
        })
    if not (opp.get("deadline") or "").strip():
        gaps.append({
            "field": "deadline",
            "label": "期日",
            "why": "期日リマインダ / 締切精査 (beacon deadline due) にこの商談が"
                   "一度も乗りません (前進ゲートの遷移日は判定予定日で、商談の期日とは別)",
            "how": f"beacon opportunity deadline {opp.get('id', '<opp-id>')} "
                   f"<YYYY-MM-DD>",
        })
    return gaps


def format_skeleton_gap_echo(gaps: list, *, event: str) -> str:
    if not gaps:
        return ""
    lines = [f"ℹ {event}。この機会に、まだ空いている商談の骨格を埋めておけます "
             f"(任意 — 埋めずに進んで構いません):"]
    for g in gaps:
        lines.append(f"    {g['label']} が未設定 — {g['why']}")
        lines.append(f"      → {g['how']}")
    return "\n".join(lines)


OUTWARD_SEND_CHANNELS = ("email", "slack")


def send_ledger_gap_warning(data: dict, *, direction: str, channel: str) -> str:
    if direction != COMM_OUTBOUND:
        return ""
    if _norm(channel) not in OUTWARD_SEND_CHANNELS:
        return ""
    if list_send_accounts(data):
        return ""
    return ("⚠ 送信アカウント台帳が空のまま、外部への送信 (" + (channel or "") + ") が"
            "記録されました。取り違え照合 (送信前ゲート) が土台無しで機能していません。"
            "次の送信の前に登録してください — 正規の経路は /beacon-sales-email の Step 2 "
            "(送信アカウントの登録)。その Step が叩くコマンドは "
            "beacon sales identity add \"<呼び名>\" --email \"<アドレス>\" "
            "(ms-160 e-5981 で CLI 動詞になりました)")


def build_sales_project(name: str, objective: str, *, retro_day: str = "monday",
                        disclosure_policy: Optional[dict] = None) -> dict:
    data = {
        "name": name,
        "objective": objective,
        "profession": "sales",
        "milestones": [],
        "opportunities": [],
        "accounts": [],
        "acquisitions": [],
        "account_phases": [dict(p) for p in DEFAULT_ACCOUNT_PHASES],
        "opportunity_phases": [dict(p) for p in DEFAULT_OPPORTUNITY_PHASES],
        "prospect_phases": default_prospect_phase_defs(),
        "opportunity_phase_frame": OPPORTUNITY_PHASE_MACRO_FRAME,
        "retro_day": retro_day,
    }
    if disclosure_policy is not None:
        data["disclosure_policy"] = disclosure_policy
    return data


ACQUISITION_STATUSES = ("todo", "in_progress", "done")


def next_acquisition_id(data: dict) -> str:
    ids = [a.get("id", "") for a in data.get("acquisitions", [])]
    return _next_prefixed_id(ids, "acq-")


def find_acquisition(data: dict, acquisition_id: str) -> Optional[dict]:
    for a in data.get("acquisitions", []):
        if a.get("id") == acquisition_id:
            return a
    return None


def acquisition_add(data: dict, title: str, *, description: str = "",
                    assignee: str = "", created_at: str = "",
                    created_by: str = "") -> str:
    if not title or not title.strip():
        raise ValueError("Acquisition title is required")
    acq_id = next_acquisition_id(data)
    acq = work_model.new_target(
        acq_id, title.strip(), created_at=created_at, created_by=created_by,
        assignee=assignee, description=(description or "").strip(),
        work_items=[])
    data.setdefault("acquisitions", []).append(acq)
    return acq_id


def acquisition_set_status(data: dict, acquisition_id: str, status: str, *,
                           at: str = "", reason: str = "",
                           acknowledge: bool = False) -> dict:
    acq = find_acquisition(data, acquisition_id)
    if acq is None:
        raise ValueError(f"Acquisition not found: {acquisition_id}")
    if status not in ACQUISITION_STATUSES:
        hint = ""
        if status == "observing":
            hint = (" — observing は廃止されました。打ち切り (discontinuation) は "
                    "`beacon acquisition delete <acq-id>` を使ってください")
        raise ValueError(
            f"status must be one of {list(ACQUISITION_STATUSES)}, got {status!r}{hint}")
    import core
    core.validate_lifecycle_transition("acquisition", acq.get("status", ""), status)
    if status == work_model.DONE_STATUS:
        work_model.mark_done(acq, at=at, actor=work_base.current_actor(),
                             reason=reason, acknowledge=acknowledge,
                             verb="acquisition status done")
    else:
        acq["status"] = status
    return acq


def acquisition_cancel(data: dict, acquisition_id: str, *, reason: str = "",
                       actor: str = "", at: str = "",
                       acknowledge: bool = False) -> dict:
    acq = find_acquisition(data, acquisition_id)
    if acq is None:
        raise ValueError(f"Acquisition not found: {acquisition_id}")
    work_base.stamp_cancel(acq, reason=reason, actor=actor or work_base.current_actor(),
                           at=at, acknowledge=acknowledge,
                           verb="acquisition cancel")
    return acq


def backfill_target_labels(data: dict) -> int:
    n = 0
    for acc in data.get("accounts", []):
        if work_model.ensure_target_label(acc):
            n += 1
    for opp in data.get("opportunities", []):
        if work_model.ensure_target_label(opp):
            n += 1
    return n


def project_targets(data: dict) -> list:
    targets = []
    for opp in data.get("opportunities", []):
        if opp.get("status") == work_model.CANCELLED_STATUS:
            continue
        activities = opp.get("activities", [])
        total = len(activities)
        done = sum(1 for a in activities
                   if a.get("status") == work_model.DONE_STATUS)
        live_ctr = live_contracts(opp)
        contracts_summary = {
            "total": len(live_ctr),
            "signed": sum(1 for c in live_ctr
                          if c.get("status") == CONTRACT_SIGNED),
            "gating_signed": any(c.get("gating") and c.get("status") == CONTRACT_SIGNED
                                 for c in live_ctr),
        }
        targets.append({
            "id": opp.get("id", ""),
            "label": work_model.target_label(opp),
            "status": opp.get("status", ""),
            "kind": "opportunity",
            "work_items_total": total,
            "work_items_done": done,
            "detail": {
                "phase": opp.get("phase", ""),
                "who_has_the_ball": effective_ball(opp),
                "goal_amount": opp.get("goal_amount"),
                "probability": opp.get("probability"),
                "deadline": opp.get("deadline", ""),
                "account_id": opp.get("account_id"),
                "contracts": contracts_summary,
            },
        })
    for acq in data.get("acquisitions", []):
        if acq.get("status") == work_model.CANCELLED_STATUS:
            continue
        items = acq.get("work_items", [])
        total = len(items)
        done = sum(1 for w in items
                   if w.get("status") == work_model.DONE_STATUS)
        targets.append({
            "id": acq.get("id", ""),
            "label": work_model.target_label(acq),
            "status": acq.get("status", ""),
            "kind": "acquisition",
            "work_items_total": total,
            "work_items_done": done,
            "detail": {"description": acq.get("description", "")},
        })
    return targets
