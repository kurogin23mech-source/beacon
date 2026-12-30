from __future__ import annotations

import re

import work_model as _wm

DERIVED_PR_INTENT_KIND = "pr-intent"

DEDUP_SCAN_LIMIT = 2000


def normalize_pr_number(pr_number) -> str:
    if pr_number is None:
        return ""
    return str(pr_number).strip()


def build_pr_intent_decision(pr_number, title: str, intent: str, *,
                             decided_by: str):
    intent = (intent or "").strip()
    pr = normalize_pr_number(pr_number)
    if not intent or not pr:
        return None
    return {
        "kind": DERIVED_PR_INTENT_KIND,
        "decision": (title or "").strip() or f"PR#{pr}",
        "rationale": intent,
        "decided_by": decided_by,
        "evidence": [f"pr:{pr}"],
    }


def iter_pr_intent_artifacts(data: dict):
    for ms in (data.get("milestones") or []):
        for entry in (ms.get("entries") or []):
            if entry.get("type") != "pr":
                continue
            meta = entry.get("meta") or {}
            intent = (meta.get("intent") or "").strip()
            if not intent:
                continue
            yield (meta.get("pr_number"), entry.get("description") or "", intent)


def covered_pr_numbers(existing_decisions) -> set:
    covered: set = set()
    for d in (existing_decisions or []):
        if (d.get("kind") or "") != DERIVED_PR_INTENT_KIND:
            continue
        for ev in (d.get("evidence") or []):
            if isinstance(ev, str) and ev.startswith("pr:"):
                covered.add(ev[len("pr:"):])
    return covered


_TARGET_REF_RE = re.compile(
    r"(?<![0-9A-Za-z-])("
    + "|".join(re.escape(p) for p in
               sorted(_wm.known_target_prefixes(), key=len, reverse=True))
    + r")([0-9A-Za-z]+)")


def target_ids_in_text(*texts) -> list:
    found = []
    pat = _TARGET_REF_RE
    for text in texts:
        for m in pat.finditer(str(text or "")):
            tid = m.group(1) + m.group(2)
            if tid not in found:
                found.append(tid)
    return found


def resolve_target_from_text(*texts) -> str:
    found = target_ids_in_text(*texts)
    return found[0] if len(found) == 1 else ""

def _arm_contains(items, work_item_id: str, arm: str) -> bool:
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if (item.get("id") or "").strip() == work_item_id:
            return True
        if _arm_contains(item.get(arm), work_item_id, arm):
            return True
    return False


def resolve_target_from_work_item(data: dict, work_item_id: str) -> str:
    wid = (work_item_id or "").strip()
    if not wid or not isinstance(data, dict):
        return ""
    import occupation
    nested = []
    for item, target, arm in occupation.iter_work_items(data):
        if not isinstance(item, dict) or not isinstance(target, dict):
            continue
        if (item.get("id") or "").strip() == wid:
            return (target.get("id") or "").strip()
        nested.append((item, target, arm))
    for item, target, arm in nested:
        if _arm_contains(item.get(arm), wid, arm):
            return (target.get("id") or "").strip()
    return ""


def work_item_id_exists(data: dict, work_item_id: str) -> bool:
    wid = (work_item_id or "").strip()
    if not wid or not isinstance(data, dict):
        return False
    import occupation
    manifest = occupation.profession_manifest(data) or {}
    for tc in manifest.get("target_classes") or []:
        collection = (tc.get("collection") or "").strip()
        if not collection:
            continue
        arms = []
        wia = (tc.get("work_item_arm") or {}).get("arm")
        if wia:
            arms.append(wia)
        for arm in tc.get("arms") or ():
            if arm and arm not in arms:
                arms.append(arm)
        for record in data.get(collection) or []:
            if not isinstance(record, dict):
                continue
            for arm in arms:
                if _arm_contains(record.get(arm), wid, arm):
                    return True
    return False


def is_known_target_id(value: str) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    return target_ids_in_text(text) == [text]
