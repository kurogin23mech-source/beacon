#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "[ci-strict-drift-guards] bash↔Python CLI dispatch + help/README parity…"
python3 "$ROOT/scripts/check-cli-help-drift.py" --strict

echo "[ci-strict-drift-guards] server/ ↔ lib/ name collision…"
python3 "$ROOT/scripts/check-server-lib-collision.py" --strict

echo "[ci-strict-drift-guards] INSTALL.md static validation…"
python3 "$ROOT/scripts/check-install-md.py" --strict

echo "[ci-strict-drift-guards] Skill → CLI 境界 (ms-160 e-5981)…"
python3 "$ROOT/scripts/check-skill-cli-boundary.py"

echo "[ci-strict-drift-guards] 宛先確認の規則 ↔ 手順書 (ms-160 e-6349)…"
python3 "$ROOT/scripts/check-dm-consent-alignment.py"

echo "[ci-strict-drift-guards] capability scope invariant (ms-134 e-4721)…"
python3 "$ROOT/scripts/check-capability-scope.py"

echo "[ci-strict-drift-guards] Windows-unsafe pid liveness probes (ms-133 e-6591)…"
python3 "$ROOT/scripts/check-pid-liveness.py" --strict

echo "[ci-strict-drift-guards] 盤に渡す旗が Go 側に実在するか (ms-170 e-7147)…"
python3 "$ROOT/scripts/check-viewer-flag-parity.py"

echo "[ci-strict-drift-guards] 旗 → env の写像が両フロントで揃っているか (ms-160 e-6674)…"
python3 "$ROOT/scripts/check-cli-env-parity.py"

echo "[ci-strict-drift-guards] 命じている Skill が実在するか (ms-185 e-7079)…"
python3 "$ROOT/scripts/check-skill-reference-drift.py" --strict

echo "[ci-strict-drift-guards] 成功表示が書き込みより先に出ていないか (ms-160 e-6688)…"
python3 "$ROOT/scripts/check-print-before-save.py"

echo "[ci-strict-drift-guards] lib/ への道の持ち主が 1 つか (ms-166 e-6728)…"
python3 "$ROOT/scripts/check-lib-path-single-owner.py" --strict

echo "[ci-strict-drift-guards] worktree 判定の箇所が台帳どおりか (ms-166 e-6932)…"
python3 "$ROOT/scripts/check-worktree-probe-census.py" --strict

echo "[ci-strict-drift-guards] 必須と命じた道具が実在するか (ms-180 e-7005)…"
python3 "$ROOT/scripts/check-mandated-tools.py"

echo "[ci-strict-drift-guards] beacon tool のサブコマンド別 flag 一致 (ms-180)…"
python3 "$ROOT/scripts/check-tool-subcommand-flag-parity.py"

echo "[ci-strict-drift-guards] テストが検査対象のリポジトリを書き換えないこと (ms-180)…"
python3 "$ROOT/scripts/check-tests-dont-mutate-repo.py" --quiet

echo "[ci-strict-drift-guards] Skill 名の解析が 1 箇所だけであること (ms-180)…"
python3 "$ROOT/scripts/check-single-skill-parser.py" --quiet

echo "[ci-strict-drift-guards] 動詞 → 内部処理の対応が両フロントで一致するか (ms-181 e-7102)…"
python3 "$ROOT/scripts/check-cli-handler-parity.py" --strict

echo "[ci-strict-drift-guards] 盤の既定と文面が一致しているか (ms-173 e-7265)…"
python3 "$ROOT/scripts/check-idle-default-claims.py" --strict

echo "[ci-strict-drift-guards] Go の doc comment に gofmt 由来の崩れた引用符が無いこと (ms-173)…"
_BAD_QUOTES=$(grep -rln '“\|”' --include='*.go' \
  --exclude-dir='.git' --exclude-dir='.worktrees' --exclude-dir='node_modules' \
  "$ROOT" 2>/dev/null || true)
if [ -n "$_BAD_QUOTES" ]; then
  echo "[go-doc-quotes] NG: Go の doc comment に “ / ” が在ります:" >&2
  echo "$_BAD_QUOTES" | sed 's/^/  /' >&2
  echo "  原因: ``X`` と書くと gofmt が “X“ に変換します (Go 1.19+ の doc comment 正規化)。" >&2
  echo "  直し方: 単一バックチック \`X\` にしてください (gofmt はこの形を変えません)。" >&2
  echo "  履歴の ``X`` に戻しても gofmt が再変換するので、戻すのではなく 1 本にします。" >&2
  exit 1
fi
echo "[go-doc-quotes] OK: 崩れた引用符はありません (この緑は散文の正しさを主張しません — 字形だけを見ています)。"

echo "[ci-strict-drift-guards] レビュー mode の語彙が層をまたいでズレないこと (ms-119 e-4204)…"
python3 "$ROOT/scripts/check-review-mode-vocab.py"

echo "[ci-strict-drift-guards] judge instrument が逐語共有する節がズレないこと (ms-119)…"
python3 "$ROOT/scripts/check-instrument-shared-sections.py"

echo "[ci-strict-drift-guards] コメントと docstring が無いこと (ms-188)…"
python3 "$ROOT/scripts/check-no-comments.py"

echo "[ci-strict-drift-guards] all strict drift guards passed."
