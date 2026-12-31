import json as _json
import os as _os
import re as _re

import transition_approval as _ta

REVIEW_ATTAINMENT = "attainment"
REVIEW_PHILOSOPHY = "philosophy"
REVIEW_AX = "ax"

MODE_DIFF = "diff"
MODE_FULL_SURFACE = "full-surface"
MODE_WHOLE_TARGET = "whole-target"
MODE_DECISION_AUDIT = "decision-audit"
ARTIFACT_MODES = (MODE_DIFF, MODE_FULL_SURFACE, MODE_WHOLE_TARGET,
                  MODE_DECISION_AUDIT)

_BUILTIN_REVIEW_TYPES = {
    REVIEW_AX: {
        "id": REVIEW_AX,
        "judge_run": True,
        "label": "AX (AI-Experience interface drift)",
        "origin": {"kind": "repo-file", "ref": "skills/ax-review/principles.md"},
    },
    REVIEW_PHILOSOPHY: {
        "id": REVIEW_PHILOSOPHY,
        "judge_run": True,
        "label": "思想 (drift vs SPEC / vision)",
        "origin": {"kind": "doc", "required": True},
    },
}


def install_root():
    return _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))


def _install_root():
    return install_root()


def _default_skills_dir():
    return _os.path.join(_install_root(), "skills")


def load_review_types(skills_dir=None):
    reg = {k: dict(v) for k, v in _BUILTIN_REVIEW_TYPES.items()}
    d = skills_dir or _default_skills_dir()
    try:
        names = _os.listdir(d)
    except OSError:
        return reg
    for name in names:
        path = _os.path.join(d, name, "review-type.json")
        if not _os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                desc = _json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(desc, dict):
            continue
        tid = (desc.get("id") or "").strip()
        if not tid:
            continue
        reg[tid] = desc
    return reg


def judge_run_review_types(skills_dir=None):
    return {k: v for k, v in load_review_types(skills_dir).items()
            if v.get("judge_run")}

INDEPENDENCE_CONTRACT = (
    "この bundle が判定の完全な入力です。実装者セッションの会話文脈・コミットの"
    "意図説明・『本当はこうするつもり』を一切参照しないでください (AX 原典 §2 "
    "計器の必然)。原典 (origin) と機械採取した差分 (artifact) だけから判定する。"
    "文脈ゼロでない judge は計器として無効です。"
)


def surface_snapshot_artifact(probes, *, target_ref):
    return {
        "kind": "surface-snapshot",
        "ref": target_ref,
        "probes": list(probes or []),
    }


def whole_target_artifact(commits, *, target_id, truncated=False):
    return {
        "kind": "whole-target",
        "ref": target_id,
        "commits": list(commits or []),
        "truncated": bool(truncated),
    }


BOOKKEEPING_PATH_PREFIXES = (".beacon/",)


def unquote_git_path(ref):
    if len(ref) < 2 or not (ref.startswith('"') and ref.endswith('"')):
        return ref
    body = ref[1:-1]
    out = bytearray()
    i = 0
    while i < len(body):
        ch = body[i]
        if ch != "\\":
            out.extend(ch.encode("utf-8"))
            i += 1
            continue
        nxt = body[i + 1:i + 2]
        if nxt and nxt in "01234567" and len(body) >= i + 4:
            try:
                out.append(int(body[i + 1:i + 4], 8))
                i += 4
                continue
            except ValueError:
                pass
        simple = {"n": 10, "t": 9, "r": 13, '"': 34, "\\": 92}
        if nxt in simple:
            out.append(simple[nxt])
            i += 2
            continue
        out.extend(ch.encode("utf-8"))
        i += 1
    return out.decode("utf-8", "replace")


def _strip_ab_prefix(path):
    return path[2:] if path[:2] in ("a/", "b/") else path


_SIDE_LINE_PREFIXES = ("rename from ", "rename to ", "copy from ", "copy to ")


def _side_line_paths(section_lines):
    out = []
    for line in section_lines[1:]:
        for pre in _SIDE_LINE_PREFIXES:
            if line.startswith(pre):
                p = unquote_git_path(line[len(pre):].rstrip("\n"))
                if p:
                    out.append(p)
                break
    return out


def _diff_git_line_paths(head):
    if not head.startswith("diff --git "):
        return []
    rest = head[len("diff --git "):]
    toks = _re.findall(r'"[^"]*"|\S+', rest)
    if len(toks) == 2:
        return [p for p in (_strip_ab_prefix(unquote_git_path(t)) for t in toks) if p]
    if not rest.startswith("a/"):
        return []
    cands = [(rest[2:i], rest[i + 3:])
             for i in range(len(rest)) if rest.startswith(" b/", i)]
    same = [c for c in cands if c[0] == c[1]]
    if same:
        return [p for p in same[0] if p]
    out = []
    for src, dst in cands:
        out.extend(p for p in (src, dst) if p)
    return out


def _diff_section_paths(section_lines):
    paths = []
    for line in section_lines:
        if line.startswith("--- ") or line.startswith("+++ "):
            ref = _strip_ab_prefix(unquote_git_path(line[4:].strip()))
            if ref == "/dev/null" or not ref:
                continue
            paths.append(ref)
    if not paths and section_lines:
        sides = _side_line_paths(section_lines)
        if len(sides) >= 2:
            return sides
        paths.extend(_diff_git_line_paths(section_lines[0].rstrip("\n")))
    return paths


def strip_bookkeeping_from_diff(diff_text, prefixes=BOOKKEEPING_PATH_PREFIXES):
    if not diff_text:
        return diff_text, []
    lines = diff_text.splitlines(keepends=True)
    starts = [i for i, L in enumerate(lines) if L.startswith("diff --git ")]
    if not starts:
        return diff_text, []
    kept = list(lines[:starts[0]])
    dropped = []
    bounds = starts + [len(lines)]
    for i in range(len(starts)):
        section = lines[bounds[i]:bounds[i + 1]]
        paths = _diff_section_paths(section)
        hit = next((p for p in paths
                    if any(p.startswith(pre) for pre in prefixes)), None)
        if hit is None:
            kept.extend(section)
        else:
            dropped.append((hit, sum(len(L) for L in section)))
    return "".join(kept), dropped


def bookkeeping_drop_gap(dropped):
    if not dropped:
        return ""
    total = sum(n for _, n in dropped)
    shown = ", ".join(f"{p} ({n:,} 字)" for p, n in dropped[:5])
    more = f" ほか {len(dropped) - 5} ファイル" if len(dropped) > 5 else ""
    return (f"artifact から Beacon 自身の作業記録 {len(dropped)} ファイル "
            f"(合計 {total:,} 字) を外しました: {shown}{more}。"
            f"これらは実装者セッションの意図説明 (作業記録の behavior / セッション"
            f"ログの summary / タスクの motivation) を含むため、独立性の契約が"
            f"読むなと言う対象です。**差分のこの部分は判定に入っていません。**")


def _origin_slot(origin_id, origin_content, provenance):
    slot = {"id": origin_id, "content": origin_content}
    if provenance:
        slot.update({k: v for k, v in provenance.items() if v})
    return slot


def strip_artifact_bookkeeping(artifact, prefixes=BOOKKEEPING_PATH_PREFIXES):
    if not isinstance(artifact, dict):
        return artifact, []
    dropped = []
    kind = artifact.get("kind")
    if kind == "diff":
        content, d = strip_bookkeeping_from_diff(artifact.get("content") or "", prefixes)
        if d:
            artifact = {**artifact, "content": content}
            dropped.extend(d)
    elif kind == "whole-target":
        commits, changed = [], False
        for entry in artifact.get("commits") or []:
            if isinstance(entry, dict) and entry.get("diff"):
                text, d = strip_bookkeeping_from_diff(entry["diff"], prefixes)
                if d:
                    entry = {**entry, "diff": text}
                    dropped.extend(d)
                    changed = True
            commits.append(entry)
        if changed:
            artifact = {**artifact, "commits": commits}
    return artifact, dropped


def judge_artifact(artifact, gaps):
    artifact, dropped = strip_artifact_bookkeeping(artifact)
    if dropped:
        gaps = list(gaps or [])
        gaps.append(bookkeeping_drop_gap(dropped))
    return artifact, list(gaps or [])


def assemble_review_context(review_type, *, origin_id, origin_content,
                            diff_text, mode, target_ref, gaps=None,
                            known_judge_types=None, external_references=None,
                            implementer_model="", artifact=None,
                            origin_provenance=None, head_sha="", followup=None):
    if known_judge_types is None:
        known_judge_types = set(judge_run_review_types().keys())
    if review_type not in known_judge_types:
        allowed = ", ".join(sorted(repr(t) for t in known_judge_types)) or "(none)"
        raise ValueError(
            f"assemble_review_context: unsupported review_type {review_type!r} "
            f"(judge-run reviews are {allowed}; register a new one by adding a "
            f"skills/<type>/review-type.json descriptor; {REVIEW_ATTAINMENT!r} "
            f"is human-gated, not a subagent judge)."
        )
    if mode not in ARTIFACT_MODES:
        raise ValueError(f"assemble_review_context: mode must be one of "
                         f"{ARTIFACT_MODES}, got {mode!r}.")
    if artifact is None:
        artifact = {"kind": "diff", "ref": target_ref, "content": diff_text}
    artifact, gaps = judge_artifact(artifact, gaps)
    return {
        "review_type": review_type,
        "mode": mode,
        "target_ref": target_ref,
        "head_sha": str(head_sha or "").strip(),
        "origin": _origin_slot(origin_id, origin_content, origin_provenance),
        "artifact": artifact,
        "independence_contract": INDEPENDENCE_CONTRACT,
        "external_references": list(external_references or []),
        "implementer_model": implementer_model or "",
        "gaps": list(gaps or []),
        **({"followup": followup} if followup else {}),
    }


ATTAINMENT_JUDGE_CONTRACT = (
    "あなたは、対象 target が SPEC の目的 (§やる) / 受入条件を実際に満たしたかを、"
    "実装者の自己申告ではなく実コード・実挙動から独立に検証する judge です。"
    "この bundle (SPEC 原典 + 受入条件 + 対象参照 + 任意の差分) を入力に、各受入条件を "
    "met / partial / not-met で判定し、判定ごとに『どのコード / テスト / 実挙動を"
    "確認したか』の根拠を必ず添え、総合 verdict (attained / not-attained) を出して"
    "ください。重要: 最終 verdict の確定権は human にあります (SPEC 方針2)。あなたは"
    "証拠と判定案を生成するだけで、target の状態遷移を確定させません。実装者セッション"
    "の会話文脈・コミットの意図説明・『本当はこうするつもり』を一切参照しないでください "
    "(文脈ゼロの計器)。"
    " さらに (ms-119 / e-4579): bundle の backlog に列挙された未着手のタスク "
    "(優先度が高いか、まだ判断されていないもの) は、target が『必要と符号化した既知作業』です。attainment は AC "
    "(アウトカム) 軸で判定しますが、未着手の重要タスクは目的未達の強い prior です "
    "(掃除機がある≠掃除した)。各 backlog タスクについて done / superseded[なぜ不要か"
    "の理由必須] / blocks-attainment の disposition を提案し、根拠を添えてください。"
    "『重要だがパスして良い』とするなら superseded + 理由で明示し、silent に飛ばさない"
    "でください。"
)


def judge_model_independence(implementer_model, judge_model):
    im = (implementer_model or "").strip().lower()
    jm = (judge_model or "").strip().lower()
    if not im:
        return {"ok": True, "reason": "implementer_model unknown — cannot compare "
                "(set BEACON_IMPLEMENTER_MODEL to enable the check)."}
    if not jm:
        return {"ok": True, "reason": "judge_model unknown — cannot compare."}
    if im == jm:
        return {"ok": False, "reason": f"judge model ({jm}) == implementer model "
                f"({im}); a shared prior blind spot survives. Pick a different "
                f"judge model (--models) or confirm explicitly."}
    return {"ok": True, "reason": f"judge ({jm}) != implementer ({im})."}


def assemble_attainment_context(*, target_id, spec_origin_id, spec_content,
                                criteria, target_ref, diff_text="", gaps=None,
                                backlog=None, implementer_model=""):
    _attainment_artifact, gaps = judge_artifact(
        {"kind": "diff", "ref": target_ref, "content": diff_text}, gaps)
    return {
        "review_type": REVIEW_ATTAINMENT,
        "target_id": target_id,
        "target_ref": target_ref,
        "origin": {"id": spec_origin_id, "content": spec_content},
        "criteria": list(criteria or []),
        "artifact": _attainment_artifact,
        "verdict_ownership": "human",
        "judge_contract": ATTAINMENT_JUDGE_CONTRACT,
        "independence_contract": INDEPENDENCE_CONTRACT,
        "implementer_model": implementer_model or "",
        "gaps": list(gaps or []),
        "backlog": list(backlog or []),
    }


def batch_review_types_for_node(node, *, registry=None):
    if node == "pr-open":
        reg = judge_run_review_types() if registry is None else {
            k: v for k, v in registry.items() if v.get("judge_run")}
        out = [{"review": tid, "judge_run": True}
               for tid, desc in sorted(reg.items())
               if desc.get("fires_on") == "pr-open"]
        return out
    if node == "target-close":
        return [
            {"review": REVIEW_PHILOSOPHY, "judge_run": True},
            {"review": REVIEW_ATTAINMENT, "judge_run": False},
        ]
    return []


REVIEW_SHA_UNKNOWN = ""


def required_pr_open_review_types(registry=None):
    return [d["review"]
            for d in batch_review_types_for_node("pr-open", registry=registry)]


def derive_pr_review_obligations(*, required, performed, skipped, head_sha):
    req = []
    for t in (required or []):
        t = str(t or "").strip()
        if t and t not in req:
            req.append(t)

    head = str(head_sha or "").strip()
    head_known = bool(head)

    satisfied = []
    legacy_no_sha = []
    unpinned = {}
    stale_by_type = {}
    for rec in (performed or []):
        if not isinstance(rec, dict):
            continue
        rtype = str(rec.get("review_type") or "").strip()
        if not rtype or rtype not in req:
            continue
        if rtype in satisfied:
            continue
        rsha = str(rec.get("reviewed_sha") or "").strip()
        pinned = rec.get("sha_pinned", None)

        if pinned is False:
            unpinned.setdefault(
                rtype,
                "実施は記録されていますが、どの差分に対する実施か pin できて"
                "いません (記録時に head を確かめられなかった)")
            continue
        if not rsha:
            if pinned is None:
                if rtype not in legacy_no_sha:
                    legacy_no_sha.append(rtype)
            else:
                unpinned.setdefault(
                    rtype, "記録が sha を pin したと名乗っていますが空です")
            continue
        if head_known and rsha == head:
            satisfied.append(rtype)
            stale_by_type.pop(rtype, None)
            unpinned.pop(rtype, None)
        else:
            stale_by_type.setdefault(rtype, rsha)

    legacy_no_sha = [t for t in legacy_no_sha if t not in satisfied]
    _already = set(satisfied) | set(legacy_no_sha)
    skipped_out = []
    stale_skip_by_type = {}
    for s in (skipped or []):
        if isinstance(s, dict):
            rtype = str(s.get("review_type") or "").strip()
            at = str(s.get("skipped_at_sha") or "").strip()
            signal = str(s.get("signal") or "")
        else:
            rtype, at, signal = str(s or "").strip(), "", ""
        if not rtype or rtype not in req or rtype in _already:
            continue
        if any(x["review"] == rtype for x in skipped_out):
            continue
        if head_known and at and at == head:
            skipped_out.append({"review": rtype, "skipped_at_sha": at,
                                "signal": signal})
            stale_skip_by_type.pop(rtype, None)
        else:
            stale_skip_by_type.setdefault(rtype, at)

    credited = (set(satisfied) | set(legacy_no_sha)
                | {x["review"] for x in skipped_out})
    owed = [t for t in req if t not in credited]
    stale = [{"review": t, "reviewed_sha": stale_by_type[t]}
             for t in req if t in stale_by_type and t not in credited]
    unpinned_out = [{"review": t, "reason": unpinned[t]}
                    for t in req if t in unpinned and t not in credited]
    _stale_types = {x["review"] for x in stale}
    stale_skipped = [{"review": t, "skipped_at_sha": stale_skip_by_type[t]}
                     for t in req if t in stale_skip_by_type
                     and t not in credited and t not in _stale_types
                     and t not in unpinned]

    return {
        "head_sha": head,
        "head_known": head_known,
        "required": req,
        "owed": owed,
        "satisfied": satisfied,
        "legacy_no_sha": legacy_no_sha,
        "unpinned": unpinned_out,
        "stale": stale,
        "skipped": skipped_out,
        "stale_skipped": stale_skipped,
    }


def _finding_key(finding):
    f = (finding.get("file") or "").strip()
    line = finding.get("line")
    line = str(line).strip() if line is not None else ""
    title = " ".join((finding.get("title") or "").lower().split()).rstrip(".。 ")
    return (f, line, title)


def aggregate_review_reports(reports):
    merged = {}
    order = []
    by_type = {}
    review_ids = []
    for rep in reports or []:
        rtype = rep.get("review_type") or rep.get("review") or "?"
        if rtype not in review_ids:
            review_ids.append(rtype)
        findings = rep.get("findings") or []
        by_type[rtype] = len(findings)
        for fnd in findings:
            key = _finding_key(fnd)
            if key not in merged:
                merged[key] = {
                    "title": fnd.get("title", ""),
                    "file": fnd.get("file", ""),
                    "line": fnd.get("line"),
                    "severity": fnd.get("severity", ""),
                    "raised_by": [],
                    "consensus": 0,
                }
                order.append(key)
            m = merged[key]
            if rtype not in m["raised_by"]:
                m["raised_by"].append(rtype)
                m["consensus"] = len(m["raised_by"])
            if not m["severity"] and fnd.get("severity"):
                m["severity"] = fnd["severity"]
    findings = [merged[k] for k in order]
    findings.sort(key=lambda m: -m["consensus"])
    return {"findings": findings, "by_type": by_type, "reviews": review_ids}


def build_surface_index_reference(map_content, *, updated_at="", stale=False):
    if not (map_content or "").strip():
        return None
    return {
        "id": "application-map",
        "kind": "surface-index",
        "content": map_content,
        "updated_at": updated_at or "",
        "stale": bool(stale),
        "note": ("プロダクトの全 surface (機能の入口) 索引。judge が『この差分に近い"
                 "既存機能があるか』『surface が重複していないか』を repo を読まずに"
                 "判定するための、実装者非依存の参照。stale=true の時は地図が古い可能性。"),
    }


def build_review_skip_record(*, review_type, ref_kind, ref, reason, actor,
                             gate, at):
    return {
        "kind": "review-skip",
        "review_type": review_type,
        "ref_kind": ref_kind,
        "ref": ref,
        "reason": reason,
        "actor": actor,
        "gate": gate,
        "at": at,
    }


def review_bindings_for_transition(target_kind, old_state, new_state, *,
                                   has_spec=False, gated=False):
    if not _ta.is_attainment_transition(target_kind, old_state, new_state):
        return []
    return review_bindings_for_completion(has_spec=has_spec, gated=gated)


def review_bindings_for_completion(*, has_spec=False, gated=False):
    bindings = [{
        "review": REVIEW_ATTAINMENT,
        "blocking": False,
        "origin": "owner intent (target が目的を果たしたか)",
        "gated": gated,
    }]
    if has_spec:
        bindings.append({
            "review": REVIEW_PHILOSOPHY,
            "blocking": False,
            "origin": "SPEC / vision",
        })
    return bindings


def build_intra_range_move_reference(moves):
    items = [m for m in (moves or [])
             if (m or {}).get("path") and (m or {}).get("from")]
    if not items:
        return None
    lines = [
        "この差分の範囲内で **移動してきた** ファイル (差分では移動先への新規追加に"
        "見えるが、元は範囲内の別の場所に在った):",
    ]
    for m in items:
        commit = str(m.get("commit") or "").strip()
        suffix = f" (移動した commit: {commit})" if commit else ""
        lines.append(f"  - {m['path']} ← {m['from']}{suffix}")
        hops = [h for h in (m.get("hops") or [])
                if (h or {}).get("from") and (h or {}).get("to")]
        if len(hops) > 1:
            trail = " → ".join(
                [hops[0]["from"]]
                + [f"({h.get('commit') or '?'}) {h['to']}" for h in hops])
            lines.append(f"      道筋 (この範囲内で辿った通過点、現在の置き場所では"
                         f"ない): {trail}")
    lines.append(
        "判定の含意: 移動先が `.trash/` 等の退役置き場なら、これは **意図的な退役** "
        "であって『新しく書いたものを置き間違えた』ではない。元の場所へ戻す提案を"
        "する前に、移動が意図的かを差分の範囲の記録で確かめること。")
    return {
        "id": "intra-range-moves",
        "kind": "artifact-provenance",
        "content": "\n".join(lines),
        "moves": items,
    }
