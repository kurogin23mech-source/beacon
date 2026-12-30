#!/usr/bin/env bash
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

verdict() {
    local sum_before="$1" sum_after="$2" before_second_fails="$3"
    if [ "$sum_after" -gt 0 ]; then
        echo "判定: 直っていません (後の側で合計 $sum_after 件失敗)"
        return 1
    fi
    if [ "$before_second_fails" -gt 0 ]; then
        echo "判定: 直ったと言えます"
        echo "      前の側は、後の側が先に周を回して並びを整えた後でも"
        echo "      $before_second_fails 件失敗しました。順序では説明できないので、"
        echo "      中身の違いによるものです。後の側は合計 0 件。"
        return 0
    fi
    if [ "$sum_before" -eq 0 ]; then
        echo "判定: 証拠になりません。前の側も 1 件も失敗していないので、この的では"
        echo "      差が出ません (再現条件を狭めるか、的を増やしてください)"
        return 3
    fi
    echo "判定: 証拠として弱いです。前の側の失敗 $sum_before 件は、すべて先に周を"
    echo "      回ったときのものでした。問い合わせは窓の並びを変えるので、先に回った"
    echo "      側は不利になります —— この差は順序で説明できてしまいます。"
    echo "      PAIRS を増やして測り直してください"
    return 3
}

if [ "${1:-}" = "--verdict" ]; then
    if [ "$#" -ne 4 ]; then
        echo "usage: $0 --verdict <前の失敗> <後の失敗> <後から回った前の失敗>" >&2
        exit 2
    fi
    verdict "$2" "$3" "$4"
    exit $?
fi

BEFORE="${1:-}"
AFTER="${2:-$ROOT/viewer/dist/beacon-view-darwin-arm64}"

if [ -z "$BEFORE" ]; then
    cat <<'USAGE'
盤の修正を、動いている盤そのものに問い合わせて確かめる。
直す前と後の実行ファイルを別の口で同時に立て、同じ的に同じ要求を投げて比べる。

使い方:
  scripts/verify-on-running-board.sh <古い実行ファイル> [新しい実行ファイル]

  例 (取り込み前の実行ファイルを控えておいて比べる):
    git stash && ./viewer/build.sh darwin && cp viewer/dist/beacon-view-darwin-arm64 /tmp/before
    git stash pop && ./viewer/build.sh darwin
    scripts/verify-on-running-board.sh /tmp/before

新しい側を省略すると viewer/dist/ の現物を使う。

判定:
  前で失敗が在り、後で全て成功 → 直ったと言える
  前後とも全て成功 → この的では差が出ない (再現条件を狭めるか的を増やす)
  後に失敗が在る → 直っていない
USAGE
    exit 2
fi
for bin in "$BEFORE" "$AFTER"; do
    if [ ! -x "$bin" ]; then
        echo "Error: 実行できません: $bin" >&2
        exit 2
    fi
done

PORT_BEFORE="${PORT_BEFORE:-7891}"
PORT_AFTER="${PORT_AFTER:-7892}"
TMP="$(mktemp -d)"
PIDS=()

cleanup() {
    for p in "${PIDS[@]:-}"; do
        [ -n "$p" ] && kill -TERM "$p" 2>/dev/null
    done
}
trap cleanup EXIT

start_board() {
    local bin="$1" port="$2" log="$3"
    if curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$port/api/state"; then
        echo "Error: 口 $port は既に誰かが使っています。別物を測ってしまうので" >&2
        echo "       止めます。PORT_BEFORE / PORT_AFTER で空いている口を指定するか、" >&2
        echo "       その盤を終了してください" >&2
        return 1
    fi
    "$bin" --path "$ROOT" --port "$port" --host 127.0.0.1 --no-open \
        --no-reuse --idle-timeout 0 >"$log" 2>&1 &
    local child="$!"
    PIDS+=("$child")
    local actual=""
    for _ in $(seq 1 40); do
        actual="$(sed -n 's/^盤を開きました: *http:\/\/[^:]*:\([0-9]*\)\/.*/\1/p' \
            "$log" | head -1)"
        if [ -n "$actual" ]; then
            break
        fi
        if ! kill -0 "$child" 2>/dev/null; then
            echo "Error: $bin が起動せずに終了しました (log: $log)" >&2
            sed -n '1,5p' "$log" >&2
            return 1
        fi
        sleep 0.25
    done
    if [ -z "$actual" ]; then
        echo "Error: $bin が住所を名乗りませんでした (log: $log)" >&2
        sed -n '1,5p' "$log" >&2
        return 1
    fi
    if [ "$actual" != "$port" ]; then
        echo "注意: $bin は頼んだ口 $port ではなく $actual を使いました" >&2
    fi
    if ! curl -s -o /dev/null --max-time 5 "http://127.0.0.1:$actual/api/state"; then
        echo "Error: $bin が $actual で応えません (log: $log)" >&2
        return 1
    fi
    echo "$actual"
}

echo "前の実行ファイル: $BEFORE"
echo "後の実行ファイル: $AFTER"
echo
PORT_BEFORE="$(start_board "$BEFORE" "$PORT_BEFORE" "$TMP/before.log")" || exit 1
PORT_AFTER="$(start_board "$AFTER" "$PORT_AFTER" "$TMP/after.log")" || exit 1
echo "前の盤: 口 $PORT_BEFORE / 後の盤: 口 $PORT_AFTER"

targets() {
    curl -s --max-time 5 "http://127.0.0.1:$PORT_AFTER/api/sessions" | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(0)
rows = d if isinstance(d, list) else (d.get("sessions") or [])
for r in rows:
    pid, harness = r.get("pid"), r.get("harness") or ""
    if pid and harness:
        print(pid, harness)
'
}

TARGETS=()
while IFS= read -r _line; do
    [ -n "$_line" ] && TARGETS+=("$_line")
done < <(targets)
if [ "${#TARGETS[@]:-0}" -eq 0 ]; then
    echo "的が 0 件でした。端末のセッションが見えていないと前後の差は測れません。" >&2
    echo "  (盤を立てた端末で走らせてください)" >&2
    exit 2
fi

probe() {
    local port="$1" pid="$2" harness="$3"
    curl -s -o /dev/null -w "%{http_code}" --max-time 10 \
        -X POST -H 'Content-Type: application/json' \
        -d "{\"pid\":$pid,\"harness\":\"$harness\"}" \
        "http://127.0.0.1:$port/api/jump"
}

PAIRS="${PAIRS:-2}"

sweep() {
    local port="$1" fails=0 row pid harness rc
    for row in "${TARGETS[@]:-}"; do
        [ -n "$row" ] || continue
        pid="${row%% *}"
        harness="${row#* }"
        rc="$(probe "$port" "$pid" "$harness")"
        [ "$rc" = "200" ] || fails=$((fails + 1))
    done
    echo "$fails"
}

total_targets="${#TARGETS[@]}"
before_second_fails=0
after_second_fails=0
sum_before=0
sum_after=0
printf '%-6s %-10s %-14s %-14s\n' "組" "先に回る" "前(失敗/的)" "後(失敗/的)"
k=1
while [ "$k" -le "$PAIRS" ]; do
    if [ $((k % 2)) -eq 1 ]; then
        fb="$(sweep "$PORT_BEFORE")"
        fa="$(sweep "$PORT_AFTER")"
        after_second_fails=$((after_second_fails + fa))
        first="前"
    else
        fa="$(sweep "$PORT_AFTER")"
        fb="$(sweep "$PORT_BEFORE")"
        before_second_fails=$((before_second_fails + fb))
        first="後"
    fi
    sum_before=$((sum_before + fb))
    sum_after=$((sum_after + fa))
    printf '%-6s %-10s %-14s %-14s\n' "$k" "$first" \
        "$fb/$total_targets" "$fa/$total_targets"
    k=$((k + 1))
done

echo
echo "的 $total_targets 件 × $PAIRS 組 (= 片側 $((PAIRS * total_targets)) 試行)"
echo "前: 合計 $sum_before 件失敗 (後から回ったとき $before_second_fails 件)"
echo "後: 合計 $sum_after 件失敗 (後から回ったとき $after_second_fails 件)"
echo
verdict "$sum_before" "$sum_after" "$before_second_fails"
exit $?
