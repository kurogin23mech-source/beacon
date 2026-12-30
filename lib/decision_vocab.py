#!/usr/bin/env python3
from __future__ import annotations


DECIDED_BY: frozenset[str] = frozenset(
    {
        "autonomous-AI",
        "AI-proposed-human-chose",
        "human-delegated",
        "programmatic",
    }
)


KNOWN_DECISION_KINDS: frozenset[str] = frozenset(
    {
        "dm-send", "scope-approval",
        "task-done", "completion-verdict", "review-adjudication", "log-backstop",
        "gate-judgement",
        "disposition",
        "implementation-reason",
    }
)


RETIRED_DECISION_KINDS: dict[str, str] = {
    "trek-review":
        "【引退した種別】共同作業空間 (Trek) の leader が配下の作業を検分した判断。"
        "ms-185 で Trek 本体を落としたため、この判断を書く継ぎ目は無くなりました。",
    "halt":
        "【引退した種別】自律で進んでいる作業の綱を引いて止めた判断。ms-185 で Trek "
        "本体を落としたため、この判断を書く継ぎ目は無くなりました。",
    "resume":
        "【引退した種別】綱を引いて止めた作業を再開させた判断。ms-185 で Trek 本体を "
        "落としたため、この判断を書く継ぎ目は無くなりました。",
}


def explain_retired_decision_kind(kind: str) -> str:
    return RETIRED_DECISION_KINDS.get(kind, "")
