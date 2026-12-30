from __future__ import annotations

SYNTHETIC_PROFESSION = "compliance"

SYNTHETIC_DESCRIPTOR = {
    "kind": "obligation",
    "label": "義務",
    "profession": SYNTHETIC_PROFESSION,
    "type": "single-shot",
    "id_prefix": "obl-",
    "collection": "obligations",
    "decomposition": {"id_field": "id", "arms": ["duties", "attestations"]},
    "work_item_arm": {"arm": "duties", "item_type": None, "kind": "duty"},
    "evidence_arms": [{"arm": "attestations", "item_type": None}],
    "phases": [
        {"key": "raised", "label": "発生"},
        {"key": "reviewed", "label": "審査"},
        {"key": "discharged", "label": "履行", "terminal": True},
    ],
    "fields": [{"key": "authority", "label": "根拠法", "required": False}],
}


def build_synthetic_project(*, duty_overdue: bool = True) -> dict:
    return {
        "name": "Compliance",
        "profession": SYNTHETIC_PROFESSION,
        "milestones": [],
        "target_classes": [dict(SYNTHETIC_DESCRIPTOR)],
        "obligations": [
            {
                "id": "obl-1",
                "kind": "obligation",
                "label": "個人情報の年次点検",
                "status": "raised",
                "phase": "raised",
                "phase_history": [],
                "who_has_the_ball": "self",
                "occupation": {"session_id": "sv-comp"},
                "duties": [
                    {"id": "duty-1", "description": "点検レポート提出",
                     "deadline": "2026-08-06" if duty_overdue else "2099-01-01",
                     "status": "todo"},
                ],
                "attestations": [
                    {"id": "att-1", "description": "提出済み証跡"},
                ],
            },
        ],
    }
