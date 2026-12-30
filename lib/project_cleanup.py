from __future__ import annotations

import re

_TEST_NAME_PATTERNS = (
    re.compile(r"phase\d*-?test", re.IGNORECASE),
    re.compile(r"(^|[-_ ])test([-_ ]|$)", re.IGNORECASE),
    re.compile(r"beacon[-_ ]test", re.IGNORECASE),
    re.compile(r"idle[-_ ]?wake[-_ ]?test", re.IGNORECASE),
)


def _matches_test_name(text: str) -> bool:
    if not text:
        return False
    return any(p.search(text) for p in _TEST_NAME_PATTERNS)


def project_signals(project: dict) -> list[str]:
    signals: list[str] = []

    name = project.get("name", "") or ""
    pid = project.get("project_id", "") or project.get("id", "") or ""
    if _matches_test_name(name) or _matches_test_name(pid):
        signals.append("test_named")

    if not project.get("owner"):
        signals.append("ownerless")

    if "created_at" in project and not project.get("created_at"):
        signals.append("empty_created_at")

    return signals


def detect_orphan_candidates(
    projects: list[dict],
    *,
    current_project_id: str | None = None,
) -> list[dict]:
    candidates: list[dict] = []
    for p in projects:
        pid = p.get("project_id", "") or p.get("id", "")
        if current_project_id and pid == current_project_id:
            continue
        if p.get("archived"):
            continue
        signals = project_signals(p)
        if not signals:
            continue
        candidates.append({
            "project_id": pid,
            "name": p.get("name", "") or "",
            "owner": p.get("owner", "") or "",
            "signals": signals,
            "confidence": "high" if len(signals) >= 2 else "medium",
        })

    _rank = {"high": 0, "medium": 1}
    candidates.sort(key=lambda c: (_rank.get(c["confidence"], 9), c["name"]))
    return candidates


def build_archive_plan(
    candidates: list[dict],
    *,
    limit: int | None = None,
) -> list[dict]:
    plan = list(candidates)
    if isinstance(limit, int) and limit > 0:
        plan = plan[:limit]
    return plan


def format_orphan_report(candidates: list[dict], total_scanned: int) -> str:
    if not candidates:
        return (
            f"掃除候補は見つかりませんでした（{total_scanned} プロジェクトを走査、"
            "変更なし）。"
        )

    lines = [
        f"掃除候補: {len(candidates)} 件 / {total_scanned} プロジェクト走査"
        "（read-only、まだ何も archive していません）",
        "",
    ]
    for c in candidates:
        owner = c["owner"][:14] if c["owner"] else "NONE"
        lines.append(
            f"  [{c['confidence']:>6}] {c['project_id']}"
            f"  «{c['name']}»  owner={owner}"
        )
        lines.append(f"           signals: {', '.join(c['signals'])}")
    lines.append("")
    lines.append(
        "→ 消す実行は別ステップ（e-4028: dry-run 目視 → 確認フラグ付きで一括 archive）。"
    )
    return "\n".join(lines)


def assess_signal_coverage(projects: list[dict]) -> dict:
    rows = projects or []
    any_ownerless = any(not p.get("owner") for p in rows)
    any_created_at_field = any("created_at" in p for p in rows)

    coverage: dict = {
        "test_named": {
            "status": "effective",
            "reason": "name / id は常に listing に載るため判定可能",
        },
    }

    if any_ownerless:
        coverage["ownerless"] = {
            "status": "effective",
            "reason": "owner 欠落の project が listing に含まれる",
        }
    else:
        coverage["ownerless"] = {
            "status": "degraded",
            "reason": ("owner 欠落の project が 1 件も見えない。非 admin の scan は "
                       "ownerless project を API が隠す (e-2794) ため、"
                       "『ownerless の orphan は無い』とは断定できない"),
        }

    if any_created_at_field:
        coverage["empty_created_at"] = {
            "status": "effective",
            "reason": "created_at フィールドを持つ row があり空判定が可能",
        }
    else:
        coverage["empty_created_at"] = {
            "status": "degraded",
            "reason": ("標準 listing は created_at を運ばないため判定不能 "
                       "(richer な行を渡した caller のみ有効)"),
        }

    return coverage


def format_coverage_note(coverage: dict) -> str:
    if not coverage:
        return ""
    degraded = [(k, v) for k, v in coverage.items()
                if (v or {}).get("status") == "degraded"]
    if not degraded:
        return "シグナル網羅: 全シグナルが有効に効いています。"

    lines = [
        f"⚠ シグナル網羅: {len(degraded)} 件のシグナルが本番で縮退しています "
        "(= 判定の冗長性が下がっているため、confidence ラベルより人間の確認を信頼してください)：",
    ]
    for name, info in degraded:
        lines.append(f"  - {name}: {info.get('reason', '')}")
    return "\n".join(lines)


def bind_confirmed_plan(
    candidates: list[dict],
    confirmed_ids,
    *,
    limit: int | None = None,
) -> dict:
    confirmed = {c for c in (confirmed_ids or []) if c}
    by_id = {c.get("project_id", ""): c for c in candidates}
    candidate_ids = set(by_id)

    matched = [c for c in candidates if c.get("project_id", "") in confirmed]
    if isinstance(limit, int) and limit > 0:
        plan = matched[:limit]
        dropped_by_limit = [c.get("project_id", "") for c in matched[limit:]]
    else:
        plan = matched
        dropped_by_limit = []

    skipped_missing = sorted(confirmed - candidate_ids)
    unreviewed_new = [c for c in candidates
                      if c.get("project_id", "") not in confirmed]

    return {
        "plan": plan,
        "skipped_missing": skipped_missing,
        "unreviewed_new": unreviewed_new,
        "dropped_by_limit": dropped_by_limit,
    }
