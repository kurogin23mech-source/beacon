#!/usr/bin/env python3
"""cmd_pr.py — the `beacon pr *` command family (ms-127 e-4856).

Extracted verbatim from commands.py (god-module split). The pr family drives the
GitHub-PR-driven review workflow: add / show / sync (record + reconcile PRs),
create (gh pr create + record), request-review / request-changes (reviewer
routing), approve / reject (verdict + auto-done judging), merge (merge-ban gate +
review-gate), close (trigger cleanup). Several handlers shell out to `gh`.

Depends only on commands_shared (upward) + leaf domain modules (core), never on
commands.py — acyclic (SPEC 方針4). This split promoted the review-due trigger
helpers that the pr handlers share with the `beacon review` family (which stays
in commands.py) into commands_shared: _fire_review_due_for_pr /
_fire_pr_open_review_triggers / _clear_review_due_for_pr /
_pr_open_reviewed_marker_path + the _REVIEW_DUE_SUFFIX constant. Both sides
import them from there (no cmd_pr <-> commands cycle).

ms-119 e-6859: the review GATE this family runs (`_review_gate_check`) now reads
the derivation `pr_review_obligations` — specifically its single `passed` field,
never recomputing the verdict from owed/resolved/pr_state. The nudge face
(`_pr_open_review_nudge_pending_types`) is deliberately NOT imported here: the
gate must not read it, and leaving the name in this module would send a reader
looking for nudge logic that does not exist.

commands.py re-imports the PUBLIC handlers for dispatch + `commands.cmd_pr_*`;
the family-private helpers (_pr_number_from_url / _review_gate_check /
_fetch_gh_pr_info / ...) are NOT re-exported (patch them at cmd_pr.<name>).

Test patch target (the e-4320 rule) — TWO cases, because this family straddles
two modules:
  (a) HANDLER-ENTRY stubs (load_project / save_project / core): cmd_pr_*
      handlers resolve these in cmd_pr's OWN namespace (each
      `from commands_shared import name` binds an independent copy), so
      `monkeypatch.setattr(commands, "load_project", ...)` is a silent no-op on
      this call path. Patch `cmd_pr.load_project` instead. The outward gh/git
      calls now live behind the ports (ms-142 e-5527): the CANONICAL stub is at
      the port surface — `monkeypatch.setattr(gh_port, "pr_view", ...)` /
      `git_read_port.branch_show_current` etc (stubs the declared contract, stays
      stable across adapter changes). Patching `commands.subprocess.run` and
      dispatching by argv also works (the ports call the shared subprocess
      module) and is what older tests do, but prefer the port surface for new
      tests. (PR #690 review: one path declared canonical.)
  (b) TRIGGER-DIR stubs (_get_triggers_dir): the review-due trigger helpers
      (_fire_review_due_for_pr / _fire_pr_open_review_triggers /
      _clear_pr_open_review_triggers / ...) are DEFINED in commands_shared and
      resolve _get_triggers_dir in commands_shared's namespace. To redirect
      trigger-file I/O for a cmd_pr handler test, patch
      `commands_shared._get_triggers_dir` (patching cmd_pr._get_triggers_dir
      would be a silent no-op — cmd_pr does not even import that name).
"""

import os
import sys
import json
import re
import subprocess

import core  # noqa: F401
import gh_port
import git_read_port
# ms-166 e-6941 / e-6903: 「何が終端か (= 人が判断済みか)」の正典。この問いに
# 答えるリテラルをここで書き直さない (独立レビュー PR #793、medium)。
import work_model

# ms-142 e-5527 (spine §5): outward forge/vcs calls live behind the ports —
# gh (pr view/list/create) → gh_port, read-only git (branch/log for MS
# inference) → git_read_port. The soft-fail wrappers (_fetch_gh_pr_info /
# _fetch_gh_pr_list_all) keep their best-effort {}/[] policy (business); the
# raw `gh` call is the adapter behind the port. record(L2) stays in core /
# save_project / _record_review_decision.

from commands_shared import (  # noqa: F401
    _session_kind_is_human,
    HUMAN_WAIVER_SIGNALS,
    _review_skip_gate_record,
    review_gate_mark_refusal,
    read_pr_review_skips,
    _fire_review_due_for_pr,
    REVIEW_GATE_CONTEXT,
    REVIEW_SKIP_AND_MERGE,
    post_review_gate_mark,
    review_gate_ci_description,
    resolve_pr_head,
    _check_ms_status_for_write,
    _clear_pr_open_review_triggers,
    _fire_pr_open_review_triggers,
    # ms-119 e-6859: 関門は `pr_review_obligations` (導出) を読む。ナッジの面
    # (`_pr_open_review_nudge_pending_types`) は **この family では使わない** ので
    # import しない —— 置いておくと「nudge の処理がこの file に在るはず」と
    # 探しに来た読み手の時間を奪う (独立保守性レビュー 2 周目)。
    pr_review_obligations,
    # ms-119 e-6859 (独立保守性レビュー): 文面の組み立ては純粋な builder に切り出し、
    # ここは「状態を判定 → builder を呼ぶ → print / exit」だけに保つ。
    format_pr_review_obligation_disclosure,
    format_review_head_unresolved_error,
    format_review_gate_block_error,
    review_blocking_types,
    _resolve_session_id,
    load_project,
    save_project,
)


def _pr_number_from_url(url: str) -> str:
    """PR number as a string from a GitHub PR URL, or "" if none.

    Delegates to the canonical parser (``core._extract_pr_number_from_url``) so
    the two never drift; returns a string for use in the trigger filename."""
    n = core._extract_pr_number_from_url(url)
    return str(n) if n is not None else ""

def _review_gate_check(pr_number: str, *, action: str, pr_repo: str = "") -> str:
    """Refuse ``action`` (approve / merge) while independent reviews are still
    owed for **the current diff** of this PR, unless BEACON_PR_REVIEW_OVERRIDE=1
    (which proceeds but prints an audit line). Exits 2 on block. ms-119 e-4060.

    ms-119 e-6859 — 判定を **導出** に替えた。以前はレビュー未実施トリガーの
    ファイルが在るかで判定していたので、``beacon review done`` が消した後は
    どれだけコミットを積んでも「実施済み」のままだった (= 削除と復活の状態遷移で
    義務を表していた。復活させる経路が無かった)。実測 PR #785 / #834 / #835 /
    #836 で、judge が一度も見ていない差分に対して関門が緑になり、#835 では
    **AX の findings を直したコミット自身が未レビュー** のまま帳簿上レビュー済み
    だった。いまは:

        owed = registry の pr-open 必須種別
             − 「いまの head sha に対する実施記録」
             − 「理由付きの免除 (review-skips.jsonl)」

    なので head が動いた瞬間に全種別が owed に戻る (忘れる経路が構造的に無い)。

    **head を確かめられなければ関門は閉じたまま** (2026-11-05 user 決定)。
    「現在の差分に対して実施済み」と言えない状態で通すと偽の緑になり、緑の
    ガードは信頼されるので無ガードより悪い。offline / gh 不在のときは merge に
    一手 (override か skip) 増えるが、それは意図した代償。

    ``pr_repo`` (ms-166 e-6971): which repository this number belongs to, so a
    review recorded for a DIFFERENT repository's PR#N does not lift this PR's
    gate. Pass it from the entry being gated (``_recorded_pr_repo(entry)``) —
    the gate reads the same identity the record carries.

    Returns the head sha the gate judged (``""`` if it could not resolve one and
    an override let it through). ``pr merge`` pins the GitHub merge to this sha
    (``--match-head-commit``) so a push between the gate and the merge cannot
    land an unreviewed head (ms-119 e-7463, PR #855 独立 AX).
    """
    ob = pr_review_obligations(pr_number, pr_repo)

    # **通す / 止めるの判定は `passed` だけを読む** (ms-119 e-6859、独立 AX レビュー
    # 2 周目 high)。以前はここで `pr_state` / `resolved` / `owed` を見て自分で
    # 再計算しており、同じ判定を別に書いた `beacon review status` が 2 点で
    # 食い違った。判定の所有は `pr_review_obligations`、ここは文面を選ぶだけ。
    if ob.get("passed"):
        disclosure = format_pr_review_obligation_disclosure(ob)
        if disclosure and ob.get("resolved"):
            # 通すが、**何を根拠に差し引いたか** は必ず言う。台帳はローカルの
            # ファイルで手で書けるので、防げるのは「黙って外れること」だけ
            # (ms-166 e-6899)。
            print(f"ℹ PR #{pr_number} の独立レビューは現在の head "
                  f"({(ob.get('head_sha') or '')[:12]}) に対して充足しています:",
                  file=sys.stderr)
            for line in disclosure:
                print(line, file=sys.stderr)
        return str(ob.get("head_sha") or "")

    disclosure = format_pr_review_obligation_disclosure(ob)
    override = os.environ.get("BEACON_PR_REVIEW_OVERRIDE") == "1"

    if not ob.get("resolved"):
        # head が不明 = 「現在の差分に対して実施済み」と言えない。止める側に倒す。
        if override:
            print(f"⚠ PR #{pr_number} の head を確かめられないまま {action} します "
                  f"({ob.get('head_error') or '理由不明'}) — この {action} は "
                  f"override であり監査対象です。現在の差分がレビュー済みである"
                  f"保証はありません。", file=sys.stderr)
            return ""
        print(format_review_head_unresolved_error(
            ob, action=action, pr_number=pr_number, pr_repo=pr_repo),
            file=sys.stderr)
        sys.exit(2)

    # ms-119 e-6859 (独立保守性レビュー 4 周目): **override 分岐も blocking を読む。**
    # 3 周目で判定を `passed` / `blocking` に畳んだとき、読み手を *関数単位* で
    # 列挙したため、**同じ関数の中の override 分岐** を見落としていた (本番コードに
    # 残る owed の直読みはここ 1 箇所だけ、という状態だった)。いまの規則では
    # owed == blocking が成り立つので実害は無かったが、`_review_gate_passed` に
    # 新しい分岐が足されるとここだけ古い答えを返す。しかも既存の override 試験は
    # 出力に "override" が含まれるかしか見ておらず、ズレても赤くならなかった。
    # 読み手の列挙は **分岐単位** でやる (4 周連続で同じ家族を踏んだ教訓)。
    pending = review_blocking_types(ob)
    if override:
        print(f"⚠ 独立レビュー未実施のまま PR #{pr_number} を {action} します "
              f"(未実施: {', '.join(pending)}) — この {action} は override であり "
              f"監査対象です。", file=sys.stderr)
        for line in disclosure:
            print(line, file=sys.stderr)
        return str(ob.get("head_sha") or "")

    print(format_review_gate_block_error(ob, action=action, pr_number=pr_number),
          file=sys.stderr)
    for line in disclosure:
        print(line, file=sys.stderr)
    sys.exit(2)

def _fetch_gh_pr_info(url: str) -> dict:
    """Fetch PR title, body, and commits from GitHub. Returns {} on failure.

    Best-effort wrapper (business): the raw `gh pr view` is gh_port.pr_view;
    this keeps the soft-fail-to-{} policy the callers rely on."""
    try:
        return gh_port.pr_view(url)
    except Exception as exc:
        # 黙ると、題名が「PR#番号」だけの記録が残ったことに誰も気づかない (e-7606)
        print(f"Warning: PR の題名とコミットを GitHub から取れませんでした "
              f"({' '.join(str(exc).split())[:200]})", file=sys.stderr)
        return {}

def cmd_pr_add():
    import datetime
    url = os.environ.get("BEACON_URL", "")
    ms_id = os.environ.get("BEACON_MS_ID", "")
    intent = os.environ.get("BEACON_INTENT", "")
    author = os.environ.get("BEACON_AUTHOR", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    date = os.environ.get("BEACON_DATE", "") or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if not url:
        print("Error: GitHub URL required", file=sys.stderr)
        sys.exit(1)

    # Fetch PR title, body, and commits from GitHub (before intent prompt so body can prefill)
    gh_info = _fetch_gh_pr_info(url)

    # **保存する前に識別の形を揃える。** gh は URL でも裸の番号でも受けるので、人も AI も
    # `beacon pr add 772` と打つ。旧実装はそれをそのまま meta.url に入れ、PR 番号の抽出は
    # URL の形を要求していたため pr_number も None になった。結果、後段の突合がその記録を
    # 識別できず無言で飛ばし、`beacon pr sync` が「すべて整合」と嘘の異常なしを返した
    # (実測 2026-10-06: e-6725 / e-6751。ms-166 e-6871)。
    #
    # 識別できる値 (= gh が返した canonical な URL) に置き換えてから進む。gh が答えて
    # くれなかった場合は **保存しない** — 読めない値を黙って保存する経路を残さない。
    _num, _canonical = core.identify_pr(url)
    if _canonical is None:
        gh_url = (gh_info or {}).get("url", "")
        if gh_url and core.identify_pr(gh_url)[0] is not None:
            print(f"Note: PR の指定 {url!r} を GitHub が言う URL に揃えました: {gh_url}",
                  file=sys.stderr)
            url = gh_url
        else:
            print(
                f"Error: {url!r} がどの PR を指すか決められません。\n"
                "  PR の URL を渡してください (例: "
                "https://github.com/<owner>/<repo>/pull/123)。\n"
                "  裸の番号でも、その番号が GitHub 上で引ける場所 (対象リポジトリの中) で\n"
                "  実行すれば URL に揃えます。いまは gh から URL を取得できませんでした\n"
                "  (gh 未設定 / リポジトリ外 / その番号の PR が無い)。\n"
                "  読めない値をそのまま記録すると、後の突合がこの記録を識別できず\n"
                "  『すべて整合』と誤って報告します (ms-166 e-6871)。",
                file=sys.stderr)
            sys.exit(1)

    title = gh_info.get("title", "")
    pr_body = gh_info.get("body", "") or ""
    commits = gh_info.get("commits", [])
    if gh_info and not title:
        print("Warning: could not fetch PR title from GitHub", file=sys.stderr)

    if not intent:
        try:
            if pr_body.strip():
                # Show PR body as prefill hint so user can accept or edit
                print(f"PR body (prefill):\n  {pr_body.strip()[:300]}")
                prefill_hint = f" [{pr_body.strip()[:120]}]" if len(pr_body.strip()) <= 120 else ""
                raw = input(f"Intent (why was this PR created?){prefill_hint}: ").strip()
                intent = raw if raw else pr_body.strip()
            else:
                intent = input("Intent (why was this PR created?): ").strip()
        except (EOFError, KeyboardInterrupt):
            intent = pr_body.strip() if pr_body.strip() else ""

    data = load_project()
    # ms-81 e-1916: status gate. Surface the warning before adding a PR
    # entry to a non-write-authorised MS so the operator can re-target
    # rather than discover the issue later in retro.
    try:
        target_ms = core.find_target_milestone(data, ms_id)
    except ValueError:
        target_ms = None
    if target_ms is not None:
        if not _check_ms_status_for_write(
            target_ms, f"pr add {url}"
        ):
            sys.exit(1)
    # ms-166 e-6903: 同じ PR 番号の記録が既に在るなら **保存前に** 止める。
    #
    # 実測 (2026-10-08〜10): 同じ PR を指す記録が 50 組あり、うち 18 件は状態が
    # 揃えられず残っていた (PR#60 には 4 件ぶら下がっていた)。突合はどちらを残すかを
    # 機械で決められないので、人が判断するまで恒久的に残る。**作られてから気づく形**
    # では、気づいた時点で既に人の判断が必要な負債になっている。
    #
    # 既存の claim 競合警告 (ms-80 e-1821) は「同じ MS に並列 open PR がある」を
    # 見るだけで、**同じ PR 番号かは見ていない**。これが 50 組が作られた経路。
    #
    # 止める (= exit 2) 側に倒した理由: 警告だけでは同じことが起きる (claim 競合警告は
    # 警告のみで、現に 50 組が作られた)。意図的に 2 件目を足したい場面は想像できるが
    # 実例が無いので、必要になったら旗で開ける。
    #
    # ms-166 e-6972: 鍵は **リポジトリ + 番号**。番号だけで止めると、1 プロジェクト
    # で複数リポジトリを扱ったときに別リポジトリの同番号を「既に在る」と誤判定して
    # 登録そのものを拒む (実測: その MS の PR が一切記録できなくなった)。
    #
    # 止める対象は 2 つで、理由が違うので文面も分ける:
    #   * 同じリポジトリの同じ番号 → 従来どおり **確実な二重登録** なので止める。
    #   * リポジトリが判定できない → 同じ PR かどうかを機械で決められない。
    #     推測で通すと二重登録ガードが黙って効かなくなるので止めるが、「二重登録
    #     です」とは言わない (それは確定していない)。何が分からないかを言う。
    # 別リポジトリだと **分かった** 組だけが通る。
    # ms-166 e-6971 (独立 AX レビュー high): **完全な URL なのにリポジトリが取れない**
    # 入力を受け付けない。番号だけ取れてリポジトリが取れない記録は「リポジトリ不明」の
    # トリガーを発火させ、そのトリガーは移行互換のためどのリポジトリからでも消せるので、
    # 別リポジトリの同番号の PR の関門が一度もレビューせずに開く経路になる。
    # 不明の記録を **移行の名残に限定する** ために、作り続ける口をここで閉じる。
    if core.url_has_unparseable_repo(url):
        print(
            f"Error: {url!r} は PR の URL の形 "
            f"(https://<host>/<owner>/<repo>/pull/<番号>) ではありません。\n"
            f"  番号は読めますが、どのリポジトリの PR かが読めません。\n"
            f"  リポジトリが分からない記録は、レビュー未実施の印をリポジトリ無しで\n"
            f"  発火させ、その印は別リポジトリの同じ番号からも消せてしまうため、\n"
            f"  一度もレビューしていない PR の取り込み関門が開く経路になります\n"
            f"  (ms-166 e-6971)。正しい形の URL を渡してください。",
            file=sys.stderr)
        sys.exit(1)
    _new_repo = core.extract_pr_repo_from_url(url)
    existing = _entries_for_pr_identity(data, _pr_number_from_url(url), _new_repo)
    _same = [e for e in existing if e["repo_match"] == REPO_SAME]
    _unknown = [e for e in existing if e["repo_match"] == REPO_UNKNOWN]
    if _same or _unknown:
        blocking = _same + _unknown
        rows = _capped_rows(
            blocking,
            lambda e: (f"    [{e['eid']}] {e.get('status') or '?'}"
                       + f" / {e.get('repo') or 'リポジトリ不明'}"
                       + (f" — {e['title'][:60]}" if e.get("title") else "")),
            cap=5)
        if _same:
            headline = (f"Error: {_new_repo or 'このリポジトリ'} の PR "
                        f"#{_pr_number_from_url(url)} の記録は既に "
                        f"{len(_same)} 件あります")
        else:
            headline = (f"Error: PR #{_pr_number_from_url(url)} の記録が "
                        f"{len(_unknown)} 件ありますが、同じリポジトリの PR かを"
                        f"判定できません")
        detail = (
            "  同じ PR を指す記録が複数あると、突合はどちらを残すかを機械で決め\n"
            "  られず、人が判断するまで状態が揃いません (ms-166 e-6903: 実測で\n"
            "  50 組 / 状態不一致 18 件がこの経路で作られていました)。\n"
            if _same else
            "  どちらかの記録でリポジトリが分からない (url 欄が壊れている / 構造化\n"
            "  フィールドが無い) ため、同じ PR なのか別リポジトリの同番号なのかを\n"
            "  機械で決められません。推測で通すと二重登録ガードが黙って効かなく\n"
            "  なるので止めます (ms-166 e-6972: 判定できないものは判定できないと\n"
            "  分かる形にする)。既存記録の url を直せば判定できるようになります。\n")
        print(
            f"{headline}:\n{rows}\n{detail}"
            f"  既存の記録を使ってください。捨てるなら "
            f"`beacon task cancel <entry-id> --reason ...` で理由を残します。",
            file=sys.stderr)
        sys.exit(2)
    try:
        eid = core.pr_add(data, ms_id=ms_id, url=url, author=author,
                          intent=intent, date=date, title=title, commits=commits,
                          session_id=_resolve_session_id())  # ms-57 / e-1062
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
    save_project(data)

    # ms-166 e-5972: write-through — derive a pr-intent decision from the PR's
    # declared intent at record time, so the "why" of this change lands on the
    # decision arm without a separate `beacon decision record` (成果物からの導出).
    _derive_pr_intent_decision(_pr_number_from_url(url), title, intent)

    # ms-119 e-4003: a recorded PR is the beacon-owned PR-open 契機 — auto-bind
    # every PR-bound review (AX + maintainability, data-driven from the registry)
    # so they fire structurally at the 節目 (not only when a human remembers
    # /beacon-review-run). Advisory, non-blocking.
    _fire_pr_open_review_triggers(_pr_number_from_url(url), title, url,
                                  pr_repo=_new_repo)

    # ms-80 e-1821: 同一 MS に並列で open PR が他にもあれば claim 競合の可能性
    # を author に知らせる (= 警告のみ、block しない)。
    conflicts = _detect_pr_claim_conflict(data, ms_id, eid)

    if json_mode:
        out = {"entry_id": eid, "url": url, "title": title, "intent": intent,
               "commits": len(commits)}
        if conflicts:
            out["claim_conflicts"] = conflicts
        print(json.dumps(out, ensure_ascii=False))
    else:
        print(f"Added PR [{eid}]: {title or url}")
        if commits:
            print(f"  Commits: {len(commits)} linked")
        if intent:
            print(f"  Intent: {intent}")
        if conflicts:
            print(f"")
            print(f"⚠ 同じ {ms_id} に並列で open な PR が {len(conflicts)} 件あります (= claim 競合の可能性):")
            for c in conflicts[:5]:
                author_str = f" by {c['author']}" if c.get("author") else ""
                intent_str = f" — {c['intent'][:60]}" if c.get("intent") else ""
                print(f"  [{c['eid']}] {c['title'] or c['url']}{author_str}{intent_str}")
            if len(conflicts) > 5:
                print(f"  (... and {len(conflicts) - 5} more)")
            print(f"  推奨: `beacon claim` で作業範囲を調整、または各 PR の intent を見直して重複を解消してください。")

def _recorded_pr_number(entry: dict) -> str:
    """Return the PR number this record claims, structured field FIRST.

    ``core.pr_add`` writes ``meta.pr_number`` as the authoritative identity;
    the url is a display string that has drifted in practice (``.diff`` /
    ``.patch`` / REST ``pulls/N`` shapes GitHub itself emits, plus 17 records
    in this repository whose url field holds flag text or prose — ms-166
    e-6902). Re-deriving the number from the url therefore MISSES real records
    that are perfectly well identified. Measured by the independent review of
    PR #793.

    The url parse stays as a fallback for records written before the structured
    field existed.
    """
    meta = entry.get("meta") or {}
    num = meta.get("pr_number")
    if isinstance(num, int) or (isinstance(num, str) and num.strip()):
        return str(num).strip()
    return _pr_number_from_url(str(entry.get("url") or meta.get("url") or ""))


def _capped_rows(items: list, render, cap: int = 10) -> str:
    """件数は正確に、列挙は読める量で打ち切った複数行文字列を返す。

    歴史的な負債は 50 組・69 件という規模で出る。毎回全部並べると読み手は報告自体を
    読まなくなり、「緑を信じる」のと同じ害に戻る。**件数は呼び出し側が必ず正確に出し**、
    列挙だけを打ち切って残りの件数を言う。

    module レベルに在るのは、同じ形が 2 つに割れないため (独立レビュー PR #793、low)。
    以前は `_print_pr_sync_plan` の中の closure だけに在り、`cmd_pr_add` の拒否文は
    同じ「打ち切り + 残り件数」を独自に書いていた。文言や打ち切り数を一方で変えても
    他方は変わらない形で、3 つ目の報告を書く人がどちらを写すか選ぶことになる。
    """
    lines = [render(a) for a in items[:cap]]
    if len(items) > cap:
        lines.append(f"  … 他 {len(items) - cap} 件")
    return "\n".join(lines)


def _recorded_pr_repo(entry: dict) -> str:
    """Return the repository (``owner/repo``) this record points at, or "".

    Thin delegation to ``core.recorded_pr_repo`` so the "structured field first,
    url parse as fallback" rule lives in ONE place. A second copy here would be a
    rule maintained by hand in two files — the exact shape the independent review
    of PR #793 called out for the PR *number* (the canonical predicate plus two
    literals, each to be found and updated by the next person).
    """
    return core.recorded_pr_repo(entry)


#: ``_entries_for_pr_identity`` が返す「リポジトリの一致具合」。
#:
#: 3 値なのは、**「違うリポジトリだと分かった」と「どのリポジトリか分からない」を
#: 混ぜてはいけない** から (ms-166 e-6972 AC3)。前者は登録を通してよいが、後者は
#: 同じ PR かどうかを機械で決められないので通してはいけない。2 値 (同じ / 違う) に
#: 畳むと、url 欄が壊れた記録 17 件 (e-6902) が「違うリポジトリ」側に落ちて、
#: 二重登録ガードが黙って効かなくなる。
REPO_SAME = "same"
REPO_DIFFERENT = "different"
REPO_UNKNOWN = "unknown"


def _classify_repo_match(recorded_repo: str, new_repo: str) -> str:
    """既存記録のリポジトリと、これから足す PR のリポジトリを突き合わせる。

    どちらかが空 (= 不明) なら ``REPO_UNKNOWN``。推測で埋めない。
    """
    if not recorded_repo or not new_repo:
        return REPO_UNKNOWN
    return REPO_SAME if core.same_repo(recorded_repo, new_repo) else REPO_DIFFERENT


def _entries_for_pr_identity(data: dict, pr_number: str, pr_repo: str) -> list:
    """Return existing PR entries that point at ``pr_number`` (ms-166 e-6903).

    Terminal records are **excluded**: a record the human cancelled with a
    reason is a decision already taken, so it must not block recording the
    survivor. If this disagreed with the reconciliation side, cancelling a
    duplicate would make `pr add` refuse forever while sync called the group
    resolved.

    **They cannot disagree, because neither side owns the rule**: both ask
    ``work_model.is_cancelled``. The first version of this function wrote
    ``!= "cancelled"`` here and ``HUMAN_DECIDED = ("cancelled",)`` in
    ``plan_pr_sync``, keeping them in step by a docstring that said each
    "mirrors" the other — a hand-maintained cross-reference, which the
    independent review of PR #793 called out: the rule then lived in three
    places (the canonical predicate plus two literals) and the next terminal
    status this project adds would have to be found in all of them.

    Matching goes through ``_recorded_pr_number``, which reads the structured
    field FIRST. The first version re-parsed the url instead, and the
    independent review of PR #793 measured it letting duplicates through: a
    record whose url is ``.../pull/60.diff`` (a shape GitHub itself hands out,
    as are ``.patch`` and the REST ``pulls/60``) with ``meta.pr_number == 60``
    was not found, and so were the 17 records whose url field holds flag text
    or prose (ms-166 e-6902). A refusal that silently does not fire is worse
    than no refusal — the caller believes the number is protected.

    **The identity is (repository, number), not the number alone** (ms-166
    e-6972). Keying on the number alone was measured refusing a legitimate
    record: a project that keeps one milestone's code in a second repository
    could not register that repo's PR#3 because *this* repo's PR#3 was already
    recorded, and since the other repo is numbered #1..#129 as well, the whole
    milestone's PRs became unrecordable with no flag to get past it. The
    information needed to tell them apart was in the url all along.

    Each returned row therefore carries ``repo`` and ``repo_match`` (one of
    ``REPO_SAME`` / ``REPO_DIFFERENT`` / ``REPO_UNKNOWN``). This function stays
    a **reporter**: it does not decide what blocks. The caller does, because
    "different repository" and "repository undeterminable" need different
    answers, and folding that choice in here would hide it from the one place
    the user sees a refusal.
    """
    if not pr_number:
        return []
    out: list = []

    def _walk(entries):
        for e in entries or []:
            if not isinstance(e, dict):
                continue
            if e.get("type") == "pr" and not work_model.is_cancelled(e):
                num = _recorded_pr_number(e)
                if num and num == pr_number:
                    repo = _recorded_pr_repo(e)
                    out.append({"eid": e.get("id", ""),
                                "status": e.get("status", ""),
                                "title": e.get("description", ""),
                                "repo": repo,
                                "repo_match": _classify_repo_match(repo, pr_repo)})
            _walk(e.get("entries"))

    for ms in data.get("milestones", []) or []:
        if isinstance(ms, dict):
            _walk(ms.get("entries"))
    return out


def _detect_pr_claim_conflict(data: dict, ms_id: str, new_eid: str) -> list:
    """Return open PR entries under ms_id that may conflict with the newly
    added PR (= new_eid). Excludes the new entry itself.

    A "conflict" here means another PR is also in_review against the same MS.
    Author and reviewer should be aware to either coordinate via beacon claim
    (= ms-55 claim primitives) or split the MS into smaller pieces. The detection
    is structural (= same ms_id + status=in_review), not semantic — actual
    overlap is judged by the humans.
    """
    if not ms_id:
        return []
    conflicts = []
    for ms in data.get("milestones", []):
        if ms.get("id") != ms_id:
            continue
        for e in ms.get("entries", []):
            if e.get("type") != "pr":
                continue
            if e.get("id") == new_eid:
                continue
            if e.get("status") not in ("in_review", "open"):
                continue
            meta = e.get("meta") or {}
            if meta.get("pr_status") not in ("in_review", "open", None):
                continue
            conflicts.append({
                "eid": e.get("id"),
                "title": e.get("description", ""),
                "url": meta.get("url", ""),
                "author": meta.get("author", ""),
                "intent": meta.get("intent", ""),
                "date": e.get("date", ""),
            })
        break
    return conflicts

def cmd_pr_show():
    """Show a PR record's full detail (intent / commits / review history).

    Used by /review to pull intent before judging code changes (e-608).
    Resolution rules for the input identifier:
      - `e-NNN`         → entry id direct match
      - `<int>`         → PR number; looks up the matching entry
      - `https://…/pull/<n>` → URL match
    """
    ident = (os.environ.get("BEACON_PR_IDENT", "") or "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not ident:
        print("Error: PR identifier required (e-id, PR number, or URL)", file=sys.stderr)
        sys.exit(1)

    data = load_project()

    # Find candidate PR entries across all milestones
    found = None
    found_ms_id = ""
    for ms in data.get("milestones", []):
        if not isinstance(ms, dict):
            continue
        for ent in ms.get("entries", []) or []:
            if not isinstance(ent, dict) or ent.get("type") != "pr":
                continue
            meta = ent.get("meta") or {}
            # Match by entry id
            if ent.get("id") == ident:
                found, found_ms_id = ent, ms.get("id", "")
                break
            # Match by PR number (int or numeric string)
            try:
                if ident.isdigit() and int(ident) == meta.get("pr_number"):
                    found, found_ms_id = ent, ms.get("id", "")
                    break
            except (ValueError, AttributeError):
                pass
            # Match by URL
            if meta.get("url") and (meta["url"] == ident or meta["url"].rstrip("/") == ident.rstrip("/")):
                found, found_ms_id = ent, ms.get("id", "")
                break
        if found:
            break

    if not found:
        print(f"Error: no PR entry matches '{ident}'", file=sys.stderr)
        sys.exit(1)

    meta = found.get("meta") or {}
    payload = {
        "entry_id": found.get("id"),
        "ms_id": found_ms_id,
        "description": found.get("description"),
        "status": found.get("status"),
        "url": meta.get("url"),
        "pr_number": meta.get("pr_number"),
        "author": meta.get("author"),
        "intent": meta.get("intent") or "",
        "pr_status": meta.get("pr_status"),
        "review_status": meta.get("review_status"),
        "review_rationale": meta.get("review_rationale"),
        # e-609: review back-and-forth visibility — full transition history
        # so the timeline can render "pending → changes_requested → pending → approved"
        "review_history": meta.get("review_history") or [],
        "commits": [
            {
                "id": c.get("id"),
                "hash": (c.get("meta") or {}).get("hash"),
                "message": c.get("description"),
            }
            for c in (found.get("entries") or [])
            if isinstance(c, dict) and c.get("type") == "commit"
        ],
    }

    if json_mode:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    print(f"PR {payload['entry_id']} (ms: {found_ms_id})")
    if payload["url"]:
        print(f"  URL:    {payload['url']}")
    print(f"  Title:  {payload['description']}")
    print(f"  Status: {payload['status']} / review: {payload['review_status']}")
    if payload["intent"]:
        print(f"  Intent: {payload['intent']}")
    else:
        print(f"  Intent: (none recorded — /review cannot do intent-vs-impl check)")
    if payload["review_rationale"]:
        print(f"  Rationale: {payload['review_rationale']}")
    if payload["review_history"]:
        # e-609: surface review back-and-forth count + the transition trail
        roundtrips = sum(
            1 for i, h in enumerate(payload["review_history"][1:], 1)
            if h["status"] == "pending"
        )
        print(f"  Review history ({len(payload['review_history'])} transitions, "
              f"{roundtrips} round-trip(s)):")
        for h in payload["review_history"]:
            at = h.get("at", "")[:19]  # trim to "YYYY-MM-DDTHH:MM:SS"
            tail = f" — {h['rationale'][:60]}" if h.get("rationale") else ""
            print(f"    {at}  {h.get('status', '?'):<19}{tail}")
    if payload["commits"]:
        print(f"  Commits ({len(payload['commits'])}):")
        for c in payload["commits"]:
            print(f"    {c['hash']}  {c['message']}")

def cmd_pr_close():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not entry_id:
        print("Error: entry ID required", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    try:
        ms, entry = core.pr_close(data, entry_id)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
    save_project(data)
    # ms-119 e-4003: the interface-change 節目 is resolved — stop re-surfacing the
    # AX review nudge for this PR.
    _clear_pr_open_review_triggers(
        _pr_number_from_url(entry.get("meta", {}).get("url", "")),
        pr_repo=_recorded_pr_repo(entry))

    if json_mode:
        print(json.dumps({"entry_id": entry_id, "pr_status": "closed"}, ensure_ascii=False))
    else:
        print(f"Closed PR [{entry_id}]: {entry.get('description', '')}")

def _collect_pr_bound_task_ids(pr_entry: dict, data: dict) -> list:
    """ms-95 / e-2369 — collect the task IDs bound to this PR's commits.

    Two signal sources are unioned, in order:

    1. **Hash-join with beacon-logged commits' ``meta.resolves``** —
       ``pr_add`` stores child commits with only ``meta.hash``, but the
       beacon-logged side (= the entry created by ``beacon log``) carries
       ``meta.resolves = "e-XXX"`` whenever the developer passed
       ``--resolves <task-id>``. Joining by 7-char hash lifts that binding
       up to the PR.
    2. **``e-\\d+`` regex on commit messages** — for projects that don't
       pass ``--resolves`` but mention the task id in the commit message
       (``feat(ms-X): e-YYY ...``), this fallback still catches the
       binding. Common in this very repo's commit log.

    Returns a de-duplicated list of task IDs (strings). Order: stable on
    first encounter so the auto-done report is deterministic.
    """
    bound: list = []
    seen: set = set()

    def _record(tid: str):
        if tid and tid not in seen:
            seen.add(tid)
            bound.append(tid)

    # Build hash → resolves map from beacon-logged commit entries.
    hash_to_resolves: dict = {}
    for ms in data.get("milestones", []):
        if not isinstance(ms, dict):
            continue
        for ent in ms.get("entries", []) or []:
            if not isinstance(ent, dict) or ent.get("type") != "commit":
                continue
            meta = ent.get("meta") or {}
            h = (meta.get("hash") or "")[:7]
            r = (meta.get("resolves") or "").strip()
            if h and r:
                hash_to_resolves[h] = r

    # Walk PR's commit children.
    for child in pr_entry.get("entries", []) or []:
        if not isinstance(child, dict) or child.get("type") != "commit":
            continue
        meta = child.get("meta") or {}
        h = (meta.get("hash") or "")[:7]
        # Signal 1: hash-joined resolves
        if h and h in hash_to_resolves:
            _record(hash_to_resolves[h])
        # Signal 1b: a resolves field may have been set on the PR child
        # directly (forward-compat — currently pr_add doesn't, but future
        # callers might).
        r_direct = (meta.get("resolves") or "").strip()
        if r_direct:
            _record(r_direct)
        # Signal 2: regex on the commit message text.
        msg = child.get("description", "") or ""
        for m in re.findall(r"e-\d+", msg):
            _record(m)

    return bound

def _judge_pr_approve_auto_done(pr_entry: dict, data: dict) -> list:
    """ms-95 / e-2369 — produce per-task judgement for PR approve auto-done.

    Mirrors `/beacon-log` Skill Step 1.9's HIGH / MID / LOW × DONE / SKIP
    judgement, but lives Python-side because `beacon pr approve` is a CLI
    call (not an AI Skill prompt). The matching corpus is the PR
    title/body/intent + every child commit message. The candidate task
    set comes from `_collect_pr_bound_task_ids`.

    Confidence rules (mirrors Step 1.9):
      * **HIGH** — task ID is explicitly mentioned in the PR title /
        intent / one of the commit messages, AND at least one
        description / AC keyword overlaps with the same corpus.
      * **MID**  — keyword overlap only (≥ 1 description / AC keyword
        matches), but no explicit task-id mention in the corpus. Surface
        as a candidate but do not auto-done.
      * **LOW**  — only the task-id was found via a weak signal (e.g.
        resolves was set in beacon log but the description doesn't even
        share a token). Silently dropped.

    Returns a list of dicts:
        {"task_id": str, "confidence": "HIGH"|"MID"|"LOW",
         "description": str, "ac_matched": [str, ...],
         "reason": str}

    Skips tasks that are already done / cancelled (idempotent).
    """
    # Compose the matching corpus.
    pr_meta = pr_entry.get("meta") or {}
    pr_title = pr_entry.get("description", "") or ""
    pr_intent = pr_meta.get("intent", "") or ""
    commit_msgs = [
        (c.get("description") or "")
        for c in (pr_entry.get("entries") or [])
        if isinstance(c, dict) and c.get("type") == "commit"
    ]
    corpus_text = " \n".join([pr_title, pr_intent, *commit_msgs])
    corpus_lower = corpus_text.lower()
    corpus_tokens = core._tokenize(corpus_text)

    bound = _collect_pr_bound_task_ids(pr_entry, data)
    judgements: list = []

    for tid in bound:
        result = core.find_entry(data, tid)
        if not result:
            # Bound id points to a nonexistent / removed entry — skip
            # silently (matches PR-not-found fail-soft style).
            continue
        _ms, _parent, task_entry, _idx = result
        if task_entry.get("type") != "task":
            # The bind pointed at a commit / note / PR — not actionable.
            continue
        if task_entry.get("status") in ("done", "cancelled"):
            # Idempotent: a re-approve doesn't re-done.
            continue

        # Build task-side text for keyword matching.
        task_desc = task_entry.get("description", "") or ""
        ac_text = task_entry.get("acceptance_criteria", "") or ""
        motivation = task_entry.get("motivation", "") or ""
        task_side_text = " ".join([task_desc, ac_text, motivation])
        task_tokens = core._tokenize(task_side_text)
        overlap = task_tokens & corpus_tokens
        ac_matched = sorted(overlap)[:5]

        # HIGH: task-id explicit in corpus AND ≥1 keyword overlap.
        # MID:  keyword overlap only, no explicit mention.
        # LOW:  no overlap (drops silently).
        explicit_mention = tid in re.findall(r"e-\d+", corpus_text)
        if explicit_mention and overlap:
            confidence = "HIGH"
        elif overlap:
            confidence = "MID"
        elif explicit_mention:
            # Explicit binding but zero keyword overlap → conservative
            # MID (= surface for user review, don't auto-done).
            confidence = "MID"
        else:
            confidence = "LOW"

        if confidence == "LOW":
            continue

        pr_num = pr_meta.get("pr_number")
        pr_label = f"#{pr_num}" if pr_num else pr_entry.get("id", "")
        kw_list = ", ".join(ac_matched) if ac_matched else "(no AC keywords)"
        reason = (
            f"Auto-done from PR approve [{pr_label}]: "
            f"{(pr_title or '').strip()[:120]}. "
            f"AC keywords matched: {kw_list}"
        )
        judgements.append({
            "task_id": tid,
            "confidence": confidence,
            "description": task_desc,
            "ac_matched": ac_matched,
            "reason": reason,
        })

    return judgements


def _decided_by_for_review() -> str:
    """The decided_by for a PR review adjudication, derived from the SESSION KIND
    (ms-154 e-5669) rather than hardcoded ``autonomous-AI``.

    Before this, ``_record_review_decision`` recorded ``autonomous-AI`` for every
    approve/reject/re-work — even when a HUMAN pressed the button — so the audit
    field mis-attributed human decisions to the AI. An AI session adjudicating on
    the independent-judge verdicts is the most-audit-critical ``autonomous-AI``
    owner (the docstring's original intent); a human terminal session decided it
    directly. Mirrors ``cmd_target._decided_by_for_gate`` for cross-capability
    consistency (its ``human-delegated`` gloss-vs-usage tension is a known
    follow-up, e-5670 — NOT re-litigated here).

    ms-166 e-5972 (保守性 M1): the single source is now
    ``commands_shared.decided_by_for_review`` (leaf), shared by review-adjudication
    and pr-intent derivation too. This thin wrapper keeps the cmd_pr-local name its
    call sites already use, delegating so no 兄弟 module re-implements the mapping."""
    from commands_shared import decided_by_for_review
    return decided_by_for_review()


def _review_evidence_from_env() -> list:
    """Real evidence links a caller cites for a review adjudication, from
    ``BEACON_EVIDENCE`` (newline-separated, empties dropped) — ms-154 e-5669.

    The point is that evidence is now CAPTURABLE at all: the params existed but
    no call site or CLI flag fed them, so review decisions were structurally
    evidence-empty even at approve time (when findings docs exist). Empty stays
    honest-allowed (e-5650) — this only makes non-empty POSSIBLE. Never carries
    the PR self-reference (``related.task_id`` already does)."""
    raw = os.environ.get("BEACON_EVIDENCE", "")
    return [ln.strip() for ln in raw.splitlines() if ln.strip()]


def _record_review_decision(entry_id: str, verdict: str, rationale: str,
                            decided_by: str = "autonomous-AI",
                            evidence=None) -> None:
    """ms-154 e-5593 — best-effort: record a PR review verdict to the decision arm.

    review 採否 (approve / re-work / reject) は CLI 側の判断で server の書き込み口
    (= POST /api/projects/{id}/decisions) を通して統一 decision stream に載せる。
    cloud mode 専用 (= decision stream は server 側)。承認フローを絶対に壊さない
    (= flag not gate) が、失敗は無言にしない。失敗契約の単一真実源は
    ``commands_shared.best_effort_decision_write`` (ms-166 e-6757 — 例外ごとの挙動は
    そちらの docstring を参照)。旧 ``except BaseException: pass`` では、採否は PR に
    適用されたのに監査 arm には残らない、という食い違いが無言で起きていた。

    ``verdict`` は ``approve`` / ``re-work`` / ``reject``。``decided_by`` は誰が採否を
    決めたか (default ``autonomous-AI`` = 独立レビューは AI judge verdict が主で最も監査
    が要る。人間が採否を指示した場合は呼び出し側が上書き)。``evidence`` は採否を裏付ける
    **実 link (findings doc / 会話 / commit) のみ** で、空でも通す (ms-154 e-5650): 対象
    PR 自身への参照 (``pr:<id>``) は ``related.task_id`` が運ぶので自己参照は積まない。
    who は server が token から stamp する。
    """
    from commands_shared import (best_effort_decision_write, _is_cloud_mode,
                                 _get_api_client)
    with best_effort_decision_write(
            f"review-adjudication for PR entry={entry_id or '?'} verdict={verdict}",
            recovery_hint="the adjudication itself is applied — do not re-adjudicate"):
        if not _is_cloud_mode():
            return
        client, config = _get_api_client()
        project_id = config.get("project_id", "")
        if not project_id:
            return
        client.record_decision(project_id, {
            "kind": "review-adjudication",
            "decision": verdict,
            "rationale": rationale or None,
            "decided_by": decided_by,
            "evidence": [ln for ln in (evidence or []) if ln],
            "related": {"task_id": entry_id},
        })


def _derive_pr_intent_decision(pr_number, title: str, intent: str) -> None:
    """ms-166 e-5972 — write-through: derive a ``pr-intent`` decision from the PR's
    declared intent at record time, so a change's "why" reaches the decision arm as
    a DERIVED product (no separate ``beacon decision record``). No-op when the PR
    carries no intent (nothing to derive). cloud-only, best-effort but LOGGED on
    failure (``best_effort_decision_write``) so it never breaks ``pr add``."""
    import decision_derive
    payload = decision_derive.build_pr_intent_decision(
        pr_number, title, intent, decided_by=_decided_by_for_review())
    if payload is None:
        return
    from commands_shared import (best_effort_decision_write, _is_cloud_mode,
                                 _get_api_client)
    with best_effort_decision_write(f"pr-intent for PR #{pr_number}"):
        if not _is_cloud_mode():
            return
        client, config = _get_api_client()
        project_id = config.get("project_id", "")
        if project_id:
            client.record_decision(project_id, payload)


def _auto_done_evidence(pr_entry: dict, judgement: dict) -> list:
    """自動完了の判断記録に載せる **実 link** (ms-166 e-6997)。

    この done は「この PR の commit がこのタスクを解決した」という機械の推定なので、
    推定に使った材料そのものが根拠になる: PR 番号と、紐づけに使った commit のハッシュ。
    自己参照 (``task:<自分>``) は積まない — 実 link を持たない決定を非空に見せかける
    旧挙動 (e-5650 で廃止) の再演になる。材料が取れなければ空で返す (= 裏付けの無い
    判断として正直に残す)。
    """
    out = []
    pr_num = _pr_number_from_url((pr_entry.get("meta") or {}).get("url", ""))
    if pr_num:
        out.append(f"pr:{pr_num}")
    # commit は **PR の子として記録されているもの** から取る。judgement dict には
    # ハッシュが無い (task_id / confidence / description / ac_matched / reason だけ) ——
    # 最初に書いた版は judgement.get("hashes") を読んでおり、**存在しない鍵なので常に
    # 空**になる形だった。推定の材料は PR の commit 群なので、そこから読む。
    for child in (pr_entry.get("entries") or []):
        if not isinstance(child, dict) or child.get("type") != "commit":
            continue
        h = ((child.get("meta") or {}).get("hash") or "")[:7]
        if h:
            out.append(f"commit:{h}")
    return out


def cmd_pr_approve():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    rationale = os.environ.get("BEACON_RATIONALE", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    no_auto_done = os.environ.get("BEACON_NO_AUTO_DONE", "") == "1"

    if not entry_id:
        print("Error: entry ID required", file=sys.stderr)
        sys.exit(1)

    if not rationale:
        try:
            rationale = input("承認の根拠・受け入れたトレードオフは？ (Rationale for approval): ").strip()
        except (EOFError, KeyboardInterrupt):
            pass

    if not rationale:
        print("Error: rationale is required for approve. Decision trail must be complete.", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    try:
        ms, entry = core.pr_approve(data, entry_id, rationale=rationale)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)

    # ms-119 e-4060: refuse to approve while independent reviews (AX /
    # maintainability) are still owed for this PR. Runs BEFORE save_project, so a
    # blocked approve persists nothing (the in-memory pr_approve is discarded on
    # exit). This is the GATE half of closing the review loop — firing a review
    # trigger is meaningless unless approve/merge structurally wait on it.
    _review_gate_check(_pr_number_from_url(entry.get("meta", {}).get("url", "")),
                       pr_repo=_recorded_pr_repo(entry),
                       action="approve")

    # ms-95 / e-2369 — auto-done tasks bound to this PR's commits via
    # `meta.resolves` (or `e-XXX` mention in the commit messages). HIGH
    # confidence → done with explicit `done_reason`; MID → surface as a
    # warning for the user to follow up; LOW → silent. Skipped entirely
    # when --no-auto-done is set (= BEACON_NO_AUTO_DONE=1).
    auto_done_results: list = []
    mid_warnings: list = []
    if not no_auto_done:
        try:
            judgements = _judge_pr_approve_auto_done(entry, data)
        except Exception:
            # Fail-soft: never break the approve flow because of the
            # auto-done helper. The save below still records the approve.
            judgements = []
        for j in judgements:
            if j["confidence"] == "HIGH":
                try:
                    core.task_done(
                        data, j["task_id"], reason=j["reason"],
                        # ms-166 e-6997: この done は **機械が PR の解決を推定して**
                        # 下した判断なので、帰属は autonomous-AI。根拠は推定の materials
                        # そのもの (この PR と、紐づけに使った commit) を実 link で渡す。
                        # 以前はこの経路が判断記録を 1 件も残さず、本番の task-done 39 件に
                        # PR 承認由来が 0 件だった (独立 judge 実測)。
                        decided_by="autonomous-AI",
                        evidence=_auto_done_evidence(entry, j),
                        # この経路の保存も commands_shared.save_project (下の
                        # save_project) なので flush される。
                        capture_decision=True,
                        # ms-166 e-6898: この経路は機械が「PR が解決した」と
                        # 判断して閉じるので、受入条件の各節が満たされたかは
                        # 判定できない。黙って素通りさせず、判定を出さずに通した
                        # ことを理由付きで記録に残す (= 債務として数えられる)。
                        ac_waive=(
                            "PR 承認による自動完了。この経路は機械が解決を推定して"
                            "閉じるため、受入条件の節ごとの充足は判定していない "
                            "(ms-166 e-6898)。突合が要るなら人 / AI が別途行う"),
                    )
                    auto_done_results.append(j)
                except ValueError as exc:
                    # ms-166 e-6898: 以前はここで `pass` して **何が起きたかを
                    # 誰にも言わなかった**。想定は「collect と done の間に task が
                    # 消えた」だけだったが、同じ except は新しい関門の拒否も飲み込む。
                    # 自動完了が静かに起きなくなる経路は、この MS が掃討している
                    # silent 非機能そのものなので、理由を必ず出す。
                    print(f"Warning: 自動完了を飛ばしました ({j['task_id']}): {exc}",
                          file=sys.stderr)
            elif j["confidence"] == "MID":
                mid_warnings.append(j)

    save_project(data)
    _record_review_decision(entry_id, "approve", rationale,
                            decided_by=_decided_by_for_review(),
                            evidence=_review_evidence_from_env())

    if json_mode:
        out = {
            "entry_id": entry_id,
            "review_status": "approved",
            "review_rationale": rationale,
            # ms-166 e-6898 (独立レビュー AX high): この経路は毎回 ac_waive する
            # (機械が解決を推定して閉じるので節を判定できない)。その事実を出力に
            # 出さないと「エラーが出ない = 受入条件も通った」と読まれる。
            "auto_done": [
                {"task_id": j["task_id"], "reason": j["reason"],
                 "acceptance_criteria_checked": False,
                 "acceptance_criteria_state": "waived"}
                for j in auto_done_results
            ],
            "mid_candidates": [
                {"task_id": j["task_id"], "description": j["description"]}
                for j in mid_warnings
            ],
        }
        print(json.dumps(out, ensure_ascii=False))
    else:
        print(f"Approved PR [{entry_id}]: {entry.get('description', '')}")
        if rationale:
            print(f"  Rationale: {rationale}")
        for j in auto_done_results:
            # 「HIGH confidence」だけを出すと、受入条件も照合したように読める。
            # 照合していないことを同じ行に必ず連結する (独立レビュー AX high)。
            print(
                f"  ✓ Auto-done: {j['task_id']} ({j['description'][:60]}) "
                f"— HIGH confidence (受入条件は未照合 / waived)"
            )
        for j in mid_warnings:
            print(
                f"  ⚠ Candidate: {j['task_id']} ({j['description'][:60]}) "
                f"— MID confidence, run "
                f"'beacon task done {j['task_id']} --reason ...' if AC is met"
            )

def cmd_pr_reject():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    rationale = os.environ.get("BEACON_RATIONALE", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not entry_id:
        print("Error: entry ID required", file=sys.stderr)
        sys.exit(1)

    if not rationale:
        try:
            rationale = input("却下の理由・懸念点は？ (Rationale for rejection): ").strip()
        except (EOFError, KeyboardInterrupt):
            pass

    if not rationale:
        print("Error: rationale is required for reject. Decision trail must be complete.", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    try:
        ms, entry = core.pr_reject(data, entry_id, rationale=rationale)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
    save_project(data)
    _record_review_decision(entry_id, "reject", rationale,
                            decided_by=_decided_by_for_review(),
                            evidence=_review_evidence_from_env())

    if json_mode:
        print(json.dumps({"entry_id": entry_id, "review_status": "rejected",
                          "review_rationale": rationale}, ensure_ascii=False))
    else:
        print(f"Rejected PR [{entry_id}]: {entry.get('description', '')}")
        if rationale:
            print(f"  Rationale: {rationale}")

def cmd_pr_request_review():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not entry_id:
        print("Error: entry ID required", file=sys.stderr)
        sys.exit(1)
    data = load_project()
    try:
        ms, entry = core.pr_request_review(data, entry_id)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
    save_project(data)
    if json_mode:
        print(json.dumps({"entry_id": entry_id, "pr_status": "in_review"}, ensure_ascii=False))
    else:
        print(f"In review: [{entry_id}]: {entry.get('description', '')}")

def cmd_pr_request_changes():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    rationale = os.environ.get("BEACON_RATIONALE", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not entry_id:
        print("Error: entry ID required", file=sys.stderr)
        sys.exit(1)

    if not rationale:
        try:
            rationale = input("修正要求の理由・具体的な懸念点は？ (Reason for requesting changes): ").strip()
        except (EOFError, KeyboardInterrupt):
            pass

    if not rationale:
        print("Error: rationale is required for request-changes. Decision trail must be complete.", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    try:
        ms, entry = core.pr_request_changes(data, entry_id, rationale=rationale)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
    save_project(data)
    # ms-154 e-5652 (naming 対照): the same "send it back to be fixed" act wears two
    # deliberately-distinct names because it lives in two vocabularies:
    #   - PR review STATE machine → ``changes_requested`` (GitHub-aligned:
    #     pending → changes_requested → approved; see cmd_pr.py:297).
    #   - decision-arm VERDICT enum → ``re-work`` (approve / re-work / reject, shared
    #     with what was the Trek leader-review verdict until ms-185 removed it;
    #     the enum itself stays — see server/decision_event.py).
    # They are NOT unified: the state machine and the verdict vocabulary are separate
    # axes. This mapping is the one point they meet, so it is named here explicitly.
    _record_review_decision(entry_id, "re-work", rationale,
                            decided_by=_decided_by_for_review(),
                            evidence=_review_evidence_from_env())

    if json_mode:
        print(json.dumps({"entry_id": entry_id, "review_status": "changes_requested"}, ensure_ascii=False))
    else:
        print(f"Changes requested on PR [{entry_id}]: {entry.get('description', '')}")
        if rationale:
            print(f"  Reason: {rationale}")

# REMOVED (ms-185 e-7079): `_trek_finalize_consent_active`, which let
# `BEACON_TREK_FINALIZE_CONSENT=1` bypass the merge ban below.
#
# That bypass existed for one caller: the `beacon-trek-finalize` Skill, which
# exported the variable before delegating to `beacon pr merge` so the ban could
# tell a collective confirmation from an AI self-merge. e-7069 deleted that
# Skill from all three places it lived, and a grep over bin / lib / server /
# scripts / skills / shared / plugins / beacon_cli / channel finds **no
# remaining code that sets this variable**. Nothing legitimate can turn it on.
#
# A bypass nobody can legitimately set is not harmless. It stays reachable by
# accident or by a leaked environment, it is one of the three signals that
# decide whether the merge ban fires at all, and the refusal message had
# already been edited to advertise only "Two" paths — so the message and the
# code disagreed, which is how an independent maintainability review of
# PR #827 found it. Removing it makes the code say what the message says.
def _ai_session_merge_ban_active() -> bool:
    """ms-92 / e-2169 — refuse AI-session individual PR merge.

    See CORE doc ``pr-review-autonomy-boundary`` for the rationale: AI
    sessions are authorised to approve / reject / request-changes on
    PRs, but **merge** belongs to the user, so the AI can't self-loop
    "I wrote it, I approved it, I merged it" without the user ever
    exercising codebase ownership. (Until ms-185 e-7079 the sanctioned
    merger was a Trek-unit collective confirmation; that Skill is gone,
    and with it the third bypass signal — see the note above the
    function.)

    The ban is on by default for AI sessions and bypassed only when
    one of two explicit signals is present:

      * ``BEACON_PR_MERGE_USER_OVERRIDE=1`` — user explicit opt-in
        escape hatch (= user prompt phrased the merge directly).
      * ``BEACON_SESSION_KIND=human`` — non-AI session (= straight
        terminal usage). Default ``BEACON_SESSION_KIND`` (unset) is
        treated as AI for safety; humans wanting straight-line merge
        can either set the env var globally or use the override.

    Returns True if the ban should fire (= refuse the merge).
    """
    if os.environ.get("BEACON_PR_MERGE_USER_OVERRIDE", "") == "1":
        return False
    kind = (os.environ.get("BEACON_SESSION_KIND", "") or "").strip().lower()
    if kind == "human":
        return False
    return True

def cmd_pr_merge():
    entry_id = os.environ.get("BEACON_ENTRY_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not entry_id:
        print("Error: entry ID required", file=sys.stderr)
        sys.exit(1)
    # ms-92 / e-2169 — AI-session merge ban. Refuses the call when the
    # 2 escape hatches (user override / human session kind) are all absent.
    # (A third, a Trek-finalize consent, existed until ms-185 e-7079.)
    # The error message names every escape
    # so a stuck user can pick the right one for their context.
    if _ai_session_merge_ban_active():
        print(
            "Error: individual PR merge from an AI session is refused "
            "(ms-92 / e-2169 structural ban).\n"
            "  See CORE doc `pr-review-autonomy-boundary` for the role "
            "split (= AI approves, the user merges, the user releases).\n"
            "  Bypass paths (= one of these makes the merge proceed):\n"
            # ms-185 e-7079: there used to be a third path, a Trek-unit
            # collective confirmation. The Skill that minted it was deleted in
            # e-7069 and the bypass itself is now gone too, so these two are
            # the whole list — the message and _ai_session_merge_ban_active
            # agree on the count.
            "    1. BEACON_PR_MERGE_USER_OVERRIDE=1 — explicit user "
            "opt-in for one-off merges.\n"
            "    2. BEACON_SESSION_KIND=human — declare the calling "
            "session is human-driven (= straight terminal use).\n"
            "  1 は、人間が会話でこの PR の取り込みをはっきり頼んだときに付けます。",
            file=sys.stderr,
        )
        sys.exit(2)
    _skip_reason = (os.environ.get("BEACON_SKIP_REVIEWS_REASON", "") or "").strip()
    if os.environ.get("BEACON_SKIP_REVIEWS", "") == "1" and (
            not _skip_reason or _skip_reason.startswith("--")):
        print(f"Error: --skip-reviews には、レビューを省く理由が要ります (受け取った値: {_skip_reason!r})。"
              f"何も記録せず、取り込んでもいません。\n"
              f"  使い方: beacon pr merge <entry-id> --skip-reviews \"理由\"", file=sys.stderr)
        sys.exit(2)
    import datetime
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    data = load_project()
    try:
        ms, entry = core.pr_merge(data, entry_id, date=today)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
    # ms-119 e-4060: refuse to merge while independent reviews are still owed for
    # this PR (same gate as approve). BEFORE save_project so a blocked merge
    # persists nothing. The user-override / human-session escape hatches above
    # are orthogonal (they gate the AI-merge-autonomy boundary, not the review).
    _pr_num = _pr_number_from_url(entry.get("meta", {}).get("url", ""))
    _pr_repo = _recorded_pr_repo(entry)
    if _skip_reason:
        _skip_owed_reviews(_pr_num, _pr_repo, entry, _skip_reason)
    _gated_head = _review_gate_check(_pr_num, pr_repo=_pr_repo, action="merge")
    _ensure_review_gate_mark(_pr_num, _pr_repo, _gated_head)
    # ms-119 e-7463: **GitHub で実際に取り込んでから** 記録する。以前は動詞名も
    # 出力も「Merged」と言うのに、実体は beacon の記録を merged にするだけで
    # GitHub では何も起きなかった (PR #846 で実踏: 記録は merged、GitHub は OPEN /
    # mergeCommit=null、exit 0)。関門 (レビュー義務 / AI セッション禁止) はこの
    # コマンドが持っているので、取り込みの口を 1 本に揃え、関門が実際の取り込みの
    # **前** で効くようにする。取り込みに失敗したら何も記録しない (save の前)。
    _github_outcome = _merge_on_github(_pr_num, _pr_repo, _gated_head)
    save_project(data)
    # ms-119 e-4003: PR merged — interface change resolved, clear its AX nudge.
    _clear_pr_open_review_triggers(_pr_num, pr_repo=_pr_repo)
    if json_mode:
        print(json.dumps({"entry_id": entry_id, "pr_status": "merged",
                          "github": _github_outcome}, ensure_ascii=False))
    else:
        _how = ("GitHub で取り込みました"
                if _github_outcome == "merged-now"
                else "GitHub では既に取り込み済みだったので、記録を揃えました")
        print(f"Merged PR [{entry_id}]: {entry.get('description', '')}")
        print(f"  ({_how}。GitHub 上で MERGED を確認済み)")


#: 別プロセスで呼ぶときの入口 (commands.py はこの module を import するので、逆には import できない)
_COMMANDS_PY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "commands.py")


def _skip_owed_reviews(pr_number: str, pr_repo: str, entry: dict, reason: str) -> None:
    """``pr merge --skip-reviews``: まだ要るレビューを、人間の判断として理由付きで免除する (e-7606)。

    免除の規則と記録は ``beacon review skip`` が持つので、それを種別ごとに呼ぶ。ここで足すのは
    「人間の合図が無ければ何も書かずに止まる」ことだけ。取り込みの許可
    (``BEACON_PR_MERGE_USER_OVERRIDE``) では代えられない — 「取り込んで」は「見なくてよい」ではない。
    """
    if _review_skip_gate_record()["signal"] not in HUMAN_WAIVER_SIGNALS:
        print("Error: --skip-reviews (レビューの免除) は人間の判断です。何も記録せず、取り込んでもいません。\n"
              "  人間がこの PR のレビューを省くと言ったときだけ、BEACON_REVIEW_SKIP_USER_OVERRIDE=1 を付けて"
              "打ち直してください。\n"
              "  言われていなければ、レビューを実行してください: /beacon-review-run", file=sys.stderr)
        sys.exit(2)
    obligations = pr_review_obligations(pr_number, pr_repo)
    if not obligations.get("resolved"):
        return                      # head が不明。すぐ後の関門が、理由を言って止める
    # 手元の関門は、前の版への免除や、人間の合図が無い免除も数える。それらは GitHub の印には
    # 使えないので、いま人間が決めた免除として取り直す
    head = obligations.get("head_sha")
    usable = {r["review_type"] for r in read_pr_review_skips(pr_number, pr_repo)
              if r["signal"] in HUMAN_WAIVER_SIGNALS and r["skipped_at_sha"] == head}
    owed = review_blocking_types(obligations) + [
        s["review"] for s in obligations.get("skipped") or [] if s["review"] not in usable]
    if not owed:
        print("ℹ 免除するレビューはありません (いまの版に必要なものは済んでいます)。", file=sys.stderr)
        return
    for review_type in owed:
        # skip は「review-due の印が在るか」で義務の有無を見る。別のコンテナで作った PR には印が
        # 無く、免除が空振りになるので、導出で要ると分かっている種別の印を先に置く
        _fire_review_due_for_pr(review_type, review_type, pr_number, entry.get("description", ""),
                                entry.get("meta", {}).get("url", ""), pr_repo=pr_repo)
        env = {**os.environ, "BEACON_REVIEW_TYPE": review_type, "BEACON_PR_NUMBER": pr_number,
               "BEACON_PR_REPO": pr_repo, "BEACON_TARGET_ID": "", "BEACON_REASON": reason,
               "BEACON_JSON": "",
               # GitHub の印は、全種別がそろってから _ensure_review_gate_mark が 1 回で付ける
               "BEACON_REVIEW_GATE_CI": ""}
        done = subprocess.run([sys.executable, _COMMANDS_PY, "review_skip"], env=env,
                              capture_output=True, text=True)
        if done.returncode != 0:
            print(done.stdout + done.stderr, file=sys.stderr)
            earlier = owed[:owed.index(review_type)]
            print(f"Error: {review_type} の免除を記録できなかったので、取り込んでいません。"
                  + (f"先に記録した {', '.join(earlier)} の免除は残っています。" if earlier else ""),
                  file=sys.stderr)
            sys.exit(done.returncode)
    print(f"レビューを免除しました (未実施: {', '.join(owed)})。理由: {reason}\n"
          f"  この後の取り込みに失敗しても、免除の記録は残ります。コミットを積んだら、GitHub の印には"
          f"使えなくなるので、もう一度人間に確かめてください。", file=sys.stderr)


def _ensure_review_gate_mark(pr_number: str, pr_repo: str, head: str) -> None:
    """関門を通ったのに GitHub の必須チェックの印が付いていなければ、取り込む前に付ける (e-7606)。

    印が付いていないリポジトリ (関門を GitHub に置いていない) では何もしない。override で通した
    PR にも付けない — レビューが済んでいないのに、GitHub に「済んだ」と書くことになる。
    付けられなくても止めない。取り込めるかは、この後 GitHub が決める。
    """
    if not (head and pr_repo):
        return
    try:
        state = gh_port.commit_status(pr_repo, head, REVIEW_GATE_CONTEXT)
    except Exception as exc:
        print(f"⚠ GitHub の印 ({REVIEW_GATE_CONTEXT}) を読めませんでした: {exc}", file=sys.stderr)
        return
    if state in ("", "success"):
        return
    obligations = pr_review_obligations(pr_number, pr_repo)
    if obligations.get("pr_state") != "OPEN" or obligations.get("head_sha") != head:
        return                      # 取り込み済み・閉じた・版が動いた。どうするかは、この後の取り込みが言う
    refusal = review_gate_mark_refusal(obligations)
    if refusal:
        print(f"⚠ GitHub の印 ({REVIEW_GATE_CONTEXT}) は付けていません: {refusal}\n"
              f"  レビューを実行する (/beacon-review-run) か、人間が省くと決めたときだけ "
              f"{REVIEW_SKIP_AND_MERGE}", file=sys.stderr)
        return
    print(f"GitHub に印 ({REVIEW_GATE_CONTEXT}) を付けています…", file=sys.stderr)
    error = post_review_gate_mark(pr_number, pr_repo, head, review_gate_ci_description(obligations))
    if error:
        print(f"⚠ GitHub の印を付けられませんでした: {error}", file=sys.stderr)


def _merge_on_github(pr_number: str, pr_repo: str, gated_head: str = "") -> str:
    """PR を GitHub で取り込み、**取り込まれたことを確かめて** 結果を返す (ms-119 e-7463)。

    返り値: ``"merged-now"`` (この呼び出しで取り込んだ) / ``"already-merged"``
    (既に取り込み済みだった)。取り込めなかった・確かめられなかったときは
    **記録せずに** 非 0 で終わる —— 記録と GitHub が食い違ったまま成功を返す経路を
    残さない。

    取り込みは ``gh pr merge --merge`` (merge commit)。squash / rebase は commit の
    hash を作り直すので、beacon の記録が指す hash が main から辿れなくなる。
    ``--auto`` は付けない (必須チェックの無いリポジトリでは CI を待たずに即座に
    取り込まれ、付けた側は「待ってくれる」と誤解する)。
    """
    def _fail(msg: str) -> None:
        print(f"Error: {msg}\n  beacon の記録は変えていません (merged にしていません)。",
              file=sys.stderr)
        sys.exit(1)

    if not pr_number:
        _fail("この記録の URL から PR 番号を読めないため、GitHub で取り込めません。")
    # **リポジトリを補完しない** (PR #855 独立 AX、実測): リポジトリが空のまま
    # gh を打つと、gh はいまの作業フォルダのリポジトリの **同じ番号の別の PR** を
    # 対象にする。関門も状態確認も同じ空の repo で見るので、一度もこの記録の PR を
    # 確かめないまま、取り消せない取り込みが起きうる。
    if not pr_repo:
        _fail(f"この記録 (PR #{pr_number}) がどのリポジトリの PR かを読み取れないため、"
              f"GitHub で取り込めません (いまの作業フォルダのリポジトリで補うと、"
              f"同じ番号の別の PR を取り込みかねません)。`beacon pr sync` で記録の"
              f"URL を揃えるか、gh で取り込んでから記録してください。")
    _head, state, err = resolve_pr_head(pr_number, pr_repo)
    where = f"{pr_repo}#{pr_number}" if pr_repo else f"PR #{pr_number}"
    if state == "MERGED":
        return "already-merged"
    if state == "CLOSED":
        _fail(f"{where} は GitHub で取り込まれずに閉じられています。")
    if state != "OPEN":
        _fail(f"{where} の状態を GitHub で確かめられませんでした ({err or state or '不明'})。"
              f"確かめられないまま取り込み・記録はしません。")
    # **関門が判定した版に固定して取り込む** (PR #855 独立 AX、実測)。関門は
    # 「この sha のレビューが済んでいるか」を見るので、関門の後に push が入ると
    # レビューしていない版が取り込まれる。--match-head-commit を付けると、head が
    # 動いていれば gh が拒否する。関門が head を解決できず override で通した
    # 場合 (gated_head 空) は、いま読んだ head に固定する。
    pin = gated_head or _head
    if gated_head and _head and gated_head != _head:
        _fail(f"{where} の head が関門の判定 ({gated_head[:12]}) の後に "
              f"{_head[:12]} へ動きました。新しい版はレビューを通っていないので"
              f"取り込みません。関門からやり直してください。")
    if not pin:
        _fail(f"{where} の head を確かめられないため、取り込む版を固定できません。")
    try:
        result = gh_port.pr_merge(str(pr_number), pr_repo, pin)
    except Exception as exc:
        _fail(f"{where} を GitHub で取り込めませんでした ({type(exc).__name__}: {exc})。")
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        _fail(f"{where} を GitHub で取り込めませんでした "
              f"({detail[-1] if detail else f'exit {result.returncode}'})。")
    # gh が成功を返しても MERGED とは限らない (自動取り込みの予約になった等)。
    # 記録の前に GitHub の状態を読み直して確かめる。
    _head2, state2, err2 = resolve_pr_head(pr_number, pr_repo)
    if state2 != "MERGED":
        _fail(f"gh pr merge は成功を返しましたが、{where} は GitHub 上でまだ "
              f"{state2 or '不明'} です ({err2 or '取り込みの予約になった可能性'})。"
              f"取り込まれたのを確かめてから beacon pr merge を打ち直してください。")
    return "merged-now"

# 表示側が **意図して出さない** 種別 (ms-166 e-6871 の独立保守性レビュー M-3)。
#
# "skip" は「見た上で遷移不要」なので列挙に出す意味がない。だがそれを「たまたま
# コードに名前が出てこない」状態で済ませると、知らない種別が落ちているのと区別が
# つかない。意図を名前で残し、網羅性テストが
# 「出す種別 ∪ 意図して出さない種別 == 全種別」を機械で確かめる。
_SILENT_ACTION_KINDS = frozenset({"skip"})


def _print_pr_sync_plan(actions: list) -> None:
    """突合の計画を出す。**見ていないものを「異常なし」と言わない。**

    旧実装は「状態遷移が要る記録」が 0 件なら無条件に
    "All beacon PR entries are already aligned with GitHub." と出していた。だが
    plan は識別できなかった記録を無言で落としていたので、**1 件も見ていなくても
    この行が出た** (実測 2026-10-06: url='772'/'775' の記録 2 件が MERGED を
    in_review のまま持っていたのに「すべて整合」が出た。ms-166 e-6871)。

    何も言わないより悪い — 読み手は緑を信じて次に進む。整合を名乗れるのは、
    状態遷移も・判別できない記録も・照合できない記録も・二重登録も 0 件のときだけ。
    """
    by_kind: dict = {}
    for a in actions or []:
        by_kind.setdefault(a.get("action", ""), []).append(a)
    moves = by_kind.get("merge", []) + by_kind.get("close", [])
    unreadable = by_kind.get("unreadable", [])
    unmatched = by_kind.get("unmatched", [])
    outside = by_kind.get("out_of_window", [])
    other_repo = by_kind.get("other_repo", [])
    blocked = by_kind.get("blocked_by_duplicate", [])
    # 人が既に取り消し済みの二重登録 (ms-166 e-6941)。報告はするが「決める必要が
    # ある件数」には入れない — 混ぜると整理しても数字が減らず、何件残っているのかを
    # 数える母集団が出せない。
    human_decided_dups = by_kind.get("duplicate_human_decided", [])
    dups = by_kind.get("duplicate", [])
    repairs = [a for a in (actions or []) if a.get("needs_repair")]

    def _lines(rows: list, render, cap: int = 10) -> None:
        """打ち切り + 残り件数の形は module レベルの `_capped_rows` が所管する。

        ここは「出力する」だけ。形を 2 つ持たないため (独立レビュー PR #793、low)。
        """
        out = _capped_rows(rows, render, cap=cap)
        if out:
            print(out)

    if not (moves or unreadable or unmatched or dups or repairs or blocked
            or human_decided_dups or other_repo):
        tail = (f"、照合した範囲の外 {len(outside)} 件" if outside else "")
        print("beacon の PR 記録は GitHub と整合しています "
              f"(照合した記録 {len(actions or []) - len(outside)} 件、"
              f"判別できなかった記録 0 件{tail})。")
        return

    if moves:
        print(f"状態を揃える記録 ({len(moves)} 件):")
        _lines(moves, lambda a: (f"  [{a['entry_id']}] PR#{a['pr_number']}: "
                                 f"{a['from_status']} → {a['to_status']} ({a['reason']})"))
    if repairs:
        print(f"識別の形を揃える記録 ({len(repairs)} 件 — 裸の番号 / 整数キー欠落):")
        _lines(repairs, lambda a: (f"  [{a['entry_id']}] PR#{a['pr_number']}"
                                   + (f" → {a['canonical_url']}"
                                      if a.get("canonical_url") else "")))
    if unreadable:
        print(f"⚠ どの PR か判別できない記録 ({len(unreadable)} 件) "
              "— 突合はこれらを見ていません:")
        _lines(unreadable, lambda a: f"  [{a['entry_id']}] {a['reason']}")
    if unmatched:
        print(f"⚠ GitHub 側に見つからない記録 ({len(unmatched)} 件) "
              "— 整合ではなく照合できていない状態です:")
        _lines(unmatched,
               lambda a: f"  [{a['entry_id']}] PR#{a['pr_number']}: {a['reason']}")
    if outside:
        # 警告ではない (⚠ を付けない)。取得範囲を広げれば照合できる、ただの事実。
        print(f"照合した範囲の外にある記録: {len(outside)} 件 "
              "(取得件数を増やせば照合できます)")
    if other_repo:
        print(f"⚠ 別リポジトリの PR なので照合していない記録 ({len(other_repo)} 件) "
              "— このプロジェクトのリポジトリしか見ていません。GitHub で状態を確かめてください:")
        _lines(other_repo,
               lambda a: f"  [{a['entry_id']}] PR#{a['pr_number']}: {a['reason']}")
    if blocked:
        print(f"⚠ 二重登録のため自動では動かさなかった記録 ({len(blocked)} 件) "
              "— 人が下した判断 (重複として捨てた等) を上書きしないため:")
        _lines(blocked, lambda a: (f"  [{a['entry_id']}] PR#{a['pr_number']}: "
                                   f"{a['from_status']} のまま "
                                   f"(本来は {a.get('intended_to_status')} に揃う)"))
    if human_decided_dups:
        # ⚠ を付けない。人の判断が既に入っており、やることは残っていない。
        print(f"二重登録だが人が判断済みの記録: {len(human_decided_dups)} 件 "
              "(理由つきで取り消されているため動かしません)")
        _lines(human_decided_dups,
               lambda a: (f"  [{a['entry_id']}] PR#{a['pr_number']}: "
                          f"{a['from_status']} のまま"))
    if dups:
        print(f"⚠ 同じ PR を指す記録が複数ある ({len(dups)} 組) "
              "— どちらを残すかは人の判断です:")
        _lines(dups, lambda a: (f"  PR#{a['pr_number']}: "
                                f"{', '.join(a.get('duplicate_entry_ids', []))}"))


def _print_pr_sync_outcome(actions: list, summary: dict) -> None:
    """書き込み後の人間向け報告。**全種別を見てから初めて整合を名乗る。**

    以前はこの判定が `merged == 0 and closed == 0` だけで
    「All beacon PR entries are already aligned with GitHub.」を出しており、
    人の判断待ちの二重登録・判別できない記録が残っていても嘘の整合を宣言して
    いた (独立レビュー PR #793、high)。dry-run 側 (`_print_pr_sync_plan`) は
    全種別を見る形に直したのに、**実際に書き込むこちらの経路が直っていなかった**
    — e-6871 で直した「無言で飛ばして整合と報告する」が、もう一方の消費者で
    生き残っていた形。

    関数に切り出したのは、テストから実挙動を駆動するため (構文木で「種別名が
    関数内に在るか」を見る形では、判定条件を戻しても文字列が残って緑になる —
    反転で実測した)。
    """
    unresolved = [a for a in actions
                  if a.get("action") in ("unreadable", "unmatched", "other_repo",
                                         "duplicate", "blocked_by_duplicate",
                                         "duplicate_human_decided")]
    if summary["merged"] == 0 and summary["closed"] == 0 and not unresolved:
        print("All beacon PR entries are already aligned with GitHub.")
        return
    if summary["merged"] == 0 and summary["closed"] == 0:
        print("状態を動かした記録はありません。残っている論点:")
        _print_pr_sync_plan(actions)
        return
    print(f"PR sync: {summary['merged']} merged, "
          f"{summary['closed']} closed, "
          f"{summary['skipped']} skipped.")
    for a in actions:
        if a.get("action") in ("merge", "close"):
            print(f"  [{a['entry_id']}] PR#{a['pr_number']}: "
                  f"{a['from_status']} → {a['to_status']}")
    if unresolved:
        _print_pr_sync_plan(actions)


def _fetch_gh_pr_list_all() -> tuple[list, str]:
    """ms-61 / e-2005 — query `gh pr list --state all` and return
    ``(rows, error)``; each row has at least `number`, `state`, `url`, `mergedAt`.

    Soft-fails so the caller can degrade gracefully, but keeps the reason
    (e-7599): 「読めなかった」を「0 件だった」に畳まない。
    """
    try:
        rows = gh_port.pr_list_all()
    except Exception as exc:
        return [], " ".join(str(exc).split())[:200] or type(exc).__name__
    return (rows, "") if isinstance(rows, list) else ([], "unexpected output from gh")

def cmd_pr_sync():
    """ms-61 / e-2005 — sync beacon PR entries with GitHub state.

    Walks every PR entry in the project, queries `gh pr list --state all`,
    and for each entry whose GitHub state has advanced past beacon's
    record:
      - GitHub MERGED + beacon not-yet-done → `beacon pr merge`
      - GitHub CLOSED + beacon not-yet-cancelled → `beacon pr close`

    Read-only when `BEACON_DRY_RUN=1` (= prints plan only).
    """
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    dry_run = os.environ.get("BEACON_DRY_RUN", "") == "1"

    gh_prs, fetch_error = _fetch_gh_pr_list_all()
    if not gh_prs:
        msg = (f"Warning: could not fetch GitHub PR list: {fetch_error}" if fetch_error
               else "Warning: GitHub has no PRs for this repository.")
        if json_mode:
            print(json.dumps({"actions": [], "summary": {
                "merged": 0, "closed": 0, "skipped": 0, "errors": []
            }, "warning": msg}, ensure_ascii=False))
        else:
            print(msg, file=sys.stderr)
        return

    data = load_project()
    actions = core.plan_pr_sync(data, gh_prs, fetched_floor=core.pr_fetched_floor(gh_prs))

    # Sort actions so non-skip transitions surface first.
    actions_sorted = sorted(
        actions, key=lambda a: (0 if a.get("action") != "skip" else 1, a.get("pr_number", 0))
    )

    if dry_run:
        if json_mode:
            print(json.dumps({"dry_run": True, "actions": actions_sorted},
                             ensure_ascii=False))
        else:
            _print_pr_sync_plan(actions_sorted)
        return

    summary = core.apply_pr_sync(data, actions_sorted)
    save_project(data)

    if json_mode:
        print(json.dumps({"actions": actions_sorted, "summary": summary},
                         ensure_ascii=False))
    else:
        _print_pr_sync_outcome(actions_sorted, summary)
        if summary["errors"]:
            print(f"  ⚠ {len(summary['errors'])} errors:", file=sys.stderr)
            for err in summary["errors"]:
                print(f"    [{err['entry_id']}] {err['error']}", file=sys.stderr)

def _infer_pr_ms_id(data: dict) -> tuple[str, str]:
    """Infer the most likely target milestone ID for a PR being created.

    Returns (ms_id, reason). ms_id is "" when nothing matched confidently.
    Priority (highest first):
      1. Current branch name matches `ms-<n>` → use it if that MS exists.
      2. Last 5 commit messages contain `ms-<n>` → use it.
      3. Last 5 commit messages contain `(e-<n>)` → look up which MS owns that task.
      4. Exactly one milestone has status == "in_progress" → use it.
      5. Otherwise: return "" and let the caller prompt.

    This is best-effort and read-only. The caller MUST surface the `reason`
    to the user (no silent guessing).
    """
    if not isinstance(data, dict):
        return "", ""

    ms_ids = {m.get("id") for m in data.get("milestones", []) if isinstance(m, dict)}

    # 1) Branch name
    try:
        branch = git_read_port.branch_show_current()
    except Exception:
        branch = ""
    if branch:
        m = re.search(r"ms-(\d+)", branch)
        if m:
            cand = f"ms-{m.group(1)}"
            if cand in ms_ids:
                return cand, f"branch name `{branch}` → {cand}"

    # 2) Recent commit messages for ms-N
    try:
        subjects = git_read_port.log_subjects(5)
    except Exception:
        subjects = []
    for line in subjects:
        m = re.search(r"ms-(\d+)", line)
        if m:
            cand = f"ms-{m.group(1)}"
            if cand in ms_ids:
                return cand, f"recent commit `{line[:60]}` → {cand}"

    # 3) Recent commits for e-N → reverse-lookup owning MS
    for line in subjects:
        m = re.search(r"\be-(\d+)\b", line)
        if m:
            eid = f"e-{m.group(1)}"
            for ms in data.get("milestones", []):
                if not isinstance(ms, dict):
                    continue
                for ent in ms.get("entries", []) or []:
                    if isinstance(ent, dict) and ent.get("id") == eid:
                        return ms.get("id", ""), f"task {eid} in commit `{line[:60]}` → {ms.get('id')}"

    # 4) Single in-progress milestone
    active = [m for m in data.get("milestones", [])
              if isinstance(m, dict) and m.get("status") == "in_progress"]
    if len(active) == 1:
        return active[0].get("id", ""), f"sole active milestone ({active[0].get('id')})"

    return "", ""

def cmd_pr_create():
    """Wrapper for gh pr create that auto-records the PR in beacon."""
    ms_id = os.environ.get("BEACON_MS_ID", "")
    intent = os.environ.get("BEACON_INTENT", "")
    gh_args_json = os.environ.get("BEACON_GH_ARGS_JSON", "")
    gh_args = os.environ.get("BEACON_GH_ARGS", "")

    # e-607: auto-infer ms_id when -m was omitted.
    if not ms_id:
        try:
            _data_for_infer = load_project()
        except Exception:
            _data_for_infer = {}
        inferred, reason = _infer_pr_ms_id(_data_for_infer)
        if inferred:
            ms_id = inferred
            print(f"Beacon: inferred -m {ms_id} ({reason})", file=sys.stderr)
        else:
            # We DO NOT abort — gh pr create can still run, but the PR record
            # will not be linked to any MS. Warn the caller so the user knows.
            print(
                "Beacon: -m was not given and no MS could be inferred from "
                "branch/commits/active state. PR record will be unattached.",
                file=sys.stderr,
            )

    # Run gh pr create and capture the URL from stdout.
    #
    # argv is forwarded as a JSON array (BEACON_GH_ARGS_JSON). This keeps
    # non-ASCII (e.g. Japanese PR titles) intact across the env-var hop:
    # json.loads yields the exact str list the caller built, and
    # subprocess re-encodes it to the child argv without any lossy
    # shell-quote round-trip. The legacy BEACON_GH_ARGS + shlex path is
    # kept only for backward compatibility with older dispatchers and
    # cannot reliably carry non-ASCII (bash `printf %q` emits $'...'
    # quoting that Python shlex does not understand).
    cmd = ["gh", "pr", "create"]
    if gh_args_json:
        try:
            parsed = json.loads(gh_args_json)
        except json.JSONDecodeError as exc:
            print(f"Error: BEACON_GH_ARGS_JSON is invalid JSON: {exc}", file=sys.stderr)
            sys.exit(2)
        if not isinstance(parsed, list) or not all(isinstance(a, str) for a in parsed):
            print("Error: BEACON_GH_ARGS_JSON must be a JSON array of strings", file=sys.stderr)
            sys.exit(2)
        # 案内している書き方は `beacon pr create … -- --title …`。区切りの -- を gh に渡すと、
        # gh は後ろの旗を全部「知らない引数」として断る
        cmd += parsed[1:] if parsed[:1] == ["--"] else parsed
    elif gh_args:
        import shlex
        cmd += shlex.split(gh_args)

    # Handler owns argv construction (input validation above); the port owns
    # the outward execution (ms-142 e-5527, spine §5).
    result = gh_port.run(cmd)
    if result.stdout:
        sys.stdout.write(result.stdout)
    if result.stderr:
        sys.stderr.write(result.stderr)
    if result.returncode != 0:
        sys.exit(result.returncode)

    # Extract PR URL from gh output (last line that looks like a URL)
    pr_url = ""
    for line in reversed(result.stdout.strip().splitlines()):
        line = line.strip()
        if line.startswith("https://github.com/") and "/pull/" in line:
            pr_url = line
            break

    if not pr_url:
        print("Warning: could not detect PR URL from gh output", file=sys.stderr)
        return

    if not intent:
        try:
            intent = input(f"Intent for beacon PR record (or Enter to skip): ").strip()
        except (EOFError, KeyboardInterrupt):
            intent = ""

    gh_info = _fetch_gh_pr_info(pr_url)
    title = gh_info.get("title", "")
    commits = gh_info.get("commits", [])

    date = __import__("datetime").date.today().isoformat()
    data = load_project()
    try:
        eid = core.pr_add(data, ms_id=ms_id, url=pr_url, intent=intent, date=date,
                          title=title, commits=commits,
                          session_id=_resolve_session_id())  # ms-57 / e-1062
    except ValueError as e:
        print(f"Warning: beacon pr record failed: {e}", file=sys.stderr)
        return
    save_project(data)
    print(f"Beacon: PR recorded [{eid}]: {title or pr_url}")
    if commits:
        print(f"  Commits: {len(commits)} linked")
