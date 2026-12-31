REVIEW_NODES = [
    {
        "id": "pr-open",
        "grep_pattern": r"beacon pr (add|create)|gh pr create",
        "skill": "/beacon-review-run",
        "fires": ["ax", "maintainability"],
        "commands": ["beacon pr add", "beacon pr create", "gh pr create"],
    },
    {
        "id": "target-close",
        "grep_pattern": r"beacon (milestone (done|close|observe)|operation close)( |$)",
        "skill": "/beacon-review-run",
        "fires": ["philosophy", "attainment"],
        "commands": [
            "beacon milestone done",
            "beacon milestone close",
            "beacon milestone observe",
            "beacon operation close",
        ],
    },
]


def node_by_id(node_id):
    for n in REVIEW_NODES:
        if n["id"] == node_id:
            return n
    return None


def grep_patterns():
    return [(n["id"], n["grep_pattern"]) for n in REVIEW_NODES]
