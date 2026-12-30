from __future__ import annotations

import ast
import os
import re

import acceptance as _acceptance


ACKNOWLEDGED_REASON = "(acknowledged: no detailed reason given)"


def terminal_statuses() -> frozenset:
    import work_base
    import work_model
    return frozenset({work_model.DONE_STATUS, work_base.CANCELLED_STATUS})


class TerminalAuditRequired(ValueError):
    pass


EXEMPT_CALL_SITES: dict[str, str] = {}


def exemption_reason(exempt: str) -> str:
    try:
        return EXEMPT_CALL_SITES[exempt]
    except KeyError:
        known = ", ".join(sorted(EXEMPT_CALL_SITES)) or "(台帳は空)"
        raise ValueError(
            f"終端遷移の免除キー '{exempt}' は terminal_gate.EXEMPT_CALL_SITES に"
            f"登録されていません。免除するなら「なぜ監査エントリを持ちようがないか」を"
            f"1 行添えて台帳に足してください (黙って外さない)。登録済み: {known}"
        ) from None


def require_audit(verb: str, *, reason: str = "", acknowledge: bool = False,
                  exempt: str = "") -> str:
    reason = (reason or "").strip()
    if reason and acknowledge:
        raise ValueError(
            f"`{verb}` takes --reason OR --acknowledge, not both. Passing both "
            f"is ambiguous: the old implementation read --acknowledge first, so "
            f"your written reason was discarded unread and only the waiver "
            f"boilerplate was recorded — with exit code 0, so nothing said so "
            f"(ms-166 e-6895). Drop whichever one you did not mean."
        )
    if acknowledge and exempt:
        raise ValueError(
            f"`{verb}`: --acknowledge cannot be combined with the exemption key "
            f"'{exempt}'. An exempted call site already has its audit line from "
            f"the ledger and must not also waive."
        )
    if reason:
        return reason
    if acknowledge:
        return ACKNOWLEDGED_REASON
    if exempt:
        return exemption_reason(exempt)
    raise TerminalAuditRequired(
        f"`{verb}` requires an audit entry. Pass --reason \"...\" to "
        f"record why, or --acknowledge to deliberately proceed without a "
        f"written reason. An empty --reason \"\" is no longer accepted "
        f"(it was ambiguous — use --acknowledge to waive on purpose)."
    )


AC_EXEMPT_CALL_SITES: dict = {}


def ac_exemption_reason(exempt: str) -> str:
    try:
        return AC_EXEMPT_CALL_SITES[exempt]
    except KeyError:
        known = ", ".join(sorted(AC_EXEMPT_CALL_SITES)) or "(台帳は空)"
        raise ValueError(
            f"受入条件の免除キー '{exempt}' は terminal_gate.AC_EXEMPT_CALL_SITES に"
            f"登録されていません。免除するなら「なぜ節ごとの判定を持ちようがないか」を"
            f"1 行添えて台帳に足してください (理由の関門の台帳とは別です)。"
            f"登録済み: {known}"
        ) from None


AC_VERDICTS_ENV = "BEACON_AC_VERDICTS"
AC_WAIVE_ENV = "BEACON_AC_WAIVE"


class AcceptanceAdjudicationRequired(ValueError):
    pass


AC_VERDICT_FLAG_DEFAULT = "--ac-verdict"
AC_WAIVE_FLAG_DEFAULT = "--ac-waive"


def require_ac_adjudication(verb: str, criteria: str, *,
                            verdicts: "list" = None, waive: str = "",
                            exempt: str = "",
                            ac_exempt: str = "",
                            verdict_flag: str = AC_VERDICT_FLAG_DEFAULT,
                            waive_flag: str = AC_WAIVE_FLAG_DEFAULT) -> dict:
    verdicts = [v for v in (verdicts or []) if (v or "").strip()]
    waive = (waive or "").strip()
    clause_total = _acceptance.clause_count(criteria)

    if verdicts and waive:
        raise ValueError(
            f"`{verb}` takes {verdict_flag} OR {waive_flag}, not both. "
            f"節ごとの判定を出すなら {verdict_flag} を、出さずに通すなら理由を添えた "
            f"{waive_flag} を、どちらか一方に "
            f"してください (両方は、判定を出したのに債務として記録される等の"
            f"取り違えになります)。")

    if clause_total == 0:
        return {"state": _acceptance.NO_CRITERIA, "clause_count": 0,
                "clauses": []}

    if waive:
        return {"state": _acceptance.WAIVED, "clause_count": clause_total,
                "clauses": [], "waive_reason": waive}

    if ac_exempt:
        return {"state": _acceptance.WAIVED, "clause_count": clause_total,
                "clauses": [], "waive_reason": ac_exemption_reason(ac_exempt)}

    if not verdicts:
        clauses, confidence = _acceptance.split_clauses_with_confidence(criteria)
        listing = "\n".join(f"  {i}. {c}" for i, c in enumerate(clauses, 1))
        uncertain = ""
        if confidence == _acceptance.UNCERTAIN:
            uncertain = ("\n(節の切り出しに確信が持てません: 番号による列挙が規則的で"
                         "ないため、割らずに 1 節として扱いました。文面を読んで、"
                         "判定が全体を覆うか確かめてください)")
        raise AcceptanceAdjudicationRequired(
            f"`{verb}` requires a verdict for each acceptance-criteria clause "
            f"({clause_total} 節)。未達でも done は通ります — 隠さないことが目的です。\n"
            f"{listing}{uncertain}\n"
            f"各節に {verdict_flag} \"<節番号>:<met|partial|not-met>[:<根拠>]\" を渡すか、"
            f"判定を出さずに通すなら {waive_flag} \"<なぜ出せないか>\" を渡してください。"
        )

    return _acceptance.build_adjudication(criteria, verdicts)


def ac_verdicts_from_env() -> list:
    raw = os.environ.get(AC_VERDICTS_ENV, "")
    return [line.strip() for line in raw.splitlines() if line.strip()]


def ac_waive_from_env() -> str:
    return os.environ.get(AC_WAIVE_ENV, "").strip()


AUDIT_REASON_ENV = "BEACON_REASON"

LEGACY_AUDIT_REASON_ENVS = (
    "BEACON_CANCEL_REASON",
    "BEACON_COMM_REASON",
    "BEACON_MTG_CANCEL_REASON",
)


AUDIT_FLAG_GIVEN_ENV = "BEACON_AUDIT_FLAG_GIVEN"


def audit_flag_was_given() -> bool:
    return os.environ.get(AUDIT_FLAG_GIVEN_ENV) == "1"


def reason_from_env() -> str:
    v = os.environ.get(AUDIT_REASON_ENV, "")
    if v.strip():
        return v
    for legacy in LEGACY_AUDIT_REASON_ENVS:
        v = os.environ.get(legacy, "")
        if v.strip():
            return v
    return ""


def require_audit_from_env(verb: str, *, exempt: str = "") -> str:
    return require_audit(
        verb,
        reason=reason_from_env(),
        acknowledge=os.environ.get("BEACON_ACKNOWLEDGE") == "1",
        exempt=exempt,
    )


TERMINAL_STAMP_FUNCTIONS: frozenset = frozenset({"mark_done", "stamp_cancel"})

AUDIT_FORWARDING_KEYWORDS: frozenset = frozenset({"reason", "acknowledge", "exempt"})


def _enclosing_function(funcs: list, lineno: int) -> str:
    best, best_span = "", None
    for name, start, end in funcs:
        if start <= lineno <= end:
            span = end - start
            if best_span is None or span < best_span:
                best, best_span = name, span
    return best


def _function_index(tree: ast.AST) -> list:
    out = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append((node.name, node.lineno,
                        getattr(node, "end_lineno", node.lineno)))
    return out


def _called_name(node: ast.Call) -> str:
    fn = node.func
    if isinstance(fn, ast.Attribute):
        return fn.attr
    if isinstance(fn, ast.Name):
        return fn.id
    return ""


def census_terminal_stamp_calls(source: str, module: str) -> list:
    tree = ast.parse(source)
    funcs = _function_index(tree)
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _called_name(node)
        if name not in TERMINAL_STAMP_FUNCTIONS:
            continue
        kwargs = {kw.arg for kw in node.keywords if kw.arg}
        found.append({
            "module": module,
            "function": _enclosing_function(funcs, node.lineno),
            "stamp": name,
            "lineno": node.lineno,
            "forwards_audit": bool(kwargs & AUDIT_FORWARDING_KEYWORDS),
        })
    return found


def unguarded_terminal_calls(sources: dict) -> list:
    bad = []
    for module, source in sources.items():
        for hit in census_terminal_stamp_calls(source, module):
            if hit["forwards_audit"]:
                continue
            key = f"{hit['module']}.{hit['function']}"
            if key in EXEMPT_CALL_SITES:
                continue
            bad.append(hit)
    return bad


_STAMP_OWNERS: frozenset = frozenset({
    "work_model.mark_done", "work_base.stamp_cancel",
})

_TERMINAL_LITERALS: frozenset = frozenset({"done", "cancelled"})

LEDGER_TAG_DEBT = "[債務]"
LEDGER_TAG_SETTLED = "[成立済み]"

KNOWN_HANDWRITTEN_TERMINAL: dict = {
    "core.milestone_done": (
        "マイルストーンの完遂。CLI の `milestone done` が共有の関門を通しており、"
        "reason を受けて meta に残す。押印層への寄せ替えは target 側の完遂印"
        "(capture_target_completion) と重なるので別途。"),
    "core.milestone_delete": (
        "マイルストーンの取消。CLI の `milestone delete` が reason を要求する。"),
    "core.operation_task_done": (
        "Operation 配下のタスクの done。reason を受けて meta に残すが、work-item の"
        "押印層とは別の格納先 (operations[].entries) を歩いている。"),
    "core.pr_merge": (
        "PR の取り込みに伴う entry の done。" + LEDGER_TAG_DEBT + ": merge は理由を受け取らず、"
        "かつ approve を経たことを要求しない (core.pr_merge / cmd_pr_merge のどちらにも "
        "review_status の検査が無い) ので、approve を飛ばして merge すると理由はどこにも"
        "残らない。「判断点は approve 側」は運用上の順序であってコードの性質ではない。"),
    "core.pr_close": (
        "PR を取り込まずに閉じる。" + LEDGER_TAG_DEBT + ": 両フロントとも理由の旗を渡さず "
        "(cmd_pr_close が読むのは ENTRY_ID / JSON だけ)、approve も要求しないので、"
        "却下理由を書かずに閉じられる。3 行の中で最も素通りに近い。"),
    "core.pr_reject": (
        "PR の却下。" + LEDGER_TAG_SETTLED + ": cmd_pr_reject が rationale 無しを "
        "exit 1 で拒否し、両フロントが同じ handler に収束する (PR 系に server API 経路は"
        "無い) ので、却下理由は必ず review_status 側に在る。ここでの status 代入は"
        "その従属的な反映。"),
    "sales_entities.settle_gate": (
        "判断 (gate judgement) の漏斗を閉じる。advance / retry / terminal / jump の"
        "全部がここへ収束する **判断族** で、完遂族ではない (混ぜると前進が完遂扱いに"
        "なって壊れる — capability_ledger の警告と同じ線)。監査行は "
        "work_base.record_audit_event が誰・いつ・なぜで持つ。"),
    "sales_entities._migrate_opp_gates": (
        "過去データの遡行補完 (移行処理)。人の操作ではないので、人に書かせる理由が"
        "存在しない。"),
    "transition_approval.append_verdict": (
        "目的達成レビューの却下に伴う entry の取消。却下理由は approval_rationale と"
        "approval_history が持つので、ここでの status 代入は従属的な反映。"),
    "sales_entities.create_send_batch": (
        "再計画で古い送信バッチを差し替えるときの内部的な無効化。人の操作ではなく"
        "再計画の副作用なので、人に書かせる理由が存在しない。"),
}


PR_RATIONALE_CONTRACT: dict = {
    "pr_approve": "required",
    "pr_reject": "required",
    "pr_request_changes": "required",
    "pr_merge": "absent",
    "pr_close": "absent",
}

_RATIONALE_ENV = "BEACON_RATIONALE"


def _reads_rationale_env(fn: ast.AST) -> bool:
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        for arg in list(node.args) + [kw.value for kw in node.keywords]:
            if isinstance(arg, ast.Constant) and arg.value == _RATIONALE_ENV:
                return True
    return False


def _refuses_when_falsy(fn: ast.AST, name: str) -> bool:
    for node in ast.walk(fn):
        if not isinstance(node, ast.If):
            continue
        test = node.test
        if not (isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not)
                and isinstance(test.operand, ast.Name)
                and test.operand.id == name):
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.Call) and _called_name(inner) in ("sys.exit", "exit"):
                return True
    return False


def pr_rationale_contract_violations(handler_source: str,
                                     frontend_sources: dict) -> list:
    tree = ast.parse(handler_source)
    funcs = {n.name: n for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    out = []
    for verb, claim in sorted(PR_RATIONALE_CONTRACT.items()):
        fn = funcs.get("cmd_" + verb)
        if fn is None:
            out.append(f"{verb}: 宣言しているが handler cmd_{verb} が見つからない "
                       f"(rename したなら PR_RATIONALE_CONTRACT も直すこと)")
            continue
        reads = _reads_rationale_env(fn)
        if claim == "required":
            if not reads:
                out.append(f"{verb}: 'required' と宣言しているが "
                           f"{_RATIONALE_ENV} を読んでいない")
            elif not _refuses_when_falsy(fn, "rationale"):
                out.append(f"{verb}: 'required' と宣言しているが、理由が空のときに "
                           f"sys.exit で拒否する枝が無い (受理して進むなら 'absent')")
        elif claim == "absent":
            if reads:
                out.append(f"{verb}: 'absent' と宣言しているが handler が "
                           f"{_RATIONALE_ENV} を読んでいる (理由を受けるようになったなら "
                           f"宣言と台帳の散文を 'required' 側へ直すこと)")
            for label, src in sorted(frontend_sources.items()):
                if _frontend_passes_rationale(src, verb):
                    out.append(f"{verb}: 'absent' と宣言しているが {label} が "
                               f"{_RATIONALE_ENV} を渡している")
        else:
            out.append(f"{verb}: 未知の宣言 '{claim}' (required / absent のみ)")

    absent = {v for v, c in PR_RATIONALE_CONTRACT.items() if c == "absent"}
    for label, src in sorted(frontend_sources.items()):
        for lineno, reachable in unresolved_dynamic_rationale_dispatch(src):
            if reachable is not None and not (reachable & absent):
                continue
            scope = ("到達する verb が静的に絞れない"
                     if reachable is None
                     else f"到達する verb に 'absent' 宣言のもの "
                          f"({', '.join(sorted(reachable & absent))}) が含まれる")
            out.append(
                f"{label}:{lineno}: handler 名を動的に組みつつ {_RATIONALE_ENV} を"
                f"渡している。{scope}ので、PR_RATIONALE_CONTRACT の突き合わせが"
                f"この経路を見られない (= 宣言 'absent' の verb が実は理由を"
                f"受け取っていても緑のまま通る)。handler 名を literal に戻すか、"
                f"到達する verb を `if cmd in (...)` で絞ること")
    return out


def _frontend_passes_rationale(source: str, verb: str) -> bool:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return _frontend_passes_rationale_textual(source, verb)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if _called_name(node) != "_run_commands_py":
            continue
        name_arg = node.args[1] if len(node.args) > 1 else None
        if not (isinstance(name_arg, ast.Constant) and name_arg.value == verb):
            continue
        if _call_env_has_rationale(node):
            return True
    return False


def _call_env_has_rationale(node: ast.Call) -> bool:
    for arg in list(node.args[2:]) + [kw.value for kw in node.keywords]:
        if isinstance(arg, ast.Dict):
            for k in arg.keys:
                if isinstance(k, ast.Constant) and k.value == _RATIONALE_ENV:
                    return True
        elif isinstance(arg, ast.Name):
            return False
    return False


def unresolved_dynamic_rationale_dispatch(source: str) -> list:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []

    scopes = []
    for node in ast.walk(tree):
        if isinstance(node, ast.If):
            scopes.append((node, _verb_set_of_test(node.test)))

    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or _called_name(node) != "_run_commands_py":
            continue
        name_arg = node.args[1] if len(node.args) > 1 else None
        if isinstance(name_arg, ast.Constant):
            continue
        if not _call_env_has_rationale(node):
            continue
        reachable = None
        for if_node, verbs in scopes:
            if verbs is None:
                continue
            if any(n is node for n in ast.walk(if_node)):
                reachable = verbs if reachable is None else (reachable & verbs)
        if reachable is not None:
            prefix = _dynamic_handler_prefix(tree, name_arg)
            if prefix is None:
                reachable = None
            else:
                reachable = {(prefix + v.replace("-", "_")) for v in reachable}
        out.append((getattr(node, "lineno", 0), reachable))
    return sorted(out, key=lambda t: t[0])


def _verb_set_of_test(test: ast.AST):
    if not isinstance(test, ast.Compare) or not isinstance(test.left, ast.Name):
        return None
    if test.left.id not in ("cmd", "verb", "sub", "subcmd"):
        return None
    out = set()
    for comp in test.comparators:
        if isinstance(comp, ast.Constant) and isinstance(comp.value, str):
            out.add(comp.value)
        elif isinstance(comp, (ast.Tuple, ast.List, ast.Set)):
            for elt in comp.elts:
                if not (isinstance(elt, ast.Constant) and isinstance(elt.value, str)):
                    return None
                out.add(elt.value)
        else:
            return None
    return out or None


def _dynamic_handler_prefix(tree: ast.AST, name_arg: ast.AST):
    if not isinstance(name_arg, ast.Name):
        return None
    target = name_arg.id
    found = None
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(t, ast.Name) and t.id == target for t in node.targets):
            continue
        val = node.value
        if isinstance(val, ast.BinOp) and isinstance(val.op, ast.Add) \
                and isinstance(val.left, ast.Constant) \
                and isinstance(val.left.value, str):
            if found is not None and found != val.left.value:
                return None
            found = val.left.value
        else:
            return None
    return found


def _frontend_passes_rationale_textual(source: str, verb: str) -> bool:
    for m in re.finditer(re.escape(verb), source):
        window = source[max(0, m.start() - 400):m.start()]
        for other in PR_RATIONALE_CONTRACT:
            if other == verb:
                continue
            cut = window.rfind(other)
            if cut != -1:
                window = window[cut + len(other):]
        if _RATIONALE_ENV in window:
            return True
    return False


def _terminal_consts(tree: ast.AST) -> set:
    names = set()
    for node in getattr(tree, "body", []):
        if not isinstance(node, ast.Assign):
            continue
        if not (isinstance(node.value, ast.Constant)
                and node.value.value in _TERMINAL_LITERALS):
            continue
        for t in node.targets:
            if isinstance(t, ast.Name):
                names.add(t.id)
    return names


def _assigns_terminal(value: ast.AST, const_names: set) -> bool:
    for node in ast.walk(value):
        if isinstance(node, ast.Constant) and node.value in _TERMINAL_LITERALS:
            return True
        if isinstance(node, ast.Name) and node.id in const_names:
            return True
        if isinstance(node, ast.Attribute) and node.attr in (
                "DONE_STATUS", "CANCELLED_STATUS"):
            return True
    return False


def _targets_status_field(targets: list) -> bool:
    for t in targets:
        if isinstance(t, ast.Subscript):
            sl = t.slice
            if isinstance(sl, ast.Constant) and sl.value == "status":
                return True
        elif isinstance(t, ast.Attribute) and t.attr == "status":
            return True
    return False


def census_handwritten_terminal_writes(source: str, module: str) -> list:
    tree = ast.parse(source)
    funcs = _function_index(tree)
    consts = _terminal_consts(tree)
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        if not _targets_status_field(node.targets):
            continue
        if not _assigns_terminal(node.value, consts):
            continue
        fn = _enclosing_function(funcs, node.lineno)
        key = f"{module}.{fn}"
        if key in _STAMP_OWNERS:
            continue
        out.append({"module": module, "function": fn,
                    "lineno": node.lineno, "key": key})
    return out


def unregistered_handwritten_terminal_writes(sources: dict) -> list:
    bad = []
    for module, source in sources.items():
        for hit in census_handwritten_terminal_writes(source, module):
            if hit["key"] in KNOWN_HANDWRITTEN_TERMINAL:
                continue
            bad.append(hit)
    return bad


KNOWN_NO_OUTCOME: dict = {
    "core.task_delete": (
        "開発タスクの取消。『何も生まなかった』が既定で、途中まで成果が出た取消を"
        "書きたい場合の先例は activity_cancel が作ってある (outcome を受ける)。"),
    "sales_entities.cancel_gate": (
        "判断の漏斗を取り消す内部操作。判断そのものが成立しなかったので結果が無い。"),
    "sales_entities.contract_cancel": (
        "誤起票した契約の取消。契約は締結されなかったので結果が無い。"),
    "sales_entities.opportunity_cancel": (
        "商談の取消。決着したときの結果は フェーズと判断の漏斗が持つので、取消側で"
        "1 行の結果に潰さない。"),
    "sales_entities.account_cancel": (
        "顧客の取消。顧客は『成果を生む単位』ではなく相手の identity なので結果の"
        "次元を持たない。"),
    "sales_entities.communication_cancel": (
        "誤って記録した証跡の取消。証跡の中身がそのまま結果に当たるため、別立ての"
        "1 行を足すと二重になる。"),
    "sales_entities.meeting_cancel": (
        "予定の取消。開催されなかったので結果が無い (開催された面談の結果は議事録を"
        "取り込んだ証跡が持つ)。"),
    "sales_entities.acquisition_cancel": (
        "獲得施策の打ち切り。打ち切り時点までの実績はアタックリストの行が持つ。"),
    "sales_entities.acquisition_set_status": (
        "獲得施策の完了。成果はアタックリストの実績 (接触数 / 転換数) が持つので、"
        "1 行の結果に潰すと粒度が落ちる。"),
    "sales_entities.fold_phase_activities": (
        "フェーズ折り畳み時の自動 close。結果は close の根拠にした証跡"
        "(communication) が持つ。"),
    "target_engine.close_target": (
        "記述子 target の完遂。target の『生み出した価値』は deliverable arm が別次元"
        "として持つので、work-item 用の 1 行 outcome とは別。照合結果は "
        "completion_check の verdict field に入る。"),
    "target_engine.complete_work_item": (
        "記述子 target の work-item の完了。結果は記述子が宣言した field に書く形"
        "(--field) なので、汎用の 1 行 outcome は使わない。"),
    "target_engine.cancel_work_item": (
        "記述子 target の work-item の取消。同上 — やらないと決めた理由は reason が"
        "持ち、結果は存在しない。"),
}


def census_outcome_on_terminal_calls(sources: dict) -> dict:
    carries, omits = set(), set()
    for module, source in sources.items():
        tree = ast.parse(source)
        funcs = _function_index(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if _called_name(node) not in TERMINAL_STAMP_FUNCTIONS:
                continue
            fn = _enclosing_function(funcs, node.lineno)
            key = f"{module}.{fn}"
            if key in _STAMP_OWNERS:
                continue
            if any(k.arg == "outcome" for k in node.keywords):
                carries.add(key)
            else:
                omits.add(key)
    omits -= carries
    return {"carries": sorted(carries), "omits": sorted(omits)}


def undeclared_outcome_omissions(sources: dict) -> list:
    omits = census_outcome_on_terminal_calls(sources)["omits"]
    return [k for k in omits if k not in KNOWN_NO_OUTCOME]
