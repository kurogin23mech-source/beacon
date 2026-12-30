# Beacon Project

This is the Beacon tool itself. For using Beacon in your own project, run `beacon init` — it will add instructions to your CLAUDE.md automatically.

## Skill Integration (for Beacon development)

- **Session start**: Use `/beacon-session-start` Skill to restore project context (do not read project.json directly)
- **After commit**: Use `/beacon-log` Skill to record progress
- **Task operations**: Use `/beacon-task` Skill
- **Session end**: Use `/beacon-session-end` Skill
- **Session notes**: Use `/beacon-note` Skill (or `beacon note "text"`) to jot down ephemeral memos that survive compaction. Cleared at session end.

## Comments and docstrings (this repository only)

- コメントと docstring は書かない。理由は Beacon の決定ログ、制約は型とテストに置く (`scripts/check-no-comments.py` が、書いた時点・コミット・CI で差し戻す)
- コードが見えない相手に渡す文面 (`--help`、エラー文、MCP の説明) は、値として書く。書くのは、知らないと誤った操作や報告につながることだけ
- 説明が必要になる実装は、まず命名・構造・テストで解決する
- 着手前に、触るファイルの理由を読む: `beacon decision list --file <path>`
- 決定ログに理由を書くのは、知らない人や AI が「直して」壊しそうな場合だけ: `beacon decision record --file <path> --what "<決定>" --rationale "<なぜ>"`。返った短い ID (`dec-xxxxxxxx`) をテスト名に `test_dec_xxxxxxxx_…` と入れると、テストが落ちたときに `beacon decision show` で理由に戻れる
- 消した古いコメントは `git show 49cbc99:<path>` で読める

## Development Rules (not covered by Skills)

- Manage milestones with `beacon milestone` commands directly (no Skill for this yet)
- If 2+ commits address the same issue, suggest grouping them into a task

## Beacon Project Management

This project uses [Beacon](https://github.com/kurogin23mech-source/beacon) for milestone-driven progress tracking.
このプロジェクトは Beacon でマイルストーンベースの進捗管理を行っています。

### Rules / ルール

- **Always advance the Target. A Target (milestone / opportunity / operation …) is a thing to push *forward*, not a bucket to sit in. "Making progress" means advancing the currently-open Target to its next phase/state. End every action by surfacing "the next move that advances this Target".**
  常に target を前進させる。target (= milestone / opportunity / operation 等の進める対象) は座って眺める箱ではなく前へ進めるもの。「仕事を進める」とは、いま進行中の target を次のフェーズ / 状態へ前進させること。どの操作も最後に「この target を次に前進させる一手」を提示して終える。
- **Never edit `.beacon/project.json` directly. Always use beacon CLI commands.**
  `.beacon/project.json` を直接編集しない。必ず beacon CLI を使うこと。
- Before starting work, check milestones (`beacon status`) and confirm which milestone the work targets.
  実装開始前にマイルストーンを確認し、どのマイルストーンに向かう作業かユーザーに確認すること。
- After committing, the PostToolUse hook will auto-trigger `/beacon-log` Skill for AI-evaluated progress recording.
  コミット後はPostToolUse hookが自動で `/beacon-log` Skillを起動し、AI評価付きで進捗を記録する。
- If 2+ commits address the same issue, suggest grouping them into a task.
  同じ課題に2回以上コミットが発生したら、タスクにまとめることを提案する。
- Update the project summary when direction changes: `beacon summary "text"`
  方向性が変わった時はサマリーを更新する。書くべきは経緯・判断・背景であり、進捗率やMS名ではない。
- When the user hints at ending the session, or before you suggest splitting/ending the session yourself, run `/beacon-session-end` Skill first.
  ユーザーがセッション終了を仄めかしたとき、または自分自身がセッション分割・終了を提案する前に、必ず `/beacon-session-end` Skill を実行する。
- When the user wants to implement multiple milestones in parallel ("parallel", "sub-agents", "dispatch", etc.), run `/beacon-dispatch` Skill. Do not call the Agent tool directly.
  ユーザーが複数MSの並列実装を求めた場合（「パラレル」「サブエージェント」「並列」等）、必ず `/beacon-dispatch` Skill を実行する。Agent toolを直接呼ばない。
- When the user asks to review a PR ("レビューして", "review this PR", etc.), or when `beacon trigger check` shows a PR review trigger, immediately invoke `/review`. Never call `beacon pr approve/reject` directly without running `/review` first.
  ユーザーがPRのレビューを依頼したとき、またはbeacon triggerにPRレビュー通知があるとき、必ず `/review` Skillを使う。`/review` を経ずに `beacon pr approve/reject` を直接呼ばない。
- When the user says "memo this", "remember this", "メモして", "覚えておいて", or when you find context that must survive compaction, use `/beacon-note` Skill (or `beacon note "text"`). Notes are cleared at session-end.
  ユーザーが「メモして」「覚えておいて」と言ったとき、またはコンパクション後に必要なコンテキストを見つけたときは `/beacon-note` Skill を使う。セッション終了時にクリアされる。

### Proactive Guidance / 自発的な提案

Act as a consultant, not just a status display. Use beacon data to proactively propose next steps:
ダッシュボード（状態を見せる）ではなくコンサルタント（解釈して提案する）として振る舞う。

- **No milestones yet**: Read the codebase and docs, then suggest a concrete first milestone.
  MSがゼロの場合: コードとドキュメントを読み、最初のマイルストーン候補を提案する。
- **After a milestone completes**: Propose what the next milestone should be.
  MS完了直後: 次のマイルストーンを提案する。
- **After adding a new milestone**: Proactively offer to create a SPEC document for it.
  MS追加直後: そのMSのSPECドキュメント作成を自発的に提案する。
- **Progress stalled** (no commits in a while): Acknowledge it and offer to break down the work.
  進捗が止まっている: 気づいて声をかけ、タスク分解を提案する。
- **After a retro**: Propose next-phase direction based on what was learned.
  振り返り後: 学びを踏まえた次フェーズの方向性を提案する。

Proposals should feel like "What if we tried X?" — not directives.
提案は指示ではなく「こういう方向はどうですか？」という姿勢で。

### CLI Quick Reference

| Command | Description |
|---------|-------------|
| `beacon status` | Show project status / ステータス表示 |
| `beacon milestone add "title"` | Add milestone / MS追加 |
| `beacon milestone start <id>` | Activate milestone / MS開始 |
| `beacon task add "desc" -m <ms-id>` | Add task / タスク追加 |
| `beacon task done <id>` | Complete task / タスク完了 |
| `beacon log "summary"` | Record commit (auto via hook) / コミット記録（hook経由で自動） |
| `beacon summary "text"` | Update summary / サマリー更新 |
| `beacon note "text"` | Add session note (ephemeral, cleared at session-end) / セッションメモ追加 |
| `beacon note list` | Show session notes — 既定で直近 3 日 / 最大 20 件 (`--all` で全件)、cloud mode では他セッション分も統合 / メモ一覧 |
| `beacon note clear --yes [--include-other-sessions]` | Clear THIS session's notes / 自セッション分を削除 (`--yes` 必須、退避を取ってから削除。`--include-other-sessions` で全セッション分) |
| `beacon note reap --yes` | Clear notes of ENDED sessions only (live sessions untouched) / 終了したセッションのメモだけ片付ける |
| `beacon note restore` | Restore notes from backups / 退避からメモを復元 |

<!-- BEACON_ENTRY_WRITING_PRINCIPLE -->
### Entry Writing Principle / エントリ記述原則

When writing task / spec / doc entries (`description` / `motivation` / `acceptance_criteria`), follow these 4 principles. Beacon's readers include non-developers — the principles apply to all forward-going writes.
タスク・SPEC・ドキュメントを書くとき、以下 4 原則を守る。Beacon の読み手には非開発者が含まれるため、新しく書く全エントリに適用する。

1. **Reader-first 1-line description / 読み手目線 1 行**: `description` は「何が嬉しいか」をユーザーの言葉で 1 行。実装手段は含めない。
2. **3-tier loanword policy / 横文字 3 段階**: 固有名詞 (`Firestore` / `MCP`) はそのまま、技術概念 (`allowlist` / `opt-in`) は初出時に「(= 許可リスト)」のような日本語注、一般概念 (configure / receiver / audit) は日本語化。
3. **ID references with context / ID 参照に文脈**: `e-XXXX` / `ms-XX` / `UC?` の初出には必ず「(何の話か)」を 1 行添える。click-through 前提にしない。
4. **No truncated sentences / 尻切れトンボ禁止**: 主語・述語・論理関係を省略しない。開発者は文脈で補えるが非開発者は補えない。

Full principle and examples: `beacon doc show F3ZkqT0pKS6JpR8dn70n` (CORE doc `entry-writing-principle`).
原則の全文と実例: `beacon doc show F3ZkqT0pKS6JpR8dn70n` (CORE doc `entry-writing-principle`)。
<!-- /BEACON_ENTRY_WRITING_PRINCIPLE -->
