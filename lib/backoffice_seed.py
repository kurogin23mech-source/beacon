from __future__ import annotations


BACKOFFICE_PROFESSION = "backoffice"


BACKOFFICE_TARGET_CLASSES = [
    {
        "kind": "contract",
        "label": "契約",
        "profession": BACKOFFICE_PROFESSION,
        "type": "single-shot",
        "id_prefix": "ctr-",
        "collection": "contracts",
        "decomposition": {"id_field": "id", "arms": ["work_items", "evidence"]},
        "fields": [
            {"key": "counterparty", "label": "相手方", "type": "string",
             "required": True},
            {"key": "amount", "label": "契約金額", "type": "money"},
        ],
        "phases": [
            {"key": "drafting", "label": "起草"},
            {"key": "legal_review", "label": "法務レビュー",
             "fields": [
                 {"key": "reviewer", "label": "レビュー依頼先", "type": "string"},
                 {"key": "risk", "label": "想定リスク", "type": "text"},
             ]},
            {"key": "signed", "label": "締結", "terminal": True},
        ],
    },
    {
        "kind": "evaluation",
        "label": "評価",
        "profession": BACKOFFICE_PROFESSION,
        "type": "single-shot",
        "id_prefix": "ev-",
        "collection": "evaluations",
        "decomposition": {"id_field": "id", "arms": ["work_items", "evidence"]},
        "fields": [
            {"key": "subject", "label": "対象者", "type": "string",
             "required": True},
        ],
        "phases": [
            {"key": "goal_setting", "label": "目標設定"},
            {"key": "mid_review", "label": "中間レビュー"},
            {"key": "final", "label": "期末評価", "terminal": True},
        ],
    },
    {
        "kind": "monthly_close",
        "label": "月次決算",
        "profession": BACKOFFICE_PROFESSION,
        "type": "persistent",
        "id_prefix": "mc-",
        "collection": "monthly_closes",
        "decomposition": {"id_field": "id", "arms": ["work_items", "evidence"]},
        "fields": [
            {"key": "period", "label": "対象月", "type": "string",
             "required": True},
        ],
        "phases": [
            {"key": "aggregating", "label": "集計"},
            {"key": "review", "label": "レビュー"},
            {"key": "closed", "label": "確定", "terminal": True},
        ],
    },
    {
        "kind": "attendance_watch",
        "label": "勤怠ウォッチ",
        "profession": BACKOFFICE_PROFESSION,
        "type": "persistent",
        "id_prefix": "aw-",
        "collection": "attendance_watches",
        "decomposition": {"id_field": "id", "arms": ["work_items", "evidence"]},
        "fields": [
            {"key": "department", "label": "対象部署", "type": "string"},
        ],
        "phases": [],
    },
]


def build_backoffice_project(name: str, objective: str = "", *,
                             retro_day: str = "monday",
                             disclosure_policy: dict | None = None) -> dict:
    import copy
    project = {
        "name": name,
        "objective": objective,
        "profession": BACKOFFICE_PROFESSION,
        "milestones": [],
        "retro_day": retro_day,
        "target_classes": copy.deepcopy(BACKOFFICE_TARGET_CLASSES),
    }
    if disclosure_policy is not None:
        project["disclosure_policy"] = disclosure_policy
    return project
