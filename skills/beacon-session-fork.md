---
name: beacon-session-fork
description: 別 bclaude セッションを別 worktree で 1 コマンドで立ち上げる Skill。git worktree add + .beacon/cloud.json コピー + beacon channel install + .beacon/fork.json 書き込みを裏で代行し、Mac (Terminal.app / iTerm2) では新ターミナルで bclaude を自動起動する。クラウドの Claude Code では、worktree の代わりに別のクラウドセッションを立てる。難しい MS を人間 + AI で対話的に並列実装するときの足場。
version: 0.1.0
triggers:
  - /beacon-session-fork
  - /beacon-fork
  - セッションを fork
  - 別セッションを立てる
  - 並列セッション
  - fork session
  - parallel session
---

# Beacon Session Fork

> 別 bclaude セッションを **1 アクションで** 別 worktree で立ち上げる Skill。難しいマイルストーン (= MS、Beacon が進捗を測る単位) を **人間と AI が対話的に並列実装** したいときの足場。
>
> サブエージェント dispatch (= /beacon-dispatch) は起動時の指示で全部決まり、進行中の軌道修正ができない (対話帯域ゼロ)。「動かしながら詰める」必要のある難しい MS では人間との対話帯域が必須なので、**別 bclaude セッションを別 worktree で立てる** ほうが筋がいい。ただし、worktree 作成 + cloud.json コピー + channel install + 新ターミナル bclaude の 4 手順をユーザーに踏ませるのは CORE 原則 `ux-principle-no-terminal` (= ユーザーをターミナル作業に戻さない) に反する。本 Skill が前 3 手順を裏で代行し、Mac では新ターミナル起動も自動化する。

## 文章の書き方 (Beacon 全体の哲学)

Beacon に書き込む全ての文章 (task / マイルストーン / Operation / コミット / PR / レビュー / ドキュメント / ノート / セッションログ / リリース / デプロイ) は、**非開発者を含む読み手** が読めるように書く。これは Skill ごとの方針ではなく Beacon プロジェクト全体の哲学。詳細は CORE doc `entry-writing-principle` (doc_id `F3ZkqT0pKS6JpR8dn70n`) 参照。

## 前提条件チェック

Bash ツールで実行:
```bash
beacon-find-root >/dev/null && echo "OK" || echo "NO_BEACON"
```

- `NO_BEACON` → 「Beacon プロジェクトのルートで実行してください」と返して終了

## Step 0: 引数の確定

ユーザーが `/beacon-session-fork ms-XX` のように引数で MS を指定したらそれを使う。
省略された場合、`beacon status --json` を呼んで in_progress な MS 一覧を提示し、どれに対して fork したいかを尋ねる。

確定した値を `$TARGET_MS` として保持。

続けて、いまのセッションがクラウドの Claude Code (claude.ai/code の使い捨てコンテナ) で動いているかを確かめる:
```bash
[ "$CLAUDE_CODE_REMOTE" = "true" ] && echo "CLOUD" || echo "LOCAL"
```

- `LOCAL` → Step 1 へ
- `CLOUD` → **Step 1〜3 は行わず「クラウドでの fork」へ**。コンテナの中に worktree を作っても、ユーザーがそこで `bclaude` を開く端末が無く、コンテナが片付くと worktree ごと消える

## Step 1: CLI helper を呼ぶ (= 中核処理)

Bash ツールで実行:
```bash
beacon session fork "$TARGET_MS" --json
```

stdout に JSON が返る:
```json
{
  "worktree_path": "/Users/.../.worktrees/ms-XX-fork-<short-uuid>",
  "branch": "ms-XX-fork-<short-uuid>",
  "fork_record": {
    "parent_session_id": "...",
    "parent_branch": "...",
    "target_ms_id": "...",
    "target_ms_title": "...",
    "child_branch": "...",
    "channel_install": {"ok": true | false, "stderr": "..."}
  }
}
```

エラー時 (exit != 0):
- `Error: milestone not found: ...` → 提示して終了
- `git worktree add failed` → 提示して終了 (= 既に worktree 名が衝突している等)
- `channel_install.ok == false` → 続行はする (= 後で再実行できる)、ユーザーに通知

成功した `worktree_path` と `branch` を控えておく。

## Step 2: 新ターミナル自動起動 (Mac、ベスト努力)

`uname` が `Darwin` の場合のみ自動起動を試す。それ以外 (Linux / Win) は Step 3 のテキスト案内に直行する。

### Step 2a: 起動先ターミナルの決定

優先順位 (= **落ちる端末を自分から選ばない**):

1. **iTerm2** が導入済みなら iTerm2。前面にあるかどうかに依らず優先する。
2. iTerm2 が無ければ **Terminal.app** (macOS に必ず在るフォールバック)。この場合は
   下記の既知の問題を 1 行添えて user に伝える。

Terminal.app は Claude Code の出力でヒープ破壊を起こして落ちるため、2026-10-27 に
既定から外した。**前面にあるからという理由で Terminal.app を選んではならない** —
開いた瞬間から落ちる端末で作業を始めることになる。以前は「前面なら Terminal.app」
という分岐が残っており、危険だと書きながらその経路が生きていた (PR#821 独立 AX
レビュー)。iTerm2 が無い環境では Terminal.app しか無いので、フォールバックは残す。

導入確認は Bash ツールで実行し、**stdout が空かどうかで判定する**:
```bash
osascript -e 'id of app "iTerm"' 2>/dev/null
```

bundle id (`com.googlecode.iterm2`) が返れば導入済み。未導入なら stdout は空で終了
コードが 1 になる (2026-10-29 実測)。終了コードをパイプの先で読むと潰れるので、
判定は stdout の中身で行う。

### Step 2b: osascript で新ターミナルを開いて bclaude を起動

**iTerm2** の場合:
```bash
osascript <<'EOF'
tell application "iTerm"
  create window with default profile
  tell current session of current window
    write text "cd '<worktree_path>' && bclaude"
  end tell
end tell
EOF
```

**Terminal.app** の場合 (= iTerm2 が未導入のフォールバックのときだけ):
```bash
osascript <<'EOF'
tell application "Terminal"
  do script "cd '<worktree_path>' && bclaude"
  activate
end tell
EOF
```

`<worktree_path>` は Step 1 で得た worktree_path で置換する。シングルクォートで囲むのは path に空白が入っても安全にするため。

失敗時 (exit != 0、権限拒否 / 該当アプリ不在等) は Step 3 のテキスト案内にフォールバックする。**起動失敗は致命的ではない** — ユーザーは手動で 1 行コピペすれば済む。

## Step 3: 結果報告 (両モード共通)

```
✓ ms-XX のフォークを作りました

  worktree:   /Users/.../.worktrees/ms-XX-fork-<short>
  branch:     ms-XX-fork-<short>
  target MS:  ms-XX <title>

[Mac で自動起動成功時]
新しいターミナルで bclaude が立ち上がります。
そちらで対話的に作業を進めてください。

[自動起動失敗時 / Mac 以外]
新しいターミナルを開いて以下を 1 行実行してください:

  cd "/Users/.../.worktrees/ms-XX-fork-<short>" && bclaude

[channel install 失敗時]
⚠ beacon channel install が失敗しました (DM 受信ができない可能性)。
  fork 先で `beacon channel install` を手で 1 回叩いてください。
```

## クラウドでの fork (Step 0 が `CLOUD` のとき)

worktree と新ターミナルの代わりに、**別のクラウドセッション** を 1 つ立てる。子セッションは独立したコンテナとブランチを持ち、ユーザーは Claude アプリのセッション一覧から開いて対話できる。

### Step C1: 親の状態を確かめる

対象リポジトリの中で実行:
```bash
git remote get-url origin
git rev-parse --abbrev-ref HEAD
git status --short
git log --oneline HEAD --not --remotes=origin | head
cat "$(beacon-find-root)/.beacon/cloud.json"
python3 -c 'import secrets; print(secrets.token_hex(3))'
```

- 子は GitHub から clone するので、**未コミットの変更と未 push のコミットは子に渡らない**。残っていれば、それをユーザーに伝える。子に必要なものなら、push してから進める
- `cloud.json` の `project_id` を控える。Beacon のルートに `cloud.json` が無い (ローカルだけのプロジェクト) なら、子から同じ記録を読めないので、理由を伝えて中止する
- 最後の値を使い、子のブランチ名を `<ms-id>-fork-<6 桁>` にする

### Step C2: 子セッションを作る

Claude Code のクラウド用ツール `create_session` (MCP サーバー `claude-code-remote`) を呼ぶ。見当たらなければツール検索で探し、それでも無ければ「この環境からは子セッションを作れない」と伝えて中止する (worktree で代用しない)。

| 引数 | 値 |
|---|---|
| `source_url` | origin の URL (`https://github.com/<owner>/<repo>`) |
| `source_revision` | 既定ブランチから始めるなら省略。親のブランチの続きなら、push 済みの親ブランチ名 |
| `outcome_branch` | Step C1 で決めた子のブランチ名 |
| `title` | `fork: <ms-id> <MS のタイトルの要約>` |
| `tags` | `["beacon-fork", "<ms-id>"]` |
| `prompt` | 下の雛形 |

`environment_id` と `permission_mode` は省略する (親と同じものを引き継ぐ)。

**ログイン情報 (トークン・`credentials.json` の中身) を `prompt` に書かない。** 会話の記録に残る。

`prompt` の雛形 (`<...>` を埋める。fork.json の値は JSON として正しく書く):

````
あなたは /beacon-session-fork でクラウドに立てられた子セッションです。
対象: <ms-id> <MS のタイトル>
取り組むこと: <ユーザーが具体的な指示を出していればそのまま。無ければ「/beacon-session-start の提案をユーザーと相談して決める」>
作業ブランチ: <子のブランチ名>

作業の前に、リポジトリの中で次を順に行ってください。

1. `git switch <子のブランチ名> 2>/dev/null || git switch -c <子のブランチ名>`
   続けて `command -v beacon` を実行する。無ければ、この環境に Beacon が入っていないことを
   ユーザーに伝えて止まる (別の方法で入れたり、記録なしで作業を始めたりしない)
2. `beacon auth status` を実行する。「Not logged in」なら、ログインの承認が要ることを伝え、
   ユーザーの返事を待つ (コードは 5 分で切れるので、会話を開いてもらってから発行する)。
   返事が来たら `PYTHONUNBUFFERED=1 beacon auth login` をバックグラウンドで実行し、
   出力の URL とコードを見せて承認してもらう。期限が切れたら、もう一度実行して新しい
   コードを出す。承認されるまで先に進まない
3. `beacon cloud join <project_id>`
4. `.beacon/fork.json` を次の内容で書く
   {"parent_cloud_session_id": "<親のクラウドセッション id>", "parent_branch": "<親のブランチ>",
    "target_ms_id": "<ms-id>", "target_ms_title": "<MS のタイトル>",
    "child_branch": "<子のブランチ名>", "created_at": "<UTC の ISO8601>"}
5. /beacon-session-start を実行し、その結果をユーザーに見せてから作業を始める

コンテナは使い捨てです。残したい変更は、コミットして <子のブランチ名> に push してください。
````

親のクラウドセッション id は、`get_session` を引数なしで呼ぶと返る `id` (`session_...`)。

### Step C3: 結果報告

```
✓ ms-XX のフォークをクラウドに作りました

  セッション: fork: ms-XX <title>  (https://claude.ai/code/<子の session id>)
  branch:     ms-XX-fork-<short>
  target MS:  ms-XX <title>

Claude アプリでこのセッションを開いて、返事をしてください。
Beacon へのログインの承認を求められます (コードの期限は 5 分)。
```

- 作成に失敗したら、返ってきた理由をそのまま伝えて終える
- 子の一覧の見方は `/beacon-session-merge-back` の「クラウドの fork を片付けるとき」にある。`beacon session fork list` は worktree だけを数えるので、クラウドの子は出ない

## 制約

- fork の経路は 2 つある。**ローカル** は CLI (`beacon session fork`) が中核で、**クラウド** は子セッションを作るツールを AI しか呼べないため、この Skill の手順が中核。ブランチ名の規則と `.beacon/fork.json` の項目 (CLI 側は `lib/session.py` の `fork_workspace`) を変えるときは、両方を直す
- ローカルの経路では、この Skill は `beacon session fork <ms-id>` (= ms-67 / e-1549) を呼ぶ薄い層。中核の worktree 設定はすべて CLI helper 側にあり、本 Skill は引数捌き + Mac 自動起動 + 結果報告だけを担う。CORE doc `architecture-tool-skill-separation` (= Tool/Skill 層と CLI/API 層の分離原則) と整合
- 自動起動はベスト努力。失敗は致命的ではなく、テキスト案内にフォールバックする
- 同時に複数 fork するのは禁止しない (= ユーザー判断)。ローカルの並走数は `beacon session fork list` (= 別タスク e-1553) で参照
- fork 先の cleanup (= 作業終了後の worktree 削除) は別 Skill `/beacon-session-merge-back` (= 別タスク e-1552) に任せる。本 Skill は fork のみを担当

## 関連

- `/beacon-session-merge-back` — fork 先の cleanup (PR merge 後の worktree 削除 + branch 削除)
- `/beacon-session-start` — fork 先で bclaude が起動した時、自動で発火して親情報を表示する (= 別タスク e-1551 で `.beacon/fork.json` を読む改修を入れる)
- `/beacon-dispatch` — サブエージェントを並列起動する Skill。本 Skill とは責務分担: 単純で軌道修正不要な MS は dispatch、難しい MS は本 Skill で別 bclaude を立てて人間が対話制御する
