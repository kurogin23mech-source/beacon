#!/bin/bash
set -uo pipefail

usage() {
  echo "使い方: $0 [iterm2|terminal] [--with-old]" >&2
  echo "  終了コード: 0=証拠になる成功 / 1=実機で失敗を再現 / 2=使い方の誤り / 3=前提不足で未検証" >&2
}

APP_KEY="${1:-iterm2}"
WITH_OLD=0
case "${2:-}" in
  "")          WITH_OLD=0 ;;
  --with-old)  WITH_OLD=1 ;;
  *) echo "不明な引数: ${2}" >&2; usage; exit 2 ;;
esac
if [[ $# -gt 2 ]]; then
  echo "引数が多すぎます (${#} 個)" >&2; usage; exit 2
fi

case "$APP_KEY" in
  iterm2)   APP="iTerm2";   HARNESS="iterm2" ;;
  terminal) APP="Terminal"; HARNESS="apple-terminal" ;;
  *) echo "不明な端末: $APP_KEY" >&2; usage; exit 2 ;;
esac

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

osascript -e "tell application \"System Events\" to return (name of processes) contains \"$APP\"" \
  | grep -q true || { echo "$APP が起動していません。開いてから再実行してください。" >&2; exit 2; }

if [[ "$APP_KEY" == "iterm2" ]]; then
  ENUM='tell application "iTerm2"
set o to ""
repeat with w in windows
repeat with t in tabs of w
repeat with s in sessions of t
set o to o & (id of w as text) & " " & (id of w as text) & " " & (tty of s) & linefeed
end repeat
end repeat
end repeat
return o
end tell'
else
  ENUM='tell application "Terminal"
set o to ""
repeat with w in windows
repeat with t in tabs of w
set o to o & "b" & (bounds of w as text) & " " & (id of w as text) & " " & (tty of t) & linefeed
end repeat
end repeat
return o
end tell'
fi
osascript -e "$ENUM" | sed 's#/dev/##' | tr -d ',' | awk 'NF==3' > "$WORK/pairs.txt"

if [[ ! -s "$WORK/pairs.txt" ]]; then
  echo "$APP の窓を 1 つも列挙できませんでした。窓が開いているか、" >&2
  echo "この版で ENUM (osascript の列挙) が通るかを確認してください。" >&2
  echo "  (試行を 1 度も走らせていないので、失敗の再現とは区別して 2 を返します)" >&2
  exit 2
fi

WINS=($(awk '{print $2}' "$WORK/pairs.txt" | sort -u))
TTYS=($(awk '{print $3}' "$WORK/pairs.txt" | sort -u))
PHYS=$(awk '{print $1}' "$WORK/pairs.txt" | sort -u | wc -l | tr -d ' ')
echo "$APP: 物理ウィンドウ $PHYS 個 / 端末オブジェクト ${#WINS[@]} 個 / tty ${#TTYS[@]} 本"
MULTI=$(awk '{c[$1]++} END{m=0; for (k in c) if (c[k]>m) m=c[k]; print m}' "$WORK/pairs.txt")
echo "  1 物理ウィンドウあたり最大タブ数: $MULTI"
INCONCLUSIVE=0
if (( MULTI < 3 )); then
  echo "  ⚠ タブ 3 枚以上の窓がありません。この状態では失敗条件を踏まないので、" >&2
  echo "    緑になっても「直った」証拠になりません。タブを増やして再実行してください。" >&2
  INCONCLUSIVE=1
fi
if (( PHYS < 3 )); then
  echo "  ⚠ 物理ウィンドウが 3 つ未満です。並び替えの余地が小さいので同じ理由で証拠になりません。" >&2
  INCONCLUSIVE=1
fi

TTY_CSV="$(IFS=,; echo "${TTYS[*]}")"
if ! (cd "$ROOT/viewer" && \
      BEACON_JUMP_SCRIPT_OUT="$WORK" \
      BEACON_JUMP_SCRIPT_TTYS="$TTY_CSV" \
      BEACON_JUMP_SCRIPT_HARNESS="$HARNESS" \
      BEACON_JUMP_SCRIPT_LEGACY=1 \
      go test -count=1 -run TestDumpJumpScriptsForManualVerification . >/dev/null); then
  echo "AppleScript を生成できませんでした (go test 失敗)" >&2
  exit 2
fi

preface() {
  if [[ "$APP_KEY" == "iterm2" ]]; then
    osascript -e "tell application \"iTerm2\" to select (first window whose id is $1)" >/dev/null 2>&1
  else
    osascript -e "tell application \"Terminal\" to set frontmost of (first window whose id is $1) to true" >/dev/null 2>&1
  fi
}
ORIG="${WINS[0]}"

PASS=0; FAIL=0
for front in "${WINS[@]}"; do
  for tty in "${TTYS[@]}"; do
    preface "$front"
    if out=$(osascript "$WORK/jump_$tty.applescript" 2>&1); then
      PASS=$((PASS+1))
    else
      FAIL=$((FAIL+1))
      echo "  FAIL front=$front tty=$tty: $out"
    fi
  done
done
echo "新 (現行) : 成功 $PASS / 失敗 $FAIL  (試行 $((PASS+FAIL)) = 端末オブジェクト ${#WINS[@]} x tty ${#TTYS[@]})"

if (( WITH_OLD )); then
  OP=0; OF=0
  for front in "${WINS[@]}"; do
    for tty in "${TTYS[@]}"; do
      preface "$front"
      if [[ ! -f "$WORK/legacy_$tty.applescript" ]]; then
        echo "旧形式の生成物がありません ($WORK/legacy_$tty.applescript)" >&2
        exit 2
      fi
      if osascript "$WORK/legacy_$tty.applescript" >/dev/null 2>&1; then
        OP=$((OP+1))
      else
        OF=$((OF+1))
      fi
    done
  done
  echo "旧 (修正前): 成功 $OP / 失敗 $OF"
  if (( OF == 0 )); then
    echo "  ⚠ 旧形式が 1 件も落ちていません。測った条件が失敗を踏んでいないので、" >&2
    echo "    新形式の緑は「直った」証拠になりません (事前条件を見直してください)。" >&2
    INCONCLUSIVE=1
  fi
fi

preface "$ORIG"

if (( FAIL > 0 )); then
  exit 1
fi
if (( INCONCLUSIVE )); then
  echo "→ 前提不足のため未検証 (exit 3)。全試行は通ったが、失敗条件を踏めていないので証拠になりません。" >&2
  exit 3
fi
echo "→ 証拠になる成功 (exit 0)。"
