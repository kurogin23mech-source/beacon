# Changelog

All notable changes to Beacon are documented here. See [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) for format.

## [v0.67.0] - 2026-12-30

- Merge pull request #867 from kurogin23mech-source/ms-188-fork-37aaac
- fix(ms-188): 理由の記録とコメントの検査が、できていないのに成功と見えるのを直す (PR #867 の独立レビュー)
- fix(ms-188): 消した docstring やコメントを読むよう案内していた文面を直す (e-7633)
- test(ms-188): コメントを当て先や目印にしていた試験と反転ハーネスを、コードを見る形に直す (e-7633)
- feat(ms-188): コメントと docstring が増えたら、書いた時点・コミット・CI で差し戻す (e-7632)
- refactor(ms-188): コードからコメントと docstring を消す (e-7633)
- refactor(ms-188): コメントと docstring を消しても動くように、文面を値に移し、コメントだけを見るテストを外す (e-7633)
- feat(ms-188): コードから分からない理由を、ファイルや短い ID から決定ログでたどれるようにする (e-7631)
- Merge pull request #866 from kurogin23mech-source/ms-188-fork-37aaac
- fix(ms-188): review done が、記録済み・指摘なし・指摘不明・壊れた JSON を取り違えて伝えないようにする (PR #866 の 2 回目のレビュー)
- fix(ms-188): 2 回目以降のレビューに渡す差分が、PR 全体の差分より大きくならないようにする
- fix(ms-188): 直していない指摘が、次の回のレビューに渡らずに消えるのを防ぐ (PR #866 の独立レビュー)
- feat(ms-188): 2 回目以降の独立レビューを、前回の指摘と直した箇所だけに絞る (e-7624)
- Merge pull request #865 from kurogin23mech-source/ms-188-fork-37aaac
- feat(ms-188): 独立レビューの指摘を、放置すると実害が出るものだけに絞る (e-7619)
- Merge pull request #864 from kurogin23mech-source/claude/practical-edison-dkalea
- fix(ms-67): クラウドから PR を出して取り込むときに、本文や省略の理由が黙って失われないようにする (e-7612)
- Merge pull request #863 from kurogin23mech-source/claude/practical-edison-dkalea
- test(ms-67): PR の base と head の読み取りを gh_port に移したのに合わせて、テストの差し替え先を直す
- fix(ms-67): 人の合図が無い省略や、前の版への省略では、GitHub の関門を緑にしない (PR #863 の独立レビュー)
- feat(ms-67): クラウドの Claude Code から、PR を出して取り込むまでを終えられるようにする (e-7606)
- Merge pull request #862 from kurogin23mech-source/ms-67-fork-087846
- fix(ms-67): セッション開始時の確認と、案内する beacon のコマンドが、同じリポジトリを見るようにする (e-7599)
- fix(ms-67): 照合できていない PR の記録を、整合や「見落としは無い」に含めないようにする (e-7599)
- fix(ms-67): 独立レビューの指摘を反映し、確かめていない PR を「見落としは無い」と扱わないようにする (e-7599)
- fix(ms-67): クラウドで作業を始めたときも、PR と Issue の見落としに気づけるようにする (e-7599)
- Merge pull request #861 from kurogin23mech-source/claude/practical-edison-dkalea
- test(ms-119): main で失敗し続けている 6 件のテストに、人間が端末から操作した状態を用意する
- fix(ms-67): 独立レビュー (AX・保守性) の指摘を反映し、クラウドの fork の始め方と片付け方の抜けを塞ぐ
- fix(ms-67): Linux とクラウドで、Beacon の Skill が見つからない・すぐ終了するのを直す
- fix(ms-67): beacon auth login が、承認を待っている途中の 60 秒で打ち切られるのを直す
- feat(ms-67): クラウドの Claude Code でも、別セッションに分けて並列で作業できるようにする
- Merge pull request #860 from kurogin23mech-source/fix/gate-without-graphql
- fix: gh pr merge の断りも見分けて REST に替える (PR #860、本物で試して見つけた)
- fix: 取り込める状態かを聞けなかっただけのときに、試験や承認が足りないと言わない (PR #860 のレビュー 3 周目)
- fix: REST での取り込みが、必須の試験や承認を飛び越えないようにする (PR #860 のレビュー 2 周目)
- fix: 取り込みを gh の口の専用の頼みにし、GraphQL 以外の 403 を言い換えない (PR #860 のレビュー)
- fix: GraphQL を通さない環境でも、レビューの関門が PR の版を確かめて取り込めるようにする
- Merge pull request #856 from kurogin23mech-source/ms-119-approval-provenance
- Merge pull request #855 from kurogin23mech-source/ms-119-pr-merge-real
- Merge pull request #853 from kurogin23mech-source/ms-119-review-skip-ci-gate
- Merge pull request #851 from kurogin23mech-source/ms-119-intra-range-moves
- Merge pull request #850 from kurogin23mech-source/ms-119-review-guard-receiver
- Merge pull request #852 from kurogin23mech-source/ms-119-issued-marks-own-first
- Merge pull request #849 from kurogin23mech-source/ms-119-fork-d04e46
- Merge pull request #854 from kurogin23mech-source/ms-119-review-reporting-floor
- fix(ms-119): 独立レビュー 3 周目 — 見出しと本文の矛盾 / 畳まない理由の未記載 / 増やした欄を守る試験の欠落 (e-7554)
- fix(ms-119): 独立レビュー 2 周目 — 4 値目の基準が未定義 / 規則を原典と手順書に二重に書いていた (e-7554)
- fix(ms-119): 人間の申告の材料に AI 実行環境の目印を足し、レビュー採否にも同じ判定を通す (PR #856 独立レビュー)
- fix(ms-119): 人間の申告だけで通った承認・免除・完了を、人間の判断と同形で記録しない (e-7442)
- fix(ms-119): pr merge を関門が判定した版に固定し、リポジトリ不明では取り込まず、task done の PR 経路も GitHub で確かめる (PR #855 独立レビュー)
- fix(ms-119): 独立レビュー 2 体の指摘 — 必須に格上げした保存コマンドが壊れていた / 欄名を 2 箇所に書いていた (e-7554)
- fix(ms-119): beacon pr merge が GitHub で実際に取り込み、MERGED を確かめてから記録する (e-7463)
- test(ms-119): 記録のみの気づきが「直す候補」として数えられないことを固定する (e-7554)
- fix(ms-119): AI の免除と何も免除しない skip では GitHub の必須チェックを緑にしない (PR #853 独立 AX)
- fix(ms-119): レビューが動作に影響しない指摘で作業を止めるのをやめる — 報告の出口を 2 本に割る (e-7554)
- fix(ms-119): review skip でも GitHub の必須チェック (beacon-review-gate) を進め、印の説明で免除と実施を分ける (e-7462)
- fix(ms-119): 作業フォルダごとの印から sha を決める規則を、推し量らない 3 つに絞る (#849 の続き)
- test(ms-119): 差分収集の点検の os 側・名前の連鎖・実行しない名前の代入を試験で守る (PR #850 独立保守性 2 周目)
- fix(ms-119): gh が落ちた PR でも注記を組めない理由を出し、取り込みの開示の残りの枝を試験で守る (PR #851 独立保守性 2 周目)
- fix(ms-119): 差分収集の点検が代入で作った別名も追い、新しい分岐を壊したら赤くなる試験を足す (PR #850 独立レビュー)
- fix(ms-119): 取り込みは衝突解消の中で実際にファイルが動いたときだけ名指し、範囲の決め方を切り出す (PR #851 独立レビュー)
- fix(ms-119): 範囲内の移動の注記を、judge に渡す差分と同じ基準 (分岐点) で数える (e-7480 / e-7481 / e-7483)
- fix(ms-119): 差分収集の点検を呼び出し先の素性で判定し、ヘッダー無しの差分で名前を割り誤らないようにする (e-7519 / e-7520)
- fix(ms-119): 印の置き場の警告・供給源の表示・ファイル名の形を 1 か所に寄せる (PR #849 独立レビュー 2 体)
- fix(ms-119): レビュー済みの印を全 worktree 共有の置き場に移し、別の作業フォルダから見えるようにする (e-7527)
- docs(release): update README/CHANGELOG for v0.66.0
- chore(release): bump formula to 0.66.0

## [v0.66.0] - 2026-11-17

- Merge pull request #837 from kurogin23mech-source/ms-119-review-kernel-origin-and-bookkeeping
- fix(ms-119): 日本語名の作業記録が注記ゼロで judge に渡る穴と、組み立て口の数え落とし (独立レビュー 2 体)
- fix(ms-119): 差分を採る場所でなく judge に渡る境界で落とす (独立 AX レビュー 2 周目 high)
- fix(ms-119): 「落としているか」を測るのをやめ、落とさずに差分を得る経路を無くす (独立 AX レビュー high)
- fix(ms-119): target 全体のレビューだけが実装者の作業記録を judge に渡していた経路を閉じる (e-7356 レビュー指摘)
- Merge remote-tracking branch 'origin/main' into ms-119-review-kernel-origin-and-bookkeeping
- Merge pull request #848 from kurogin23mech-source/ms-187-beacon-1
- fix(ms-187): ログインのやり直しが要る場面で、5 分待たせずに理由を言って止まる
- fix(ms-187): ログインの延長で、認証情報ファイルが他のユーザーから読める権限に緩むのを防ぐ
- fix(ms-187): 独立レビュー (AX・保守性) の指摘を反映し、ログイン延長に上限を設け、失敗を黙らせない
- fix(ms-187): beacon を使い続けている間は、ログインが自動で延長されるようにする (e-7490)
- fix(ms-187): ログインの承認が、サーバーが何台で動いていても 1 回で通るようにする (e-7488)
- Merge pull request #847 from kurogin23mech-source/ms-119-e7404-move-provenance
- fix(ms-119): 注記を省く条件が推測だったので、差分に訊く実測に置き換えた (独立 AX レビュー silent)
- fix(ms-119): パスの再利用で由来がすり替わる件を、後ろ向きの遡りを捨てて直す (独立保守性レビュー high)
- fix(ms-119): 注記の主張が、添えた commit で裏取りできなかった (独立 AX レビュー misleading)
- fix(ms-119): 退避して元に戻すと、存在しないパスを由来として名乗っていた (独立保守性レビュー high)
- fix(ms-119): 注記が「探して見つからないパス」を名指す / 差分と別の sha を基準にする (独立 AX レビュー 2 件)
- fix(ms-119): 退役させたファイルを judge が「置き間違い」と読む件を、履歴の注記で閉じる (e-7404)
- Merge pull request #846 from kurogin23mech-source/ms-119-fork-d4bf60
- fix(ms-119): 契約を書いた側が、message の 2 行のうち 1 行しか守っていなかった (独立 AX レビュー 収束周)
- fix(ms-119): 「SPEC は在るか」に 2 つの関数が別規約で答えていた — descriptor target では必ず偽になる断定 (独立 AX レビュー 最終周)
- fix(ms-119): 自分の新しいガードが、主張より狭く測っていた (独立保守性レビュー 3 周目)
- fix(ms-119): 3 番目の面 (README) と、受け取るのに出していなかった 3 旗 (独立 AX レビュー 2 周目)
- fix(ms-119): 同じコマンドの 2 面が矛盾していた — help が直っていなかった (独立 AX レビュー misleading)
- fix(ms-119): 実施したレビューを記録できない状態をなくす — 完了主張の 2 入口が非等価だった (e-7440)
- fix(ms-119): 完了の記録が、存在しない関門を「通過できます」と名乗っていた (e-7439)
- fix(ms-119): 節目から思想レビューを呼ぶ 3 入口が、実行すると落ちる命令を指示していた (e-7438)
- Merge pull request #844 from kurogin23mech-source/ms-185-e7395-retired-advice
- fix(ms-185): 兄弟キーの誤読を名前で閉じ、嘘になった自分の docstring を直す (PR#844 2 周目, judge 2 体 6 件)
- Merge pull request #845 from kurogin23mech-source/ms-119-fork-d4bf60
- fix(ms-119): 思想レビューが 6 日間どの経路からも実行できなかった (独立思想レビュー high)
- fix(ms-185): 常設の反転ハーネスを一度も走らせず、偽の緑と外れたアンカーを 3 件作っていた (PR#844 1 周目, judge 2 体 5 件)
- fix(ms-185): 引退した通知に「許可してください」と案内して、許可すると「外してください」と言う往復をやめる (e-7395)
- Merge pull request #842 from kurogin23mech-source/ms-185-e7396-residue
- Merge pull request #843 from kurogin23mech-source/fix/git-read-port-invocation-cwd
- fix(ms-185): 列挙の代わりに置いたコマンドが動かず、撤去が未使用 import を残した (PR#842 5 周目)
- fix(ms-185): 同じ分類規則の説明が 3 箇所に散文で在り、「ここには置かない」と書いた docstring 自身が長い説明を持っていた (PR#842 2 周目, medium)
- fix(ms-160): 独立レビュー 8 件 — 直したと主張した範囲が片方のポートと片方のフロントで直っていなかった (e-7423)
- fix(ms-185): 列挙を 3 度目に「直す」のをやめて撤去し、自分の試験だけで生きていた死んだラッパを外す (PR#842 4 周目, judge 2 体)
- Merge pull request #838 from kurogin23mech-source/ms-119-fork-d4bf60
- fix(ms-185): 片方のコメントだけ直して双子が古いまま残った — 同じ家族の 4 件目 (PR#842 3 周目, judge 2 体が一致)
- fix(ms-160): worktree から叩いた git の読み取りが親リポジトリを見ていたのを直す (e-7423)
- fix(ms-185): 「委譲しているか」を今日の文面との一致で測っていた — 凍結した瞬間は必ず一致するので永久に検知できない (PR#842 2 周目, high)
- fix(ms-119): observe の障害になる 2 件を閉じる — 文書が偽だった件と、中心機構の silent 無効化
- Merge pull request #841 from kurogin23mech-source/fix/log-gate-ignores-beacon-churn
- fix(ms-119): 7 周目 4 件 — うち 2 件は 6 周目の自分の修正が入れた欠陥
- fix(ms-185): 保証を過大に名乗る試験を直した直後に、新しい試験で同じ過ちをしていた (PR#842 独立保守性レビュー, medium)
- fix(ms-160): 独立レビュー 5 件 — 直したはずの症状が non-ASCII パスから戻る穴と、過剰除外を検知しない試験 (e-7406)
- Merge pull request #840 from kurogin23mech-source/ms-185-residue-cleanup
- fix(ms-185): 畳んだ仕組みを現役として語る残り 4 箇所 — 修復指示が消えた関数を指し、案内が実装と逆だった (e-7396)
- fix(ms-119): 既定経路では judge が見ていない差分に関門が緑になっていた (6 周目 3 件)
- fix(ms-160): コミットしたのに beacon log が「未コミットの変更がある」と言って止まるのを直す (e-7406)
- docs(ms-119): 5 周で同じ 3 家族が出続けるので、原典に規律を書く (個別修正でなく上流)
- fix(ms-119): 独立レビュー 5 周目 5 件 — ドリフト検査が自分の対象を見ていなかった (PR#838)
- fix(ms-185): 5 周目の指摘 — 別名の不統一、形で測れる 1 件、そして docstring が実装と逆だった
- fix(ms-119): 反転ハーネスの当て先が実装の変更で消えて SKIP になっていた
- feat(ms-119): judge の計器が kernel に無い mode を名乗っていたのを直す (e-4204)
- feat(ms-119): backlog 3 件 — 証拠ゼロ承認を数えられるように / 承認の注記の矛盾 / 促しと関門の意味を揃える
- fix(ms-185): 発明した「散文を測る検査」を落とし、挙動と属性で測るものだけ残す (PR#840 4 周目)
- fix(ms-185): 「開示は残した」は誤りだった — 到達不能な分岐を保存し、偽の緑で守っていた (PR#840 3 周目)
- fix(ms-119): 独立レビュー 4 周目 3 件 — bundle が「judge が見た差分」を名指していなかった (PR#838)
- fix(ms-185): 語彙を直しながら、その語彙を説明する文を 2 箇所で古いまま残していた (PR#840 独立レビュー 2 体)
- Merge remote-tracking branch 'origin/main' into ms-119-fork-d4bf60
- fix(ms-185): 受信フックから「産出者ゼロの判定」を外す — 相手が居ない判定が API 往復を続けていた
- fix(ms-185): 画面と資産に残った「現役として語る」記述を直し、Trek 画面のモックを退避する
- fix(ms-185): 畳んだ仕組みを「現役」として語る面を直す — 独立レビュー 2 体の指摘 (目的達成 AC2 / 思想 4 件)
- fix(ms-119): 親レビューの request-changes 3 件 — 判定を畳んだのに読み手 2 つが漏れていた (PR#838)
- fix(ms-119): 短縮 sha を記録すると関門が一生開かない — 入口で伸ばす (PR#838)
- fix(ms-119): 独立レビュー 2 周目の指摘 5 件 — 新設した「確かめる口」が本物の関門と食い違っていた (PR#838)
- fix(ms-119): 自分の機構を使って踏んだ — 「gate を通過できます」が いまの head を見ていなかった
- Merge pull request #839 from kurogin23mech-source/ms-185-fork-813295
- fix(ms-119): 独立レビュー 2 体の指摘 7 件 — 促しと関門が別の意味になり、履歴が上書きで消えていた (PR#838)
- fix(ms-185): 2 周目レビューの指摘 6 件 — 許可型に変えた表そのものが静かに劣化していた (PR#839)
- fix(ms-185): 独立保守性レビューの指摘 4 件 — 1 経路だけ塞いで「閉じた」と称していた (PR#839)
- fix(ms-185): 産出者を持つ種別を「引退」に入れても気づけない穴を汎用条件で閉じる (e-7330)
- fix(ms-185): 旗の検査が姉妹分岐から鍵を借りるのと、反転ハーネスの SKIP 1 件を直す (e-7300/7309)
- feat(ms-185): 自律 channel の 3 箇所一致を固定し、node の試験を CI に載せる (e-7157/7158/7352)
- feat(ms-185): 呼び出し元ゼロの保存層・二重実装・誤った根拠コメントを片付ける (e-7306/7322/7327/7324/7308/7326)
- test(ms-119): 反転ハーネスで e-6859 の試験を測り、自分が書いた偽の緑 2 件を塞ぐ
- feat(ms-185): 画面に残っていた到達不能な Trek 本体を落とす (e-7325)
- test(ms-119): 新しい試験の sys.path を conftest に委ねる
- fix(ms-119): レビュー済みの帳簿を「どの差分を見たか」で持つ — 実施後に積んだコミットが関門から隠れていた (e-6859)
- fix(ms-185): tests 側の散文も同じ型で直す — 同一ファイル内の食い違いを含む (e-7071)
- fix(ms-185): 消えた抜け道・事前承認・防御を「在る」と語る記述を直す (e-7071)
- fix(ms-185): 畳んだ Trek を現役として語る残りの記述を直す — Skill 指示の誤りを含む (e-7071)
- fix(ms-185): 消えた Trek 一族を現役の利用者として語る記述を直す (e-7071)
- fix(ms-119): judge に渡す入力を、契約どおりのものに揃える
- fix(ms-185): 畳んだ産出側を「今も動いている」と語る記述と出力文を直す (e-7071)
- Merge pull request #835 from kurogin23mech-source/ms-185-fork-07a3a2
- fix(ms-185): 消した仕組みを「言い換え」で現役として語る 1 行を直す (PR#835 / AX 3 周目)
- Merge remote-tracking branch 'origin/main' into ms-185-fork-07a3a2
- Merge pull request #836 from kurogin23mech-source/ms-119-e7345-origin-from-reviewed-repo
- fix(ms-119): 独立レビュー 2 体の指摘 7 件 — 開示を足した変更が、3 番目の呼び出し元で黙って無効化されていた
- fix(ms-119): レビューが、使っていない基準で判定したことを隠せないようにする (e-7345)
- fix(ms-185): AX を改訂後の原典で測り直し、出た 3 件を直す (PR#835)
- Merge remote-tracking branch 'origin/main' into ms-185-fork-07a3a2
- fix(ms-185): 独立レビュー 2 体の指摘 3 件 — 機構は消したのに、それを説明する文書が残っていた (PR#835)
- Merge pull request #834 from kurogin23mech-source/ms-119-capability-ax-ai-target-pr-ax-instance
- fix(ms-119): 独立レビュー 2 体の指摘 6 件 — 計器を更新した変更が、計器自身の検査を 1 件も持っていなかった
- docs(ms-119): AX レビューの原典を「AI が言いたいことを言える環境か」を測る形に改める
- fix(ms-185): 自動返信の予算ゲートに残っていた「通れない迂回路」を撤去する (e-7080 / e-7321)
- fix(ms-185): 発行できる者が居なくなった署名の層を、4 面そろえて落とす (e-7078 / e-7323)
- Merge pull request #832 from kurogin23mech-source/ms-185-fork-07a3a2
- fix(ms-185): 引退種別の開示が、消えても誰も気づかない状態だったのを閉じる (e-7320 / 独立レビュー 2 体)
- fix(ms-185): 過去に実在した判断の種別を引くと「綴り間違いでは」と誤って疑われるのを直す (e-7320)
- fix(ms-185): 独立レビュー 2 体の指摘 7 件 — 言語をまたぐ参照と、死んだ呼び出し口の取り残し (PR#832)
- fix(ms-185): 発行者が居なくなった 4 つの channel を「引退済み」に移す (e-7071 の一部)
- feat(ms-185): 使われていない作業空間の本体を落とす — 記録を読む面だけ残す (e-7070)
- Merge pull request #833 from kurogin23mech-source/ms-160-e7314-handoff-narrow-read
- test(ms-160): 両フロント一致の試験が、前提を自分で用意せず環境に依存していた (e-7314)
- fix(ms-160): 独立レビュー 2 体の指摘 5 件 — 引き継ぎの取りこぼしを直す機能が、実データの 82% を取りこぼしていた (e-7314)
- fix(ms-160): ログインが承認する間もなく「コードが無効」で落ちるのを止める (e-7305)
- feat(ms-160): 前セッションが「最優先」と書いた本文が、起動時に要約されて流れるのを構造で止める (e-7314)
- Merge pull request #831 from kurogin23mech-source/ms-173-jump-harness-derive
- fix(ms-173): 正しく書いた人が赤くなる検査を直す — 偽の赤は迂回を訓練する (PR#831)
- fix(ms-173): 既定を反転したとき、旧既定を主張していたテスト 2 件を直し忘れていた (PR#831)
- fix(ms-173): 独立レビュー 2 体が同じ場所を指した — 3 値のうち 1 値が行の印で消え、画面が誤った直し方を出していた (PR#831)
- Merge remote-tracking branch 'origin/main' into ms-173-jump-harness-derive
- Merge pull request #827 from kurogin23mech-source/ms-185-fork-65b50f
- fix(ms-185): 独立レビュー 2 体の指摘 — 入口を 1 つだけコメントで閉じていた件と、説明文が片方のフロントで事実と逆だった件 (PR#827)
- fix(ms-185): 入口の有無を 2 通りに読む走査をやめる — 片側が CI だけ赤く、もう片側は偽の緑だった (PR#827)
- fix(ms-173): 押したときの経路でプローブの結果を捨てていた (e-7267)
- fix(ms-173): 2 周目レビューの指摘 17 件 — 安全装置の片側しか閉じていなかった件 (e-7266)
- fix(ms-173): 独立レビュー 2 体の指摘 8 件 — 説明文が挙動と逆 / 自分で作った理由の合流 (e-7265)
- fix(ms-173): 盤が 30 分で自分を畳むのをやめる — 既定を「畳まない」に反転 (e-7264)
- test(ms-173): 名乗り側の下限値は「分からない」であって端末ではない、を契約にする (e-7261)
- fix(ms-173): バックグラウンドのセッションに「端末が未対応」と表示していたのを直す (e-7263)
- fix(ms-173): 確認が来ていないセッションを「確認待ち」と表示していたのを直す (e-7262)
- fix(ms-173): 運用室から iTerm に飛べない — 端末の種類を名乗りでなくプロセスに訊く (e-7261)
- fix(ms-185): 独立レビューの保守性 10 件 — 半分消した状態が「生きている」と読めた件 (PR#827)
- fix(ms-185): 独立レビューの AX 5 件 — ガードが「綴りを変えれば黙る」計器だった件 (PR#827)
- fix(ms-185): 親レビューの指摘 2 件 — 偽の緑を作りうる反転ハーネスと、狭すぎた走査範囲 (PR#827)
- Merge branch 'main' into ms-185-fork-65b50f
- Merge pull request #830 from kurogin23mech-source/ms-170-philosophy-fixes
- chore: 盤の実行ファイルを .gitignore に加える
- fix(ms-170): 独立レビュー 2 体の指摘 6 件 — 全件採用 (PR#830)
- fix(ms-170): 思想レビューの指摘 2 件 — クラウド取得元の盤が二級だった件と、設置した盤が勝手に畳む件
- Merge pull request #829 from kurogin23mech-source/ms-170-e7147-board-reuse
- fix(ms-170): 独立レビュー 2 体の指摘 11 件 — 全件採用 (PR#829)
- feat(ms-170): 盤の修正を、動いている盤そのものに問い合わせて確かめる手順を置く (e-7252)
- feat(ms-170): 盤を何度開き直しても増えず、誰も見ていなければ畳むようにする (e-7147)
- Merge pull request #828 from kurogin23mech-source/ms-170-e7249-stale-viewer
- fix(ms-170): 却下した指摘を撤回して共有部品に寄せ、全体を歩くガードを repo のコードだけに絞る
- fix(ms-170): 独立レビュー 2 体の指摘 5 件 — 4 件採用 / 1 件は一部を意図して却下 (PR#828)
- fix(ms-185): 独立レビュー 2 体の指摘 4 件 — 全件採用 (PR#827)
- fix(ms-170): 直したのに古いままの盤が動き続けるのを止める (e-7249)
- fix(ms-185): 汚染ガードの案内文が消えた fixture を指していたのを直す
- test(ms-185): 入口が在ることを固定していたテストを入口と一緒に外す (e-7069 / e-7079)
- refactor(ms-185): Trek の残り入口 5 面を落とす (e-7079 第1段)
- refactor(ms-185): Trek を CLI 両入口と Skill 置き場 3 箇所から落とす (e-7069)
- Merge pull request #826 from kurogin23mech-source/fix-send-auth-bypass-and-stale-where
- fix: 独立レビュー 2 体の指摘 4 件 — 全件採用 (PR#826)
- fix: ログインしていないと送信が止まる件と、運用室の行が古い作業内容を出す件を直す (e-7234 / e-7235)
- Merge pull request #825 from kurogin23mech-source/ms-173-iterm-jump-reorder
- Merge pull request #824 from kurogin23mech-source/ms-185-fork-a47e9c
- fix(ms-173): 独立レビュー 2 体の指摘 6 件 — 全件採用 (PR#825)
- fix(ms-173): 端末の実機検証が「タブが足りない」と誤判定するのを直し、Terminal.app の計測結果を残す (e-7219)
- fix(ms-173): 運用室から端末へ飛ぶのが、窓とタブの並び順によって失敗するのを直す (e-7219)
- fix(ms-185): 独立レビュー 2 体の指摘 6 件 — 全件採用 (PR#824)
- fix(ms-185): 締切の読み書きの口を全保存層に揃える — 「在れば使う」をやめる (e-7066)
- fix(ms-185): 期日を過ぎても誰にも知らされない状態を直す — 定期発火が分割スキーマを読めていなかった (e-7066)
- Merge pull request #823 from kurogin23mech-source/ms-104-map-skill-derived-contract
- fix(ms-104): 独立レビュー 2 体の指摘 7 件 — 6 件採用 / 1 件は処方だけ却下 (PR#823)
- fix(ms-104): 全貌マップの手入れ手順が、消える編集を案内しているのを直す (e-7213)
- Merge pull request #822 from kurogin23mech-source/ms-10-claude-md-template-drift
- fix(ms-10): 独立レビュー 2 体の指摘 5 件 — 全件採用 (PR#822)
- fix(ms-10): beacon skill install が CLAUDE.md の案内を古い内容に巻き戻すのを直す (e-7208)
- Merge pull request #821 from kurogin23mech-source/ms-67-session-fork-iterm2-default
- fix(ms-67): 危険だと書いた端末を「前面だから」で選ぶ分岐を消す (PR#821 独立 AX レビュー medium)
- Merge pull request #820 from kurogin23mech-source/ms-173-iterm2-harness-kind
- docs(ms-67): session-fork の既定端末を Terminal.app から iTerm2 に変える (3 コピー同期)
- fix(ms-173): 生の名乗りは既知端末の TERM_PROGRAM と完全一致でだけ受け、突合を driver 単位にする (PR#820 独立レビュー 2 件)
- fix(ms-173): iTerm2 のセッションにも運用室から端末へ飛べるようにする — 名乗りと受け付けの語彙を揃え、ずれたら赤くなる突合を置く (e-7199)
- docs(release): update README/CHANGELOG for v0.65.0
- chore(release): bump formula to 0.65.0

## [v0.65.0] - 2026-10-28

- Merge pull request #819 from kurogin23mech-source/ms-178-fork-e2d3c6
- fix(ms-178): merge-back 手順書の --force 説明を Step 4 一本に寄せ、迂回案内の再発をテストで止める (PR#819 独立レビュー 4 件)
- fix(ms-178): fork 片付けの手順書が、メモ保全ゲートを迂回する道を案内しているのを直す (e-7183)
- Merge pull request #818 from kurogin23mech-source/ms-178-fork-e2d3c6
- fix(ms-178): 反転ハーネスの入口・排他・赤の判定を共有部品 1 箇所に寄せる (PR#818 独立レビュー 4 件)
- fix(ms-178): 挙動は正しいがガードが固定されていない 4 箇所を固定する (e-7185)
- fix(ms-178): 「退避なし⇒削除なし」を local の脚でもテストで固定する (e-7182)
- Merge pull request #816 from kurogin23mech-source/fix/grpc-fork-crash
- fix(ms-181): 非同期版 (AsyncClient) も同じガードの対象にする (PR#816 自己レビュー)
- Merge pull request #817 from kurogin23mech-source/ms-178-e7174-reap-disclosure
- fix(ms-178): 独立レビュー 2 体の指摘 7 件 — 全件採用 (PR#817)
- fix(ms-178): 削除前の確認が消す量と対象を正しく述べるようにする (e-7174)
- Merge pull request #815 from kurogin23mech-source/ms-185-fork-6bf051
- Merge remote-tracking branch 'origin/main' into ms-185-fork-6bf051
- fix(ms-181): 独立レビュー 2 体の指摘 6 件 — 4 件採用 / 2 件却下 (PR#816)
- fix(ms-185): 見張り役が「配線は在るが毎回失敗」を見逃していたのを直す — 独立レビュー 2 体の採否 (PR#815)
- fix(ms-181): テストの間欠的な「理由不明 FAILED」と Python クラッシュを fork 安全性で閉じる
- Merge pull request #814 from kurogin23mech-source/ms-178-session-note-a-help-note-clear-footgun
- test(ms-178): ms110 が隣のテストの budget を拾って落ちていたのを閉じる
- docs(ms-185): 北極星と過去の記録の扱いを決め、消えた装置を指す記述を外す (e-7072 / e-7073 / e-7081)
- fix(ms-185): 同じ作業空間の参加者なら人間の確認を省く規則を、判定ごと削除する (e-7068)
- fix(ms-185): 名前が trek- で始まるだけで人間の確認を省ける経路を塞ぐ (e-7067)
- fix(ms-185): 定期発火に相乗りしている 2 つの自律を、片方だけ止まっても気付ける形にする (e-7066)
- fix(ms-178): 日数の窓が本番の全メモに効いていなかった — CI が検出 (e-7150)
- fix(ms-178): 独立レビュー 2 体の指摘 9 件 — 8 件採用 / 1 件却下 (PR#814)
- fix(ms-178): セッションのメモを自分で片付けられるようにする (e-7150)
- Merge pull request #812 from kurogin23mech-source/ms-185-e7078-provenance-repoint
- fix(ms-185): 独立レビュー 2 体の指摘 — 宣言だけ測っていたガードを「満たせるか」まで測る (PR#812)
- fix(ms-185): 降格の案内が「直らない」と嘘をつくのを直す — 独立レビュー 2 体の high (PR#812)
- fix(ms-185): Operation の自律実行が本番で一度も成立していなかったのを直す (e-7078)
- Merge pull request #810 from kurogin23mech-source/ms-184-e7055-shipping-evidence
- fix(ms-184): 独立レビュー 2 体の指摘 8 件 — 全件採用 (PR#810)
- Merge pull request #809 from kurogin23mech-source/ms-185-e7077-retired-provenance
- Merge pull request #806 from kurogin23mech-source/ms-185-fork-df6784
- feat(ms-184): デプロイした日が「何もなかった」と返らないようにする (e-7055)
- fix(ms-185): 独立レビュー 2 体の指摘を採用 — 私のテストが振る舞いを測っておらず、Claude 側は真因と逆の案内を出していた (#809)
- fix(ms-185): 引退した channel の古い opt-in が署名なしの自動実行を通さないようにする (e-7077)
- Merge pull request #803 from kurogin23mech-source/ms-184-fork-43b876
- Merge pull request #808 from kurogin23mech-source/ms-180-pin-skill-dispatcher
- fix(ms-180): 自分で足したガード 2 つが、捕まえるべき PR でまさに走っていなかった
- fix(ms-180): PR #808 の独立レビュー 4 件 — 過大主張の訂正・CI で走らない試験・未列挙の dispatcher・--json に届かない拒否
- fix(ms-180): Skill 自身を pin し、ラッパーへの 1 行の宣言でゲートが無効化される穴を塞ぐ
- Merge pull request #807 from kurogin23mech-source/ms-180-skill-ledger-lookup
- fix(ms-180): 独立レビューが見つけたゲートのバイパスを塞ぎ、前コミットの誤った主張を訂正する
- fix(ms-180): Skill を台帳が自分の名前で引けるようにする (目的達成レビューの唯一の反例)
- fix(ms-184): CI の test を落としていたのは自分のテストの環境変数漏れ (PR#803)
- fix(ms-185): 独立レビュー 2 体の指摘を採用 — 型名が「Trek 専用」と誤誘導し、私が docstring を 3 箇所壊していた (#806)
- Merge pull request #805 from kurogin23mech-source/ms-180-fork-c44674
- fix(ms-180): 独立 AX + 保守性レビュー 2 周目の指摘 — 4 件採用・1 件を部分採用
- fix(ms-180): CI の間欠的な赤の真因 — 反転テストが検査対象の bin/beacon をその場で書き換えていた
- feat(ms-185): 本番の自律発火を Trek の中から出して、Trek を畳んでも止まらないようにする (e-7065)
- fix(ms-180): 引数を省いた呼び出しが usage ではなく中断になる級を、走る計器で閉じる
- test: 間欠的な init 失敗の発生位置を CI に喋らせる (一時的な調査用、ms-180)
- test: 準備コマンドの失敗が診断不能になる形を直す (ms-180 の CI 赤の切り分け)
- fix(ms-180): 採否の中立監査が捕まえた過大主張を訂正し、AC1 を狭めている事実を開示
- fix(ms-180): 独立 AX + 保守性レビュー (PR #805) の指摘 7 件すべてを採用
- fix(ms-184): 再レビューの指摘のうち自分の不備 3 件 — 取り違えを捕まえる試験を足す (PR#803)
- fix(ms-180): 独立思想レビュー (PR #802) の指摘 5 件を採用・2 件を却下
- Merge pull request #804 from kurogin23mech-source/ms-173-e7045-attention-filter
- Merge remote-tracking branch 'origin/main' into ms-173-e7045-attention-filter
- Merge origin/main into ms-184 — beacon tool と beacon recap を同じ登録簿に同居させる
- fix(ms-173): 要対応の判定で、サーバの宣言が粗いプロセス生存に負ける穴を塞ぐ (#804 独立レビュー high 2 件)
- Merge pull request #802 from kurogin23mech-source/ms-180-fork-c44674
- fix(ms-173): 「要対応のみ」が「生きている全部」に退化していたのを直す (独立レビュー AC2)
- fix(ms-184): CI を落とした自分のテストを直す — 実ストア到達と日付爆弾 (PR#803)
- fix(ms-184): 独立レビュー 2 体の指摘 11 件 — 10 件採用 1 件は範囲外 (PR#803)
- fix(ms-180): 独立 maintainability レビュー (PR #802) の指摘 5 件すべてを採用
- fix(ms-184): 横断側が「判定できなかった」を落としていた — 自己レビューの指摘 (e-7017)
- fix(ms-180): 独立 AX レビュー (PR #802) の指摘 5 件すべてを採用
- feat(ms-184): 横断の期間クエリをサーバ側にも置く — SPEC 方針 3 (e-7017)
- docs(ms-180): e-5308 との層の境界を record_evidence に明記 (e-7004 受入条件2)
- feat(ms-184): 「昨日って何やったっけ」の動線と、赤くなることを確かめた試験 (e-7018)
- fix(ms-180): 受入条件を実装と突き合わせて読み直し、満たしていない 4 件を閉じる
- fix(ms-180): /review の 3 コピー目 (Codex plugin) を同期する
- docs(ms-180): beacon tool を help 登録簿と README に載せる
- fix(ms-180): 未判断の道具を「使った」ことが見えていなかった (受入条件2)
- feat(ms-184): 期間内に進捗した対象を証跡から導く — 導出を 1 箇所に置く (e-7015 / e-7016 / e-7017 / e-7020)
- feat(ms-180): 必須と命じた道具が無い穴を塞ぎ、機械で検査する (e-7005)
- feat(ms-180): 作用の判定を推測から台帳照会へ、ゲートが緩まないことを反転で実証 (e-7003)
- feat(ms-180): 使ったら記録が残るのを台帳駆動にし、証跡の書き口を職種横断にする (e-7001/e-7004/e-7014)
- feat(ms-180): 道具台帳の CLI と一方向クラウドミラーを通す (e-7000/e-7002/e-7006)
- feat(ms-180): 道具を宣言として持つ台帳の面を作る (e-7000)
- Merge pull request #801 from kurogin23mech-source/ms-166-e6997-close-flagship-gaps
- fix(ms-166): 独立レビュー 2 体が同時に挙げた high — 積んだのに書かれない経路 (e-6997)
- fix(ms-166): 旗艦の穴を構造で閉じる — 判断記録の抜け道 3 つ (e-6997)
- Merge pull request #800 from kurogin23mech-source/ms-166-e6937-readonly-mirror
- fix(ms-166): 独立レビュー(AX+保守性)の指摘 5 件 — ミラーを書く口を 1 つにする (e-6937)
- fix(ms-166): 読み取りを名乗る入口が保存ファイルを触らないようにする (e-6937)
- Merge pull request #799 from kurogin23mech-source/ms-166-e6918-review-done-target
- fix(ms-166): 独立レビュー(保守性)の指摘 5 件 — 文法のコピーと台帳の鍵を 1 つに揃える (e-6918)
- fix(ms-166): 独立 AX レビューの high 2 / misleading 2 / medium 2 (e-6918)
- fix(ms-166): レビュー実施を PR のない作業にも記録できるようにする (e-6918)
- Merge pull request #798 from kurogin23mech-source/ms-166-e6971-pr-identity-repo
- fix(ms-166): 退行ガードを禁止リストから許可リストに反転 — 独立保守性レビュー medium (e-5980)
- fix(ms-166): 自分の試験 3 件がローカルだけ緑だった — CI が非 hermetic を捕まえた (e-5980)
- fix(ms-166): 発火条件が 3 箇所に割れていた — 独立保守性レビュー high / medium (e-5980)
- fix(ms-166): 新しい動詞が成功を名乗りながら実態と違っていた — 独立 AX レビュー high 3 / medium 1 (e-5980)
- fix(ms-166): 定期ティックに Operation を乗せる経路が存在しなかった (e-5980)
- fix(ms-166): 旧式トリガーの許容が「移行の名残」でなく日常的な穴だった — AX 2 周目 (e-6971)
- fix(ms-166): 不変条件を docstring の主張からコードの保証にする — 独立保守性レビューの high 2 件 (e-6971)
- fix(ms-166): 関門を外す主経路がリポジトリを見ていなかった — 独立レビューの high 1 件 (e-6971)
- fix(ms-166): PR の識別が番号だけでリポジトリを持っていなかったのを直す (e-6971 / e-6972)
- Merge pull request #797 from kurogin23mech-source/ms-166-e6899-fork-review-visibility
- docs(ms-166): 前のコミットメッセージが「足した」と書いた 1 文を実際に足す (e-6899)
- fix(ms-166): 独立レビューの high 3 件 — 直した不具合を自分で再発させる形を作っていた (e-6899)
- feat(ms-166): fork で実施したレビューが親からも実施済みとして見えるようにする (e-6899)
- Merge pull request #796 from kurogin23mech-source/ms-166-e6898-ac-adjudication
- fix(ms-166): 独立レビューの high 2 件 — 機構が無いより悪い状態を 2 箇所作っていた (e-6898)
- Merge pull request #795 from kurogin23mech-source/ms-166-e6890-server-import-bootstrap
- feat(ms-166): done にするとき受入条件の各節を機械で突き合わせる (e-6898)
- fix(ms-166): 走査対象の変数名が中身とズレていたのを直す (e-6890)
- fix(ms-166): 除外を 1 行足すだけで検査から黙って落ちるのを止める (e-6890)
- Merge pull request #794 from kurogin23mech-source/ms-166-e6911-priority-next-action
- fix(ms-166): server 配下の全モジュールが app.py 抜きでも読み込めるようにする (e-6890)
- fix(ms-166): 独立レビュー 2 体が同じ high を指した — 自分の memory が警告している型を踏んでいた (e-6911)
- feat(ms-166): セッション開始時の「次の一手」が優先度で選ばれるようにする (e-6911)
- Merge pull request #793 from kurogin23mech-source/ms-166-e6941-cancelled-terminal
- fix(ms-166): 独立レビューが high 2 件 — 自分の主張を裏切っていた 2 箇所を直す (e-6903 / e-6941)
- feat(ms-166): 同じ PR を指す記録が二重に作られるのを保存前に止める (e-6903)
- fix(ms-166): 突合が「人が判断済み」と「判断が必要」を混ぜていたのを分ける (e-6941)
- Merge pull request #792 from kurogin23mech-source/ms-166-e6919-drop-legacy-state
- fix(ms-166): 直した直後に古い主張を 3 箇所残していたのを畳む — 独立 2 体が同じ所を指した (e-6919)
- fix(ms-166): 誰も読まない旧式ファイルを根から消す — 書くのをやめ、見つけたら削除する (e-6919)
- Merge pull request #791 from kurogin23mech-source/ms-166-e6932-worktree-census
- fix(ms-166): 宣言を守るはずのガード自身が黙って古くなる穴を塞ぐ — 狭すぎと緩すぎを両方踏んだ (e-6932)
- feat(ms-166): 「何箇所あるか」の宣言を機械で数える — 書いた初回実行で宣言が誤っていた (e-6932)
- Merge pull request #789 from kurogin23mech-source/ms-166-e6917-context-dedup
- fix(ms-166): docstring が約束して実装が守っていなかった 4 件を直す — サンドボックスの穴は実測で漏れていた (e-6917)
- Merge origin/main into ms-166-e6917-context-dedup — #790 (汚染ガードの連れファイル判定) を取り込み、CI を意味のある測定にする
- Merge pull request #790 from kurogin23mech-source/ms-166-e6925-sqlite-sidecar
- fix(ms-166): 独立レビューが見つけた私の退行を直す — 免除の性質を緩く引きすぎて無関係なファイルを吸い込んでいた (e-6925)
- fix(ms-166): 本流が「テストの汚染」で突然赤くなるのを止める — 書き込み途中の一時ファイルを漏れと誤報していた (e-6925)
- Merge origin/main into ms-166-e6917-context-dedup — #788 (終端理由の関門) 取り込み後に追従
- Merge pull request #788 from kurogin23mech-source/ms-166-fork-3c173f
- fix(ms-166): 独立レビューが見つけた私の退行を直す — Windows 安全ガードを壊していた削除と、古いままの主張 3 件 (e-6917)
- fix(ms-166): 作業フォルダを移ると節目通知が二度鳴るのを止める — 1 セッションの重複防止記録が cwd ごとに分裂していた (e-6917)
- fix(ms-166): 回帰試験が作業フォルダに依存して CI で落ち、1 件は偽の pass だったのを直す (e-6912)
- fix(ms-166): 独立レビューが見つけた私の退行を直す — 契約取消を壊した削除の撤回と、自分が書いたガードの偽の安全 (e-6912)
- fix(ms-166): 終わらせるときの理由を、利用者が読む面にも届かせる + 台帳の主張を機械で測る (e-6912)
- fix(ms-166): 独立レビュー 7 件を採否 — 自分が足した silent no-op と、自分が書いた偽の被覆主張を直す (e-6893/e-6894, AX 4 件 + 保守性 3 件)
- fix(ms-166): 結果を運ばない終端呼び出しに理由を書かせる + 「Web 画面の完了ボタン」という私の過大主張を撤回 (e-6894 の AC2)
- fix(ms-166): 「押印層に寄せたから迂回は無い」は嘘だった — 迂回を機械で数え上げ、台帳に受理する (e-6894, e-6893 の AC2/AC3)
- feat(ms-166): 終わらせるときの理由を、6 箇所の手書きの一覧から「押印する側の性質」にする (e-6893)
- Merge pull request #787 from kurogin23mech-source/ms-166-e6871-pr-sync-blind
- fix(ms-166): 「全 work-item class で同一の規則」は嘘だった — 主張を実測に合わせ、案内文の嘘を直す (e-6600, 独立レビュー 6 件)
- feat(ms-166): 活動を終わらせるときに理由と結果を残す — 職種で分岐しない 1 つの規則にする (e-6600)
- fix(ms-166): 「唯一の持ち主」を名乗った直後に 3 つ目のコピーが残っていた (e-6728, 独立レビュー 2 件)
- fix(ms-166): lib を読む前に lib への道を通す — サーバが起動経路によって import 不能になる穴 (e-6728)
- feat(ms-166): 漏れの全作成者を数える計器を足す — 掃討の順序の第 1 歩 (e-6833)
- fix(ms-166): 冪等 no-op の開示を 1 つの形に寄せ、4 つ目の名前を自作できなくする (e-6728)
- refactor(ms-166): fork の片付けの判定を純関数に出し、真偽表で試せるようにする (e-6793)
- fix(ms-166): 動詞パスの抽出を 1 箇所に寄せ、3 階層目が潰れるのを止める (e-6792)
- fix(ms-166): 印が間違った commit に押される / 詰まった相手が健全の顔で並ぶ (e-6873, e-6778)
- fix(ms-166): #787 独立レビュー採否 — 兄弟分岐の取り残しと、種別カタログ階層での同欠陥の再発を塞ぐ (e-6871, e-6854)
- fix(ms-166): テストから本番に書ける扉 53 件を廊下で閉じる — 全部守るに倒す (e-6854)
- fix(ms-166): 突合の報告が騒ぎすぎる / 人の判断を上書きする 2 件を実データで見つけて直す (e-6871)
- fix(ms-166): 突合が「見ていないもの」を整合と報告するのを止め、PR の識別を 1 箇所に寄せる (e-6871)
- Merge pull request #786 from kurogin23mech-source/ms-166-e6816-parallel-flake
- fix(ms-166): #786 独立レビュー採否 — 前提を散文で守るのをやめ、写しを 1 箇所に寄せる (e-6816)
- ci(ms-166): テストを並列実行に切り替える — worker 数は実測した値に固定する (e-6816)
- fix(ms-166): 37 日間「他人のサーバー」で緑だったテストを、自分で立てたか確かめる形にする (e-6816)
- fix(ms-166): 両フロントの拒否文の比較を、プログラム自身の出力に限る (e-6816)
- fix(ms-166): 漏れ検出の誤報を構造で止める — 免除の軸を「名前」から「残ったか」へ (e-6816)
- Merge pull request #785 from kurogin23mech-source/ms-166-e6637-test-pollution
- fix(ms-166): #785 AX レビュー採否 — 単一真実源を作っても中身が照合されていなければ同じ drift が再発する (e-6819, e-6852)
- fix(ms-166): #785 保守性レビュー M-6 を適用 — 隔離方法の案内を 1 箇所から作る (e-6819)
- fix(ms-166): #785 保守性レビュー採否 — 既存の単一真実源を無視して再実装していた件ほか (e-6852, e-6820)
- fix(ms-166): 漏れ検出の全面ゲート化を戻す — 母集団が未知のまま反転させたのが早計だった (e-6833)
- fix(ms-166): テストが本番のクラウドを読まないようにする — 廊下の GET 脚で問う (e-6819)
- fix(ms-166): プロジェクトの保存先を指す流儀を 1 つに畳み、テストの漏れ検出を全面ゲートにする (e-6820, e-6833)
- fix(ms-166): 判断記録の対象を、本文の文字列より明示した作業項目から決める (e-6852)
- fix(ms-166): #785 独立レビュー採否 — ラチェットが形の違う扉を見ていなかった穴ほか 8 件 (e-6637)
- fix(ms-166): テスト実行が本番の判断記録を汚すのを止める — 絞り所に既存ガードを配線 (e-6637)
- Merge pull request #784 from kurogin23mech-source/fix-help-registry-680
- test(ms-133): #784 役目を終えた留めテストを消す — 同じ知識の 4 つ目の写しを見落としていた (e-6611)
- fix(ms-133): #784 独立レビュー採否 — 同じ実装なのに名前で能力が違う非対称を解き、第3の写しを揃える (AX-1/AX-2, 保守性 M-1/M-2)
- fix(ms-133): help が宣伝していた旗の嘘 3 件を直し、1 件は旗を配線する側で直す (#680 由来, e-6611)
- Merge pull request #779 from kurogin23mech-source/ms-173-fork-266134
- Merge pull request #783 from kurogin23mech-source/ms-166-e6757-silent-decision
- fix(ms-166): #783 独立レビュー採否 — ガードの覆域がファイル名の慣習に依っていた穴と、2 面の食い違いを塞ぐ (e-6757, e-6756, e-6633)
- fix(ms-166): 存在しない種別名で判断記録を引いたとき、黙って 0 件を返さない (e-6633)
- fix(ms-166): 判断記録の捕獲台帳が、実際に使われている種別を知らない穴を塞ぐ (e-6756)
- fix(ms-166): 判断記録の書き込みが失敗したことを無言にしない (e-6757)
- fix(ms-173): 止まった「作業中」を待機中と同じ見た目に沈めない — unknown の 2 経緯を由来で割る (独立レビュー AX-4)
- Merge pull request #777 from kurogin23mech-source/ms-160-e6688
- Merge origin/main into ms-160-e6688 — ガード 2 本を並べて残す
- fix(ms-160): 直った漏れが既知の漏れ一覧に残って main を赤くしていたのを直す (e-6674)
- Merge pull request #778 from kurogin23mech-source/ms-160-e6674-dm
- Merge pull request #782 from kurogin23mech-source/ms-160-e6714
- Merge pull request #781 from kurogin23mech-source/ms-160-e6674-parity
- fix(ms-173): #779 独立レビュー採否反映 — 順序依存をコメントから機械検査へ、三値を公開面から外し、散文ロックを構造チェックに畳む (AX-1〜3 + 保守性 M-1)
- fix(ms-160): Codex プラグイン側の Skill コピーも同期する (e-6714)
- fix(ms-173): 到達不能の判定を「人が打鍵したか」から「受信経路が実際に取ったか」に付け替える (e-6799)
- Merge remote-tracking branch 'origin/main' into ms-160-e6674-parity
- Merge remote-tracking branch 'origin/main' into ms-160-e6674-dm
- Merge remote-tracking branch 'origin/main' into ms-160-e6688
- Merge remote-tracking branch 'origin/main' into ms-160-e6714
- fix(ms-160): Skill の正本コピーを同期し忘れていたのを直す (e-6714)
- Merge pull request #780 from kurogin23mech-source/ms-166-e6621-ci-timeout
- Merge pull request #775 from kurogin23mech-source/ms-166-e6603
- fix(ms-166): #780 既知の漏れ 2 種類を記録された負債にして、新しい種類だけをゲートする (e-6621, e-6833)
- fix(ms-160): #782 独立レビュー採否反映 — 既定経路の覆域と、破壊的な旗の名前 (e-6714)
- feat(ms-160): メモの片付けを自セッション分に絞る (e-6714)
- fix(ms-166): #780 独立レビュー採否 — ガードが CI の条件で無効だった穴を塞ぎ、見つけた漏れ 2 件を直す (e-6621, AX-1〜4 + 保守性 M-1〜3)
- Merge remote-tracking branch 'origin/main' into ms-160-e6674-parity
- docs(ms-160): 却下した指摘の根拠に期限を書き添える (e-6674, #781 AX-3)
- Merge pull request #776 from kurogin23mech-source/ms-160-fork-8a6e3a
- fix(ms-160): #781 独立レビュー採否反映 — 緩い一致で見逃す穴を 3 つ塞ぐ (e-6674)
- feat(ms-160): 旗 → env の写像が両フロントで揃っているかを機械で見る (e-6674)
- fix(ms-166): テスト実行が次の実行を汚すのを止め、CI の時間切れを解除する (e-6621, e-6811)
- Merge remote-tracking branch 'origin/main' into ms-160-e6688
- fix(ms-160): #777 親レビュー指摘 — ALLOW に stale 検出を足す (e-6688)
- fix(ms-160): 走らせられなかった点検も両方の判定を明示する (e-6715)
- fix(ms-173): #779 独立レビュー採否反映 — 残った誤記を消し、閾値の登録漏れを構造で防ぎ、脆いテストを振る舞いに寄せる (AX-1/AX-2 + 保守性 M-1〜M-5)
- fix(ms-160): #778 独立レビュー採否反映 — canonical な dm send を塞ぎ忘れていた (e-6674)
- Merge branch 'main' into ms-166-e6603 — #772 と #775 が同じ場所に足した対象指定の口を合成
- Merge origin/main into ms-160-fork-8a6e3a (#770 取り込みによる衝突の解消)
- fix(ms-173): 指標が「受信しないこと」を報酬にするのをやめる — 消化の証拠が無いなら不明と言う (e-6777)
- fix(ms-173): 止まった「作業中」を訂正する — running だけ経年で疑い、待ち状態は隠さない (e-6774)
- fix(ms-173): 待機内容を状態と対で動かし、作業中の行に残る古い待ち理由を消す (e-6775)
- fix(ms-173): 健全性の「注目されているか」軸を実効化する — スロットルの時計を他人の活動から自分の送信に付け替える (e-6776)
- fix(ms-160): Windows から別ユーザー宛 DM が送れないのを直す (e-6674)
- Merge pull request #772 from kurogin23mech-source/ms-166-fork-d112f1
- Merge pull request #771 from kurogin23mech-source/ms-133-fork-4dba12
- Merge pull request #774 from kurogin23mech-source/ms-173-fork-266134
- Merge pull request #773 from kurogin23mech-source/ms-133-e6686-libpaths
- Merge pull request #770 from kurogin23mech-source/ms-178-e6702
- fix(ms-160): #777 独立レビュー採否反映 — ガード自身が同じ欠陥を見逃していた (e-6688)
- fix(ms-166): #770 独立レビュー採否 — 未コミットの作業が --force で黙って消える穴を塞ぎ、stray 引数の黙殺を直す (AX-1/AX-2/AX-4, 保守性 M-2)
- fix(ms-160): 中止された書き込みを「完了」と表示しないようにする (e-6688)
- fix(ms-173): 残留した「確認待ち」宣言を一度だけ洗う修復道具を足す (e-6582 完了 / e-6717 を判断で閉じる)
- fix(ms-166): #775 独立レビュー採否反映 — 明示指定の対象を検証し、既定値の宣伝を実態に合わせ、派生規則の複製を畳む (e-5986, ax A-1/A-2 + 保守性 M-1〜M-3)
- fix(ms-166): #770 親レビュー指摘 3 件 — 控えの在り処を拒否時に告げ、消えた worktree を消していないと言わない (e-6780, e-6781, e-6782)
- test(ms-160): 読み取り専用ゲートが両フロントに効くことを試験で固定する (e-6715)
- fix(ms-160): #776 独立レビュー採否反映 — 片方のフロントが同じ事故を起こしていた (e-6715)
- test(ms-166): 押し下げ後も「最新側の窓」が検証できるように偽 DB を仕様表評価にする (e-5986)
- fix(ms-160): 点検機構が残したゴミメモを片付ける手段を用意する (e-6715)
- fix(ms-160): 点検のための実行が本物の記録を作らないようにする (e-6715)
- fix(ms-173): #774 独立レビュー採否反映 — 取り違えを型で止め、誤った記述と二重実装を正す (AX-1〜3 + 保守性 M-1〜3)
- docs(release): update README/CHANGELOG for v0.64.0
- chore(release): bump formula to 0.64.0
- perf(ms-166): 判断記録の一覧を件数が増えても重くならない形にする — 絞り込みを DB 側へ寄せる (e-5986)
- fix(ms-166): Skill の正本 (shared/) を同期し忘れていたのを直す (e-6603)
- fix(ms-166): #775 独立レビュー採否反映 — 0 件のときこそ開示し、機械向け出力に落とさず、条件の二重評価を畳む (e-6603, ax A-1〜A-4 + 保守性 M-1〜M-3)
- test(ms-166): 帰属の既定値を pin していたテストを「導出」を固定する形に書き換える (e-6603)
- fix(ms-133): #773 独立レビュー採否反映 — 受信 hook が壊れた lib で Codex に traceback を抜く穴を塞ぎ、docstring の主張を実態に合わせる (e-6686, AX + 保守性 合意指摘)
- fix(ms-133): lib 配置の中身検証は入れないと決め、残っていた規則の写し 2 件を共有定義に寄せる (e-6686)
- test(ms-173): 新規テストの sys.path 自前 insert を conftest に寄せる (e-6729)
- fix(ms-166): 判断記録に「誰の判断か・どの対象か」を機械で入れ、通信ログを既定の一覧から外す (e-6603)
- fix(ms-173): 生存報告の裏付けが無い WS 単独の主張を live にしない (e-6729)
- fix(ms-166): #772 独立レビュー採否反映 — 冪等 reject の開示を全経路で消費させ、到達不能だった表示を実際に届かせる (e-6602, ax A-1/A-3 + 保守性 M-1)
- fix(ms-173): 死んだセッションが「生きている」と言い続けるのを bridge 側で止める (e-6583)
- fix(ms-133): #771 独立レビュー採否反映 — 散文を実装と誤認する false-pass を塞ぎ、注入テストから書き込みを除去 (e-6611, AX A-1/A-2 + 保守性 M-1/M-2/M-3)
- test(ms-178): #770 CI だけで落ちた非 hermetic テストを直す
- feat(ms-133): help が宣伝する旗を実パーサと突き合わせ、嘘を機械で止める (e-6611)
- fix(ms-166): 完遂の記録が同じ結論で二度残らないようにする (e-6602)
- fix(ms-173): 放置セッションの橙が消えない残留汚染を自己治癒する (e-6582)
- fix(ms-178): #770 独立レビュー反映 — force が退避ゲートを素通りする穴ほか high 4 件を塞ぐ
- fix(ms-178): fork の片付けでメモを失わないようにし、作業中の fork を消せないようにする (e-6702, e-6703)

## [v0.64.0] - 2026-10-01

- Merge pull request #769 from kurogin23mech-source/ms-160-fork-8bbd7c
- fix(ms-160): #769 CI 失敗の修正 — ガードを pytest 非依存の素のスクリプトに切り出す (e-6349)
- fix(ms-160): #769 独立レビュー採否反映 — 但し書きを JSON からも落とさない、綴り違いの channel に黙って答えない (e-6349, AX A-1〜A-4 + 保守性 M-1/M-2)
- fix(ms-160): 宛先確認が要るかを手順書に書き写させず、判定に問い合わせる形にする (e-6349)
- Merge pull request #768 from kurogin23mech-source/ms-160-fork-8bbd7c
- refactor(ms-160): #768 送信元の動詞を sales identity に集約し、顧客の設定を account 側へ戻す (e-5981, AX A-3)
- fix(ms-160): #768 独立レビュー採否反映 — 余分な引数の黙殺を両フロントで止め、ガードをランタイム文言まで広げる (e-5981, AX A-1/A-2/A-4/A-5 + 保守性 M-1/M-2)
- feat(ms-160): 送信元台帳と送信 identity を CLI 動詞にし、手順書の層飛ばしを構造で塞ぐ (e-5981)
- fix(ms-160): 既に在る CLI 動詞を手順書が飛ばしていた 10 件を CLI 経由に戻す + 予定変更のカレンダー旗欠落を埋める (e-5981)
- feat(ms-160): 返信待ちの張り込みを CLI 動詞として使えるようにする — watch_* の層飛ばしを塞ぐ (e-5981)
- Merge pull request #766 from kurogin23mech-source/ms-178-fork-9efc4a
- fix(ms-178): #766 既存ヘルパーを覆い隠していた同名定義を直し、その型をテストで塞ぐ
- Merge pull request #767 from kurogin23mech-source/ms-146-fork-093f8e
- Merge pull request #765 from kurogin23mech-source/fix/dm-slimping-pointer-e6670
- Merge pull request #764 from kurogin23mech-source/ms-133-fork-29e04b
- fix(ms-178): #766 独立レビュー指摘を反映 — 復元の偽成功を潰し、確認ゲートに賭け金を出す
- fix(ms-146): 独立レビュー (AX / 保守性) の指摘 7 件を反映 — 照合ゲート自身の fail-open を塞ぐ (e-5336)
- fix(ms-133): #764 独立レビュー反映 — drift guard の検出漏れを塞ぎ、lib 解決の重複を 1 箇所に寄せる (e-6591, AX-1/AX-2 + M-1)
- fix(ms-178): メモ削除は両ストアを退避してから — 退避が取れなければ削除しない (e-6656)
- feat(ms-146): 着手時に書いた十分ラインと照合しないと終わらせられなくする (e-5336)
- fix(ms-101): DM slim ping のポインタを実取得手段に直す (e-6670)
- fix(ms-133): Windows で「生きてますか」がプロセスを殺すのを止める — pid 生存判定を単一 probe に集約 (e-6591)
- fix(ms-178): メモの真値源を揃え「読めなかった」を「存在しない」と言わせない (e-6655)
- fix(ms-178): ヘルプを求めただけでメモが消える事故を構造で止める (e-6654)
- Merge pull request #763 from kurogin23mech-source/ms-177-fork-a0266a
- fix(ms-177): 独立レビュー (AX / 保守性) の指摘のうち書き漏れ・命名の 3 件を反映 (AX-2/AX-3/M-2)
- docs(ms-177): 運用室の状態語彙の定義文を止まり方 2 分割に合わせる (e-6642)
- feat(ms-177): 運用室の「停止」を『終了』と『中断』に割り、中断は畳まず赤で出す (e-6642, e-6643)
- test(ms-177): 中断判定を固定し、ガードが本当に噛むことを実証する (e-6640)
- feat(ms-177): 事故で落ちたセッションを『中断』として名指しする — 停止の正体を導出の正典で割る (e-6639, e-6641)
- Merge pull request #762 from kurogin23mech-source/ms-176-fork-ce1898
- Merge pull request #761 from kurogin23mech-source/ms-166-fork-965709
- refactor(ms-166): PR #761 親採否の反映 — 判断の帰属を単一真実源へ集約 + 検証述語を必須化 (e-6599/e-6601, review M-1/AX-3/M-3/AX-2)
- fix(ms-176): 独立レビュー (AX / 保守性) の指摘を反映 — 日付と --clear の排他ガード、help 台帳登録、ボール表示の一本化
- feat(ms-176): フェーズ seed 活動の同義重複を除き、各 seed に「何のための活動か」を持たせる (e-6607)
- feat(ms-176): 商談の骨格 (想定金額 / 期日) を業務イベントに寄生させて埋める + 期日を後から設定する経路 (e-6606)
- feat(ms-166): 完遂 terminal の「台帳の列挙漏れ」を機構で検出する + 手動決着の完遂発火漏れを塞ぐ (e-6601)
- feat(ms-176): 送信アカウント台帳が空のまま外部送信できる穴を hard gate で閉じる (e-6608)
- feat(ms-176): ボール(次に動くのは誰か)を証跡からの導出で読むよう読み手を統一する (e-6605)
- feat(ms-166): 商談のフェーズ判断を decision arm に構造溶接する — 判断 seam を漏らさない漏斗に一本化 (e-6599)
- feat(ms-176): 営業の証跡を「満たした予定」に溶接する検知と綴じ直し導線を記録 seam に入れる (e-6604)
- Merge pull request #760 from kurogin23mech-source/ms-159-fork-a34e2a
- refactor(ms-159): #760 親採否反映 — 旧単一ファイル reader readContextUsage の export を削除し、fail-safe テストを per-session reader 経由に統合 (e-6588, review F1/M1)
- fix(ms-159): コンテキスト残量通知の状態を session 毎に分離 — 同一フォルダ並走で 20/40% 通知が再発火する退行を構造で止める (e-6588)
- docs(release): update README/CHANGELOG for v0.63.5
- chore(release): bump formula to 0.63.5

## [v0.63.5] - 2026-09-24

## [v0.63.4] - 2026-09-18

## [v0.63.3] - 2026-09-08

## [v0.63.2] - 2026-09-07

## [v0.63.1] - 2026-09-06

## [v0.63.0] - 2026-09-02

## [v0.62.1] - 2026-08-14

## [v0.62.0] - 2026-08-09

- Merge pull request #622 from kurogin23mech-source/ms-141-e4966-dm-sent-audit
- fix(ms-141): dm_sent を verb ledger に分類登録して CI を通す (e-4966)
- refactor(ms-141): PR #622 独立レビュー findings を反映 (e-4966)
- feat(ms-141): 送信者側の監査 `beacon dm sent` を追加 (e-4966)
- Merge PR #618: feat(ms-139) 締切を L2 プリミティブ化し超過をサーバから能動通知
- Merge pull request #621 from kurogin23mech-source/ms-141-e4968-cross-user-preflight
- fix(ms-139): activity_cancel/update を verb ledger に登録 (e-4950 CI 修復)
- Merge pull request #619 from kurogin23mech-source/ms-127-e4971-cmd-trigger-split
- refactor(ms-141): PR #621 独立レビュー findings を反映 (e-4968)
- feat(ms-141): cross-user 誤送信に摩擦ゼロの client 事前警告を足す (e-4968)
- fix(ms-127): trigger split の monkeypatch mirror を追加テスト2本に + docstring 注記 (e-4971 CI 修復)
- fix(ms-139): 思想レビュー由来の締切 surface 2 件を修正 (e-4952/e-4953)
- Merge pull request #620 from kurogin23mech-source/ms-141-e4965-idempotent-default
- refactor(ms-141): PR #620 独立レビュー findings を反映 (e-4965)
- feat(ms-141): DM の事故的二重送信を client 側 recent-send ガードで冪等化 (e-4965)
- refactor(ms-127): commands.py の trigger auto-fire 一式を lib/cmd_trigger.py へ切り出す (e-4971)
- feat(ms-139): サーバ tick で締切超過を検知し claim 者セッションへ DM リマインド (e-4953)
- feat(ms-139): cockpit の期日超過活動表示と cancelled 除外を整合 (e-4954)
- feat(ms-139): session-start が締切超過 work item を毎回 surface (e-4952)
- Merge pull request #617 from kurogin23mech-source/ms-140-fork-c52a44
- feat(ms-139): beacon opportunity due で活動(activity)の期日超過も surface (e-4951)
- feat(ms-139): 活動(activity)を完了/取消/更新できる CLI を露出し status 語彙を整合 (e-4950)
- feat(ms-139): 開発 task に締切(deadline)フィールドを追加し CLI で設定可能に (e-4949)
- refactor(ms-140): 独立レビュー findings を反映 — notes 常時出力 + _notice 一本化
- feat(ms-139): 締切(deadline)の L2 engine を抽出し work item を同一規則で overdue 判定 (e-4948)
- fix(ms-140): bus send --json 出力を merge-safe にして DM 二重送信を構造で止める
- Merge pull request #615 from kurogin23mech-source/ms-127-e4871-app-router-projects-busdelivery
- refactor(ms-127): app.py の bus 配信 6 route を routers_projects へ切り出す (e-4871 PR3b)
- Merge pull request #614 from kurogin23mech-source/ms-127-e4871-app-router-projects-busgate
- fix(ms-127): route 順序回帰テストを version 非依存の TestClient 方式に (e-4871 PR3a CI 修復)
- refactor(ms-127): PR3a 独立レビュー由来の修正 + route 順序回帰テスト (e-4871 PR3a)
- refactor(ms-127): app.py の bus/dm gate 7 route を routers_projects へ切り出す (e-4871 PR3a)
- Merge pull request #613 from kurogin23mech-source/ms-127-e4871-app-router-projects-collab
- refactor(ms-127): 独立レビュー由来の 2 件を反映 (e-4871 PR2)
- fix(ms-127): map-drift の API 列挙に routers_*.py を追加 (e-4871 PR2 CI 修復)
- refactor(ms-127): app.py の /api/projects/* collab を routers_projects へ切り出す (e-4871 PR2/3)
- Merge pull request #612 from kurogin23mech-source/ms-127-e4871-app-router-projects-core
- fix(ms-127): test_purge_api の envelope-gate bypass を include_router 対応に (e-4871 PR1 CI 修復)
- refactor(ms-127): app.py の /api/projects/* core を routers_projects へ切り出す (e-4871 PR1/3)
- Merge pull request #611 from kurogin23mech-source/ms-127-e4870-app-router-treks
- refactor(ms-127): app.py の /api/treks/* を routers_treks へ切り出す (e-4870)
- Merge pull request #610 from kurogin23mech-source/ms-127-e4869-app-router-auth
- refactor(ms-127): auth router の _cli_pending を factory-local 化 + 境界テスト (e-4869 独立レビュー由来)
- refactor(ms-127): app.py の /api/auth/* を routers_auth へ切り出す (e-4869 完了)
- Merge pull request #609 from kurogin23mech-source/ms-127-e4869-app-router-admin
- refactor(ms-127): admin router に型付き注入 + 破壊的経路のテスト (e-4869 独立レビュー由来)
- refactor(ms-127): app.py の /api/admin/* を routers_admin へ切り出す (e-4869 B フェーズ)
- Merge pull request #608 from kurogin23mech-source/ms-127-e4869-app-router-orgs
- refactor(ms-127): orgs router に construction 型ガード + 注入経路テスト (e-4869 独立レビュー由来)
- refactor(ms-127): app.py の /api/orgs/* を routers_orgs へ切り出す (e-4869 B フェーズ)
- Merge pull request #607 from kurogin23mech-source/ms-127-e4869-app-router-me
- fix(ms-127): mount 検査を OpenAPI schema ベースに — FastAPI 版差の吸収 (e-4869 CI)
- fix(ms-127): me router 分割の CI 追従 — 環境依存テスト修正 + source 検査の移動先追従 (e-4869)
- refactor(ms-127): me router factory を型安全に (e-4869 独立レビュー由来)
- refactor(ms-127): app.py の /api/me/* を routers_me へ切り出す (e-4869 B フェーズ)
- Merge pull request #606 from kurogin23mech-source/ms-127-e4868-app-router-scaffold
- fix(ms-127): scaffold の stale-route 検査を source ベースに (e-4868 CI)
- docs(ms-127): routers_version の暗黙 lib/ 依存を明示 (e-4868 PR #606 レビュー由来)
- refactor(ms-127): app.py router 化の足場 — /api/version を切り出し型を確立 (e-4868 B フェーズ)
- Merge pull request #605 from kurogin23mech-source/ms-127-e4867-batch5-groupC-misc
- refactor(ms-127): lib→lib 依存を requires-cmd + 完全性 guard で契約化 (e-4867 PR #605)
- refactor(ms-127): bin/beacon の残り全 family を source 分割し dispatcher 化完遂 (e-4867)
- Merge pull request #604 from kurogin23mech-source/ms-127-e4867-batch4-sales-groupB
- refactor(ms-127): レビュー由来 polish — sales 再分割 + header 統一 (e-4867 PR #604)
- refactor(ms-127): bin/beacon の営業(group B) family を source 分割 (e-4867)
- Merge pull request #603 from kurogin23mech-source/ms-127-e4867-batch3-milestone-target
- refactor(ms-127): bin/beacon の milestone/target family を source 分割 (e-4867 群A phase3)
- Merge pull request #602 from kurogin23mech-source/ms-127-e4867-batch2-doc-log-retro-entry
- refactor(ms-127): requires seam を検証済み契約に + レビュー由来 polish (e-4867 PR #602)
- refactor(ms-127): bin/beacon の entry/log/retro/doc family を source 分割 (e-4867 群A phase2)
- Merge pull request #601 from kurogin23mech-source/ms-127-e4867-bin-beacon-split
- refactor(ms-127): 独立レビュー由来の family file テンプレ改善 (e-4867 PR #601)
- fix(ms-127): cli-drift checker を bin/lib/cmd_*.sh 追従に (e-4867 CI)
- refactor(ms-127): bin/beacon の task family を bin/lib/cmd_task.sh へ source 分割 (e-4867 B フェーズ pilot)
- Merge pull request #600 from kurogin23mech-source/ms-127-e4860-cmd-project-split
- refactor(ms-127): cmd_project split の独立レビュー polish 3件 (PR #600)
- refactor(ms-127): project family を lib/cmd_project.py へ切り出す (e-4860)
- Merge pull request #599 from kurogin23mech-source/ms-127-e4856-cmd-pr-split
- fix(ms-127): trigger テストを両 namespace patch で hermetic 化 (PR #599 CI)
- refactor(ms-127): cmd_pr split の独立レビュー polish 3件 (PR #599)
- refactor(ms-127): pr family を lib/cmd_pr.py へ切り出す (e-4856)
- Merge pull request #598 from kurogin23mech-source/ms-127-e4852-cmd-target-split
- refactor(ms-127): cmd_target split の独立レビュー polish 4件 (PR #598)
- refactor(ms-127): target family を lib/cmd_target.py へ切り出す (e-4852)
- Merge pull request #597 from kurogin23mech-source/ms-127-e4849-cmd-milestone-split
- refactor(ms-127): cmd_milestone split の独立レビュー polish 3件 (PR #597)
- refactor(ms-127): milestone family を lib/cmd_milestone.py へ切り出す (e-4849)
- Merge pull request #596 from kurogin23mech-source/ms-127-e4846-polish-timestamp-actor
- refactor(ms-127): cmd_doc / cmd_acquisition の timestamp・actor 一貫化 + 文言修正 (e-4838, e-4845)
- Merge pull request #595 from kurogin23mech-source/ms-127-e4839-cmd-acquisition-split
- refactor(ms-127): acquisition split の独立レビュー polish 2件 (PR #595 consensus)
- refactor(ms-127): acquisition family を lib/cmd_acquisition.py へ切り出す (e-4839)
- refactor(ms-127): acquisition split の foundation — 汎用 date/number ヘルパー昇格 + _today_iso 重複除去 (e-4839)
- Merge pull request #594 from kurogin23mech-source/ms-127-e4831-cmd-doc-split
- refactor(ms-127): doc split の抽出 artifact 2件を除去 (PR #594 独立レビュー consensus)
- refactor(ms-127): doc family を lib/cmd_doc.py へ切り出す (e-4831)
- refactor(ms-127): doc family split の foundation — 共有ヘルパーを commands_shared へ昇格 (e-4831)
- Merge pull request #593 from kurogin23mech-source/ms-127-e4824-trek-read-project
- fix(ms-127): trek reconcile の縮退経路を非サイレント化 (e-4824 独立レビュー consensus)
- fix(ms-127): trek local-mode reconcile の未定義 read_project() を load_project() に是正 (e-4824)
- Merge pull request #592 from kurogin23mech-source/ms-127-ai-commands-py-bin-beacon-server-app
- refactor(ms-127): PR #592 独立レビュー findings 反映 (e-4820)
- refactor(ms-127): trek family を lib/cmd_trek.py へ切り出す (e-4820)
- Merge pull request #591 from kurogin23mech-source/ms-127-ai-commands-py-bin-beacon-server-app
- refactor(ms-127): deploy family を lib/cmd_deploy.py へ切り出す (e-4815)
- Merge pull request #590 from kurogin23mech-source/ms-127-ai-commands-py-bin-beacon-server-app
- refactor(ms-127): PR #590 独立レビュー findings 反映 (e-4809)
- refactor(ms-127): retro family を lib/cmd_retro.py へ切り出す (e-4809)
- Merge pull request #589 from kurogin23mech-source/ms-127-ai-commands-py-bin-beacon-server-app
- refactor(ms-127): PR #589 独立レビュー findings 反映 (e-4803)
- refactor(ms-127): bus family を lib/cmd_bus.py へ切り出す (e-4803)
- Merge pull request #588 from kurogin23mech-source/ms-127-ai-commands-py-bin-beacon-server-app
- refactor(ms-127): operation family を lib/cmd_operation.py へ切り出す (e-4798)
- Merge pull request #587 from kurogin23mech-source/ms-127-ai-commands-py-bin-beacon-server-app
- docs(ms-127): PR #587 独立レビュー findings 反映 (orphan comment + fixture 注記, docs のみ)
- refactor(ms-127): sessions/push/claim family を各 cmd_<family>.py へ切り出す (e-4321)
- Merge pull request #586 from kurogin23mech-source/ms-127-ai-commands-py-bin-beacon-server-app
- refactor(ms-127): PR #586 独立レビュー findings 反映 — private helper 再エクスポート廃止 + orphan header 掃除
- refactor(ms-127): note/incident/issue/log family を各 cmd_<family>.py へ切り出す (e-4320)
- Merge pull request #585 from kurogin23mech-source/ms-127-ai-commands-py-bin-beacon-server-app
- docs(ms-127): PR #585 独立レビュー findings 反映 (dead-comment 掃除 + patch 注記, docs のみ)
- refactor(ms-127): task+entry family を lib/cmd_task.py へ切り出す (e-4319)
- Merge pull request #584 from kurogin23mech-source/ms-127-ai-commands-py-bin-beacon-server-app
- docs(ms-127): PR #584 独立レビュー findings 反映 (docstring/comment/style のみ)
- refactor(ms-127): org+member family を lib/cmd_org.py へ切り出す (e-4318)
- Merge pull request #583 from kurogin23mech-source/ms-127-ai-commands-py-bin-beacon-server-app
- docs(ms-127): 独立レビュー findings 反映 — _release_all の docstring を移動後の実態に修正 (PR #583)
- refactor(ms-127): session family を lib/cmd_session.py へ切り出す (e-4317b)
- refactor(ms-127): capability-scope checker を module 横断走査に拡張 (e-4317a)
- refactor(ms-127): commands_shared に cross-family 共有 helper を拡充 (e-4317 前提)
- refactor(ms-127): 共有 CLI helper を lib/commands_shared.py に抽出 (e-4316)
- Merge pull request #582 from kurogin23mech-source/ms-134-p2-l0-skill-fix
- docs(ms-134): scope-classify skill の L0 説明を台帳の不変条件に整合 (思想レビュー P2)
- Merge pull request #581 from kurogin23mech-source/ms-134-e4739-scope-propose
- fix(ms-134): PR #581 の AX/保守性 独立レビュー findings を反映 (e-4739)
- feat(ms-134): /beacon-scope-classify Skill — 層分類の人間確定ゲート (e-4739 part B)
- feat(ms-134): capability 分類提案の scaffold — checker --propose モード (e-4739 part A)
- Merge pull request #580 from kurogin23mech-source/ms-134-e4737-ledger-review-reclassify
- fix(ms-134): PR #580 の AX/保守性 独立レビュー findings を反映 (e-4737 part B)
- fix(ms-134): 台帳全数レビューで4件の誤分類を是正 (e-4737 part B)
- Merge pull request #579 from kurogin23mech-source/ms-134-e4737-collection-remediation
- fix(ms-134): PR #579 の AX/保守性 独立レビュー findings を反映 — session_fork 誤修正を撤回 (e-4737)
- feat(ms-134): 職種結合7件を人手レビューで判定 — 正当2件を台帳分離 + session_fork 修正 (e-4737)
- Merge pull request #578 from kurogin23mech-source/ms-134-e4738-ownership-axis
- fix(ms-134): PR #578 の AX/保守性 独立レビュー findings を反映 (e-4738)
- feat(ms-134): capability 台帳に所有軸を追加 — L3=職種 / L4=プロジェクト を CI 強制 (e-4738)
- Merge pull request #577 from kurogin23mech-source/ms-134-e4740-collection-coupling-check
- fix(ms-134): PR #577 の AX/保守性 独立レビュー findings を反映 (e-4740)
- feat(ms-134): checker が非列挙の職種結合 (data['milestones'] 直読み) を検知 (e-4740)
- Merge pull request #576 from kurogin23mech-source/ms-134-capability-l0-l1-beacon-l2-l3-public
- fix(ms-134): link-target エラー文言を既存契約に戻し回復手順を末尾追加 (CI 修正)
- fix(ms-134): PR #576 の AX/保守性レビュー findings を反映
- fix(ms-134): 思想レビュー #1 を反映 — 不変条件の対称化 + doc の sales 依存除去 (PR #575 follow-up)
- Merge pull request #575 from kurogin23mech-source/ms-134-capability-l0-l1-beacon-l2-l3-public
- fix(ms-134): AX+保守性 独立レビュー findings を反映 (PR #575)
- refactor(ms-134): account phase 導出の fallback を effective_phases に一本化 (e-4638)
- feat(ms-134): Skill 56本を L0〜L4 分類 + sales doc の end-to-end 回帰テスト (e-4709/e-4710/e-4711/e-4712)
- feat(ms-134): capability 共有スコープ台帳 L0〜L4 + 依存不変条件の機械強制 (e-4719/e-4709/e-4721)
- feat(ms-134): doc 記録を occupation 層の抽象に寄せ dev 具象依存を構造的に断つ (e-4720)
- Merge pull request #574 from kurogin23mech-source/ms-119-review-gate-polish-e4597
- feat(ms-119): task↔SPEC 矛盾の裁定基準を attainment gate に追加 (e-4597)
- revert(ms-119): drop CI-side judge (approach A), keep session-driven gate (e-4143)
- feat(ms-119): run the independent review judge in CI (e-4143)
- Merge pull request #573 from kurogin23mech-source/ms-105-release-vps-followthrough-e4694
- fix(ms-105): release.yml を VPS 移行に追従 — 死んだ Cloud Run fanout を撤去し手動VPSデプロイ案内へ (e-4694)
- docs(release): update README/CHANGELOG for v0.61.0
- chore(release): bump formula to 0.61.0

## [v0.61.0] - 2026-07-30

- Merge pull request #572 from kurogin23mech-source/ms-104-mapmaint-e3342
- Merge pull request #564 from kurogin23mech-source/ms-133-profession-front-door-e4648
- fix(ms-133): onboarding_plan を verb ledger に分類登録 (e-4648)
- Merge pull request #567 from kurogin23mech-source/ms-133-cloud-verb-parity-e4649
- Merge pull request #571 from kurogin23mech-source/ms-133-windows-subverb-backfill-e4643
- Merge pull request #570 from kurogin23mech-source/ms-133-release-drift-gate
- Merge pull request #569 from kurogin23mech-source/ms-133-setup-reframe-e4671
- Merge pull request #568 from kurogin23mech-source/ms-133-sales-skill-canonical-e4667
- Merge pull request #566 from kurogin23mech-source/ms-133-frontend-dist-drift-e4409
- Merge pull request #565 from kurogin23mech-source/ms-133-beacon-log-profession-e4650
- feat(ms-104): 全貌マップ reconcile の forcing function を出荷境界へ再配置 (e-3342)
- Merge pull request #562 from kurogin23mech-source/ms-133-cli-subverb-parity-e4642
- fix(ms-133): init --profession が inherited BEACON_PROFESSION env を clobber する回帰を修正 (e-4648)
- ci(ms-133): release に strict drift ゲートを追加 — Windows drift を出荷させない (e-4682)
- docs(ms-133): beacon setup を「手動フォールバック」に役割縮小 (e-4671)
- feat(ms-133): 営業 Skill 14本を canonical 化して Codex plugin に同梱 (e-4667)
- feat(ms-133): cloud upload-initial / migrate-from-local を Windows dispatch に移植 (e-4649 Part A)
- test(ms-133): desktop/dist が build 出力と一致することを保証する drift 検知 (e-4409)
- fix(ms-133): beacon-log を職種対応 — milestone 無しの営業 project で失敗しない (e-4650)
- feat(ms-133): setup wizard に profession 対話 + init 後の Skill 再install (e-4648 face2)
- feat(ms-133): beacon-init/vision Skill を plan 描画駆動にする (e-4648/e-4408 render 側)
- feat(ms-133): profession front door — init --profession + descriptor-driven onboarding plan (e-4648/e-4408)
- feat(ms-133): Windows/pipx に職種クリティカル sub-verb を backfill (e-4643)
- feat(ms-133): CLI drift checker に bash↔Python sub-verb parity 検査を追加 (e-4642)
- Merge pull request #561 from kurogin23mech-source/ms-129-sales-phase-list-e4405
- refactor(ms-129): 独立レビュー反映 — effective_phases 抽出 + per-funnel source (e-4405)
- fix(ms-129): 営業 phase list が「not a sales project」誤表示 → 組み込みデフォルトを明示表示 (e-4405)
- Merge pull request #560 from kurogin23mech-source/ms-95/cloud-push-pull-dispatch-drift-e4629
- fix(ms-95): dispatch.py の user 向け cloud push/pull を撤去し bash と統一 (e-4629)
- Merge pull request #559 from kurogin23mech-source/ms-132-fork-5149d2
- fix(ms-132): #e-4623 独立2体レビュー(AX+保守性/sonnet)反映 — PR #559
- fix(ms-132): #e-4623 アタックリストの最終接触日を接触フローで自動記録
- Merge pull request #558 from kurogin23mech-source/ms-132-fork-5149d2
- fix(ms-132): #e-4562/#e-4507 独立2体レビュー(AX+保守性/sonnet)反映 — PR #558
- feat(ms-132): #e-4562 営業Web UIに顧客獲得(施策)の閲覧タブを追加 — アタックリスト打診フェーズ進捗を可視化
- fix(ms-132): #e-4507 PR #556 merge後レビュー所見の hardening (#1 DRY / #3 list filter)
- Merge pull request #556 from kurogin23mech-source/ms-132-fork-5149d2
- Merge pull request #557 from kurogin23mech-source/ms-105-deploy-marker-e-4607
- fix(ms-105): 独立レビュー(AX+保守性)の findings 反映 — deploy-health 監視 (e-4607)
- fix(ms-132): #e-4507 独立2体レビュー(AX+保守性/sonnet)反映 — delete 監査ゲート統一ほか
- fix(ms-105): deploy-health 監視の基準を main HEAD→deployed-prod マーカーへ (e-4607)
- feat(ms-132): #e-4507 Acquisitionライフサイクル整備 — observing除去 + 打ち切りは削除 + 一連e2e
- Merge pull request #555 from kurogin23mech-source/ms-132-fork-5149d2
- Merge pull request #554 from kurogin23mech-source/ms-132-e4506
- Merge pull request #553 from kurogin23mech-source/ms-132-fork-5149d2
- fix(ms-132): 独立2体レビュー(AX+保守性)反映 — リード転換の堅牢化 (PR #554)
- feat(ms-132): リード転換 — 返信あり/アポの行を商談へ引き上げ (e-4506)
- fix(ms-132): 独立2体レビュー(AX+保守性)反映 — 返信配線の堅牢化 (PR #553)
- Merge pull request #551 from kurogin23mech-source/ms-119-capability-ax-ai-target-pr-ax-instance
- feat(ms-132): 返信監視をアタックリスト行に配線 — 連絡済→返信あり+通知 (e-4505)
- Merge pull request #552 from kurogin23mech-source/ms-128-wave8-4a4ccc
- fix(ms-119): #551 独立3体レビュー(AX/保守性/思想)由来 — backlog disposition ゲートの hardening (e-4579)
- fix(ms-128): PR#552 独立レビュー反映 — gate↔表 drift ガード + 回復コマンド明示 + skill trim
- feat(ms-128): executor/leader に状態機械の正しい駆動を Skill で強制 (e-4282/e-4283)
- Merge pull request #550 from kurogin23mech-source/ms-132-fork-5149d2
- feat(ms-119): 目的達成レビューに backlog disposition ゲートを追加 (e-4579)
- feat(ms-128): 状態遷移表を SPEC v2 に忠実化 — working→user_review 辺を除去 (e-4373 + e-4574)
- fix(ms-132): 独立3体レビュー(AX+保守性+思想)反映 — 承認境界を強化 (PR #550)
- feat(ms-128): Trek scope CLI 出力の語彙を slot→target に統一 (e-4363 / AC4)
- feat(ms-132): 一括連絡の承認境界 — dry-run→人間1confirm→送信記録 (e-4504)
- Merge pull request #548 from kurogin23mech-source/ms-132-fork-5149d2
- Merge pull request #549 from kurogin23mech-source/ms-128-wave8-4a4ccc
- fix(ms-128): PR#549 独立再レビュー(AX/保守性)反映 — divert 表示の対称化 + dead 定数除去
- fix(ms-132): 独立2体レビュー(AX+保守性/sonnet)由来の反映 (PR #548)
- fix(ms-128): 独立3体レビュー反映 — 完遂ゲートの穴を塞ぐ (P1/A4 + AX/保守性指摘)
- feat(ms-132): 条件クエリで未接触Accountを抽出しアタックリストへ一括登録 (e-4503)
- Merge pull request #547 from kurogin23mech-source/ms-132-fork-5149d2
- feat(ms-128): AC12 クロスインスタンス相互ブロックの e2e + 注入可能な時計 (受入条件12)
- fix(ms-132): 独立2体レビュー(AX+保守性/sonnet)由来の反映 (PR #547)
- feat(ms-128): 完遂ゲートを attainment mode 化 — leader_review→user_review を全met+実行者外に固定 (e-4386)
- Merge pull request #546 from kurogin23mech-source/ms-131-writepath-hardening
- feat(ms-132): 打診フェーズ funnel を設定可能な3本目の funnel に (e-4502)
- fix(ms-131): 独立レビュー(AX+保守性/sonnet)反映 — 側門ガードの hardening (PR #546)
- fix(ms-131): table-doc の書き込み側門を封鎖 — doc update --content を default-deny (e-4544)
- feat(ms-132): アタックリスト正準スキーマ + 施策紐づけ CLI (e-4501)
- Merge pull request #545 from kurogin23mech-source/ms-128-wave8-4a4ccc
- fix(ms-128): CI 緑化 — verb ledger 登録 + post_bus_event stub を新 kwargs に追従
- Merge pull request #544 from kurogin23mech-source/ms-131-fork-5ab06b
- fix(ms-128): Wave8 独立2体レビュー(AX+保守性)指摘を反映 (e-4289/e-4374)
- test(ms-131): table-doc 統合回帰 e2e + 発見した detach バグ修正 (e-4499)
- feat(ms-131): Web UI で table-doc を表描画（閲覧専用）(e-4498)
- fix(ms-131): doc table の5 verb を Q/R/B/C verb ledger に分類 — CI blocker (PR #544)
- feat(ms-128): leader_review verdict 集合を halt_reason で分岐 (AC7完成/e-4374)
- Merge pull request #543 from kurogin23mech-source/ms-126-review-fixes
- fix(ms-131): 独立レビュー(AX+保守性/sonnet)由来の反映 — table-doc CLI hardening (PR #544)
- test(ms-126): Fix#1 波及 — 対話 reopen-prompt fixture を機械セッション明示宣言に直す
- docs(ms-126): 保守性レビュー反映 — session-kind 双子ヘルパーの相互参照を追加
- feat(ms-128): bus send にべき等再送を露出 — --client-event-id/--retry + stdout純化テスト (AC10/e-4289)
- fix(ms-126): AXレビュー反映 — update priority を Optional化+untriaged を状態非依存で拒否
- feat(ms-131): table-doc を任意 target に紐づけ + 付け外し (e-4497)
- fix(ms-126): 思想レビュー反映 — CLI人間ゲートの既定オープン穴を TTY 推論で閉じる
- Merge pull request #542 from kurogin23mech-source/ms-128-wave7-4a4ccc
- feat(ms-131): 行操作 CLI — doc table create/add-row/set-cell/rm-row/show (e-4496)
- chore(ms-128): Wave7 skill 変更を codex plugin コピーに反映 (build-codex-plugin-skills)
- fix(ms-128): Wave7 独立2体レビュー(AX+保守性)指摘を全反映 (e-4281/e-4370)
- feat(ms-131): 列の型検査 — number/date/bool 流用 + ref/enum/text 追加 (e-4495)
- Merge pull request #541 from kurogin23mech-source/ms-126-fork-8a0f81
- feat(ms-128): Wave7 — executor は端末の人間に聞かない + 完遂 handoff/思想レビュー境界 (e-4281/e-4370)
- feat(ms-131): table-doc core データモデル — format:table + 列/行/行ごと追記履歴 (e-4494)
- refactor(ms-126): Maint#1 反映 — update 経路の priority 検証を単一source helper に戻す
- fix(ms-126): 独立2体レビュー(AX+保守性/fable)指摘を反映 — 回復路のread-modify-write穴 + guard硬化
- Merge pull request #540 from kurogin23mech-source/ms-128-fork-4a4ccc
- fix(ms-128): 独立2体レビュー(AX+保守性/fable)由来の hardening (Wave6/e-4368)
- feat(ms-126): #e-4223 残半分 — cli-drift ガードに bash↔python flag parity 検査
- refactor(ms-126): #e-4225 issue_import の untriaged stamp を単一 source helper に一本化
- feat(ms-126): #e-4224 untriaged 回復経路を全 surface で完全化 + 契約テスト
- fix(ms-128): 復旧経路を take-over に正す + drain/graceful-degradation 固め (Wave6/e-4368 chunk3)
- feat(ms-128): リーダー halt を server tick で user へ escalate (Wave6/e-4368 chunk2)
- feat(ms-128): リーダー halt 検知 (queue 非drain) (Wave6/e-4368 chunk1)
- Merge pull request #539 from kurogin23mech-source/ms-126-untriaged-recovery
- Merge pull request #538 from kurogin23mech-source/ms-128-fork-4a4ccc
- refactor(ms-126): #539 独立レビュー由来 — dead help= 除去 + comment 実態化 + test 整理
- fix(ms-128): 独立2体レビュー(AX+保守性/fable)由来の構造 hardening (Wave5/e-4365)
- feat(ms-126): --untriaged の env 配線を getattr→直接参照で fail-fast (e-4226)
- feat(ms-126): dispatch.py の --priority に choices/help + core parity 検査 (e-4223 一部)
- fix(ms-128): trek_block/trek_blockers を Q/R/B/C verb 台帳に分類 (Wave5/e-4365)
- feat(ms-128): beacon trek block/blockers CLI + endpoint (Wave5/e-4365 chunk5)
- feat(ms-128): block reconcile を server tick に配線 + leader digest に surface (Wave5/e-4365 chunk4)
- feat(ms-128): AND 自動解除 + rollback + 動的循環再検査 (Wave5/e-4365 chunk3)
- feat(ms-128): blocker edge 台帳 + 書き込み時循環拒否 (Wave5/e-4365 chunk2)
- feat(ms-128): block を Trek 状態機械に追加 (Wave5/e-4365 chunk1)
- feat(ms-119): beacon-review-uc のギャップ発見チェックリストを 10→12 に同期 (e-4406)
- Merge pull request #537 from kurogin23mech-source/ms-128-wave4c-executor-waiting
- refactor(ms-128): #537 独立レビュー由来 — recency の stall マスク穴を塞ぐ
- feat(ms-128): executor-waiting + commit recency を leader digest に surface (Wave4c/e-4307)
- feat(ms-128): build_working_targets_recency helper (Wave4c/e-4307 wip1)
- Merge pull request #536 from kurogin23mech-source/ms-128-wave4b-leader-observability
- refactor(ms-128): #536 独立レビュー由来 — leader 発火判断を純関数化
- feat(ms-128): leader-digest heartbeat で silent stall を可視化 (Wave4b / e-4284)
- Merge pull request #533 from kurogin23mech-source/ms-128-wave4-two-layer-tick
- refactor(ms-128): #533 独立レビュー由来 — 二層 tick の状態分割を正典に集約
- Merge pull request #535 from kurogin23mech-source/ms-111-fork-51ea33
- Merge pull request #534 from kurogin23mech-source/ms-114-fork-077bbc
- feat(ms-111, e-3621): master linking を server ingest に配線 (AC1/AC2, flag-gated)
- Merge origin/main into ms-114-fork-077bbc (post #532)
- feat(ms-114): backend authoring を principal の work-unit scope に接続 (e-3745)
- feat(ms-128): 二層 tick — 実行 tick を leader_review で止める (Wave4 / e-4287)
- test(ms-114): report seam の出力契約+local fallback 回帰を整備 (e-3744, AC6)
- fix(ms-114): master_sync_drain を verb 台帳に分類 (AC1) — main CI 復旧
- Merge pull request #531 from kurogin23mech-source/ms-128-wave3-done-removal
- Merge pull request #532 from kurogin23mech-source/ms-114-fork-077bbc
- feat(ms-114): issue_import を report→server-author の継ぎ目に移管 (e-3743 intake 第一歩)
- fix: master_sync_drain verb を Q/R/B/C 台帳に分類 (main CI 復旧)
- Merge remote-tracking branch 'origin/main' into ms-128-wave3-done-removal
- refactor(ms-128): 独立レビュー(AX+保守性)由来の drift 修正 — 単一真実源化
- Merge pull request #530 from kurogin23mech-source/ms-114-fork-077bbc
- feat(ms-128): done を Trek 状態機械から除去し user_review で打ち止め (Wave3 / 方針5)
- feat(ms-114): commit authoring を report→server-author の継ぎ目に再ホーム (e-3742 第一スライス)
- Merge pull request #529 from kurogin23mech-source/ms-111-go-live-prep
- refactor(ms-111): レビュー由来 — 未配線 helper script 除去 + マーカー命名を自己記述化
- Merge pull request #525 from kurogin23mech-source/ms-128-trek-ai-stamp-2026-07-27-dogfood
- revert(ms-111, e-4399): drain の periodic 配線を session-start から外す
- feat(ms-111, e-4399): master-sync outbox を操作非依存の定期経路 (session-start) で drain
- docs(ms-111, e-4360): master_binding を experimental / 意図的未配線と明示
- Merge remote-tracking branch 'origin/main' into ms-128-trek-ai-stamp-2026-07-27-dogfood
- Merge pull request #527 from kurogin23mech-source/ms-111-identity-l1-semantic-layer
- Merge pull request #526 from kurogin23mech-source/ms-126-ms-triage-default
- Merge main (transcript drift test fix) into ms-111-identity-l1-semantic-layer
- Merge main (transcript drift test fix) into ms-126-ms-triage-default
- Merge pull request #528 from kurogin23mech-source/fix-transcript-source-drift-test
- fix(ms-107): transcript source drift test を散文化した skill doc に追従 (main CI 復旧)
- feat(ms-128): halt sweep を server tick に配線 — Wave 2 完了 (方針6/e-4309)
- feat(ms-128): halt sweep + working→leader_review 強制遷移 (方針6/e-4309 lib orchestration)
- fix(ms-128): #525 独立レビュー由来の実 drift 修正 (単一真実源 + help drift + 命名) e-4389
- feat(ms-126, e-4222): untriaged を機械経路限定にし人間の優先度必須バイパスを構造的に塞ぐ
- feat(ms-111, e-4355): master-sync emit 失敗の lost-edit を outbox+pending マーカーで塞ぐ
- Merge branch 'main' of https://github.com/kurogin23mech-source/beacon
- feat(ms-128): per-target halt 機械検知 core (方針6 e-4367 lib) + skill parity 同期
- feat(ms-128): tick 文面を前進フレーム+telos に、待機フォールバック廃止 (方針2 e-4364)
- feat(ms-128): trek-pulse skill を前進フレーム4択に — no-op(待機)除去+telos注入 (方針1/2 agent面)
- feat(ms-128): tick 応答を型付き分類する — 待機(no-op/空)を no-response に降格 (方針1 e-4372 lib 層)
- Merge pull request #524 from kurogin23mech-source/ms-106/opp-modal-wide-meeting-readability
- fix(ms-106): 営業カンバンの商談モーダルを広げ面談まとめの縦長を解消 (e-4381)
- feat(ms-128): Trek の Target を target-entity 限定に — task slot を親 MS へ read-time migrate (方針3 v2.1)
- Merge ms-107-sales-vocab-cleanup: 営業skill5本の内部語彙を営業パーソン向けに統一 (レビュー由来 e-4375〜e-4379)
- docs(ms-107): 営業skill5本の内部語彙を営業パーソン向けに統一 (レビュー由来 e-4375〜e-4379)
- Merge pull request #523 from kurogin23mech-source/ms-111-e3623-cross-instance
- test(ms-111): cross-instance 検証 — 同 org の 2 インスタンスが同一 Account を共有 (e-3623)
- Merge pull request #522 from kurogin23mech-source/ms-111-e3622-chunk2b
- feat(ms-111): inbound fan-out を consumer に配線 (master 変更→org projections、e-3622 chunk2b part2)
- feat(ms-111): inbound sync の lib core — master name→投影 cache write-back (e-3622 chunk2b part1)
- Merge pull request #521 from kurogin23mech-source/ms-111-e3622-chunk2a
- test(ms-111): master-sync consumer の server 統合 test (e-3622 chunk2a)
- feat(ms-111): master-sync outbound write-through を配線 (CLI emit + server authz consumer, e-3622 chunk2a part2)
- feat(ms-111): master-sync の producer payload + server consumer core (e-3622 chunk2a part2 lib)
- feat(ms-111): 投影 rename の master write-through lib core (e-3622 chunk2a part1)
- Merge pull request #520 from kurogin23mech-source/ms-111-e3622-chunk1
- feat(ms-111): マスター identity の org 境界を read/write 両側で fail-closed に (e-3622 chunk1)
- Merge pull request #519 from kurogin23mech-source/ms-111-fork-77200b
- refactor(ms-111): chunk2b の独立 review 指摘を反映 (AX + maintainability, e-3621)
- Merge pull request #518 from kurogin23mech-source/ms-111-fork-77200b
- Merge pull request #517 from kurogin23mech-source/ms-118-fork-34f176
- feat(ms-111): 投影 Account/Contact の read を master resolver 経由に一本化 + 作成 seam (e-3621 part2 後半 chunk2b)
- feat(ms-118): 組織の俯瞰 UI (read-only) — 誰がどの project に参加しているか一望 (e-4236 slice2)
- Merge remote-tracking branch 'origin/main' into ms-118-fork-34f176
- test(ms-118): end-to-end 受入検証 — org 作成→招待→参加割当→開示ゲート (e-4237)
- Merge pull request #516 from kurogin23mech-source/ms-111-fork-84558f
- feat(ms-111): server 側マスター adapter の橋渡し (e-3621 part2 後半 chunk2a)
- Merge pull request #515 from kurogin23mech-source/ms-111-fork-84558f
- Merge pull request #514 from kurogin23mech-source/ms-118-e4236-overview
- feat(ms-111): 投影の読み出しをマスター経由に (e-3621 part2 後半 chunk1)
- feat(ms-118): org 俯瞰の集約 API — read-only UI のデータ層 (e-4236 slice 1)
- Merge pull request #512 from kurogin23mech-source/ms-114-report-request
- Merge pull request #513 from kurogin23mech-source/ms-111-fork-84558f
- refactor(ms-114): 独立 AX+保守性レビュー #512 の指摘を反映 (e-3740/e-3741)
- fix(ms-111): resolve_by_external_ref を org-scoped に (leader review #513)
- Merge remote-tracking branch 'origin/main' into ms-111-fork-84558f
- Merge pull request #511 from kurogin23mech-source/ms-118-e4242-windows-parity
- Merge pull request #510 from kurogin23mech-source/ms-118-e4235-external-guest
- feat(ms-111): 投影→マスター参照層 (e-3621 part2 前半)
- feat(ms-114): CLI verb Q/R/B/C live 台帳 + 融着 seam (e-3740)
- feat(ms-118): beacon org を Windows/pipx 経路にも配線 — bin/beacon と parity (e-4242)
- feat(ms-114): report/request プリミティブ + 報告スキーマ (e-3741)
- feat(ms-111): project ごとのマスター束縛宣言 (e-3621 part1)
- feat(ms-118): 外部ゲストの可視化 — member list で org 非所属の参加者を明示 (e-4235)
- Merge remote-tracking branch 'origin/main' into ms-111-fork-84558f
- Merge pull request #509 from kurogin23mech-source/ms-118-fork-fa5731
- feat(ms-111): マスター store の backend 登録 + 汎用プリミティブ (e-3620)
- feat(ms-111): マスター identity の adapter 契約 + Beacon-default 実装 (e-3620)
- feat(ms-118): org 削除/member削除の owner-only ガード実配線 + beacon org delete (e-4234)
- feat(ms-118): project re-home — org 所属リンク張替え + 開示の即時再評価 (e-4233)
- feat(ms-111): 薄いマスター identity schema を確定 (e-3619)
- Merge pull request #508 from kurogin23mech-source/ms-118-e4232-org-invite
- fix(ms-118): 独立AX/保守性レビュー #508 の指摘を反映 (add-only + role値域 + 命名対称)
- feat(ms-118): org invite / remove-member — 所属のみ・アクセス非付与 (e-4232)
- Merge pull request #507 from kurogin23mech-source/ms-118-beacon-org-cli-project-ui
- fix(ms-118): 独立AX/保守性レビュー #507 の指摘6件を反映 (silent-failure を構造で塞ぐ)
- feat(ms-118): beacon org CLI 骨格 (create/list/show) + org store 到達路 (e-4231)
- Merge pull request #506 from kurogin23mech-source/ms-113-organization
- fix(ms-113): 独立AX/保守性レビュー #506 の指摘を反映 (seam の契約を構造で閉じる)
- Merge pull request #505 from kurogin23mech-source/ms-126-ms-triage-default
- fix(ms-126): AX/保守性レビュー #505 の指摘5件を反映 (forcing function の整合性)
- feat(ms-126): 優先度必須化の Skill 波及を塞ぐ (init/archaeology/log/dispatch/review-run)
- feat(ms-126): wire untriaged through dispatch/API + tests + skill docs
- feat(ms-126): mandatory priority + untriaged sentinel + backlog trigger
- feat(ms-113): backend サービス identity 層 + ms-114 接続 seam を定義 (e-3736)
- docs(release): update README/CHANGELOG for v0.60.4
- chore(release): bump formula to 0.60.4

## [v0.60.4] - 2026-07-26

## [v0.60.3] - 2026-07-23

## [v0.60.2] - 2026-07-23

## [v0.60.1] - 2026-07-23

## [v0.59.4] - 2026-07-21

## [v0.59.3] - 2026-07-19

## [v0.59.2] - 2026-07-17

## [v0.59.1] - 2026-07-17

## [v0.60.0] - 2026-07-17

- Merge pull request #442 from kurogin23mech-source/ms-108-profession-gate
- feat(ms-108): skill install を profession でゲート — dev に営業スキルを入れない (e-3364)
- docs(release): update README/CHANGELOG for v0.59.0
- chore(release): bump formula to 0.59.0

## [v0.59.0] - 2026-07-17

- Merge pull request #441 from kurogin23mech-source/ms-109-1-target-class
- feat(ms-109): 残る task/activity の状態判定・語彙を work_model に寄せる (e-3559 reader 仕上げ)
- Merge pull request #440 from kurogin23mech-source/ms-109-1-target-class
- feat(ms-109): status --json / 出力ビルダの Target ラベル読みを work_model 経由に (e-3559 reader 継続)
- Merge pull request #439 from kurogin23mech-source/ms-109-1-target-class
- feat(ms-109): 開発インスタンスも work_model 経由に載せ替え — Target ラベル読み + open/done 判定を基底アクセサへ (e-3559 wiring)
- feat(ms-109): 営業インスタンスを work_model 経由に載せ替え開始 — Target ラベル読み + done 判定を基底アクセサへ (e-3559 wiring)
- feat(ms-109): work_model.py — 職種非依存の Target/WorkItem/Evidence 正準スキーマ + tolerant アクセサ (e-3559 expand 段)
- Merge pull request #438 from kurogin23mech-source/fix/ms-110-e3613-consent-claim-signing
- fix(ms-110): recipient_confirmed consent claim を署名前に含め署名破壊を解消 (e-3613)
- Merge pull request #437 from kurogin23mech-source/ms-106-gate-anchor-fix
- refactor(ms-106): 商談の「ステータス」表示を削除 — phase 派生で参照ゼロの冗長 (UI FB)
- feat(ms-106): 商談リスト/カンバン行にも前進ゲート状態 chip を表示 (UI FB)
- fix(ms-106): 面談確定時に前進ゲートの発火源(anchor)を紐づける — 直接予約/移行ゲートの穴を塞ぐ (e-3583 fix)
- Merge pull request #436 from kurogin23mech-source/ms-106-advance-gate
- feat(ms-106): 商談詳細 UI に前進ゲートを表示＋完了フィルタに終了面談/done ゲートを含める
- feat(ms-106): 「前進ゲート(advance gate)」の呼称をCLIに一貫適用 (e-3584)
- feat(ms-106): 営業スキルを前進ゲートの発火モデルに載せ替え (e-3583 後半・スキル適合)
- feat(ms-106): フェーズ入場で seed した面談を前進ゲートの発火源に紐づける (e-3583 前半・構造配線)
- feat(ms-106): 商談フェーズに「前進の枠組み(macro-frame)」説明文を持たせAIに進行の frame を刷り込む (e-3582)
- feat(ms-106): 遷移判定の発火を前進ゲートの紐づけ work-item 完了に一本化・transition_signal 撤去 (e-3581)
- feat(ms-106): 遷移日・フェーズ履歴を商談から前進ゲートへ畳む＋既存データ移行 (e-3580)
- feat(ms-106): 前進ゲート(advance gate)エンティティとライフサイクルを新設 (e-3579)
- Merge pull request #435 from kurogin23mech-source/ms-106-meeting-seed
- feat(ms-106): 面談を予定未定で seed → 確定時に同レコード update、重複を根絶 (e-3548)
- Merge pull request #434 from kurogin23mech-source/ms-106-ui-skill
- feat(ms-106): 活動・証跡に created_in_phase (生誕フェーズ) を set-once で刻む (e-3555)
- feat(ms-106): 誤起票した証跡の取消・付け替え primitive を追加 (e-3537)
- Merge pull request #433 from kurogin23mech-source/ms-109-1-target-class
- feat(ms-109): 基底の不変プリミティブ work_base.py を切り出す (e-3558)
- Merge pull request #432 from kurogin23mech-source/ms-106-sales-followups
- feat(ms-106): 商談詳細に「完了を隠す」フィルタと活動配下 comm の折りたたみを追加
- Merge pull request #431 from kurogin23mech-source/ms-106-sales-followups
- feat(ms-106): 商談詳細に面談(Meeting, mtg-)セクションを追加 (e-3547)
- Merge pull request #430 from kurogin23mech-source/ms-106-sales-followups
- feat(ms-106): やり取り(Communication) 行に「詳細」トグルを追加 (e-3544 UI半)
- Merge pull request #429 from kurogin23mech-source/ms-106-sales-followups
- feat(ms-106): 商談詳細で Communication を活動配下にネスト表示・型/ID/出典を明示 (e-3540/e-3541/e-3542 UI)
- feat(ms-106): 返信ウォッチャーの quiet hours 制約を撤廃
- Merge pull request #428 from kurogin23mech-source/ms-106-dogfood-fixes
- fix(ms-106): Codex plugin の session-start コピーを再生成 (e-3500)
- fix(ms-106): session-start の canonical shared copy をパス修正に追従 (e-3500)
- fix(ms-106): 手動フェーズ移動でも標準活動を seed し全経路を揃える (e-3502)
- feat(ms-106): 返信ウォッチャーを回す Operation を ensure する (e-3504 Phase 2)
- fix(ms-106): Communication を commit↔task と一貫して入れ子化 + UI 描画 (e-3503)
- feat(ms-106): 日程調整のお作法を capability に紐付け — 3枠統一 + カレンダー仮押さえ (e-3499)
- feat(ms-106): 営業メールのお作法 + 送信の二重レコード解消 (e-3498, e-3505)
- feat(ms-106): 商談をフェーズで起票すると標準活動が自動で並ぶ (e-3502)
- feat(ms-106): Operation の発火先 Skill を per-Operation 指定可能に (e-3504 Phase 1)
- fix(ms-106): split layout で Skill のスクリプトパスが壊れる問題を修正 (e-3500)
- Merge pull request #425 from kurogin23mech-source/feat/ms-107-meeting-detect
- Merge pull request #423 from kurogin23mech-source/feat/ms-107-communication
- Merge pull request #426 from kurogin23mech-source/ms-110-fork-f879de
- fix(ms-110): P1 — 同一ユーザーの cross-project DM が 403 で全滅する穴を塞ぐ (e-3492)
- Merge pull request #424 from kurogin23mech-source/ms-110-fork-f879de
- feat(ms-107): Operation を server tick 発火対象に opt-in する CLI (有効化 gap 解消) (e-3461)
- feat(ms-107): D 一括取込 / A 終了ワークフロー / F 横断コックピット の Skill (e-3436, e-3435, e-3373)
- feat(ms-107): E 返信ウォッチャー — watch モデル + 検知 Skill (tick の2人目の利用者) (e-3437)
- refactor(ms-107): 定期tickを target 非依存の primitive に一般化 (Operation 専用を解体) (e-3461)
- test(ms-110): CLI 送信 → サーバ backstop の end-to-end seam テスト
- feat(ms-110): /beacon-dm-send が cross-project 送信で確認フラグを出す (e-3445 Skill 半分)
- feat(ms-110): CLI が宛先確認 claim を envelope に載せる (e-3445 CLI 半分)
- feat(ms-107): 終了検知を trek tick に相乗り発火 — server 配線 (C chunk 3b) (e-3461)
- chore(ms-110): PreToolUse hook を棚上げ、サーバ backstop を唯一の門番に (e-3444 shelve)
- feat(ms-110): PreToolUse hook で cross-user DM 直叩きを deny (e-3444)
- feat(ms-107): server-fired Operation の cadence pure logic (C chunk 3a) (e-3434)
- feat(ms-107): 終了検知の CLI (meeting ended) + 検知 Skill (C 実行側) (e-3434)
- feat(ms-110): サーバ側 cross-user consent backstop (e-3443)
- feat(ms-107): ミーティング終了検知の pure コア scan_ended_meetings (C 土台) (e-3434)
- feat(ms-107): off-channel のやり取りを自由記述 channel + 報告 Skill で記録 (e-3454)
- feat(ms-107): Communication を Activity/Nurturing にも紐づけ可能に (Commit→Task 対称) (e-3451)
- feat(ms-110): sender-side cross-user DM consent gate データモデル (e-3442)
- feat(ms-107): Meeting エンティティ = 予定確定で遷移日+カレンダー+識別IDを束ねる (B) (e-3433)
- feat(ms-107): Communication エンティティ = 営業の Commit (model + CLI + 商談ボード UI) (e-3432)
- Merge pull request #422 from kurogin23mech-source/feat/ms-106-sales-fb9
- fix(ms-106): 固定 UI ラベルを英語統一 (活動→Activity / ナーチャリング→Nurturing) + 商談モーダルの「活動」重複を削除 (e-3394)
- Merge pull request #421 from kurogin23mech-source/feat/ms-106-sales-fb8
- fix(ms-106): Account の「詳細」ボタンと「リード」フェーズタグのデザインを差別化 (e-3394)
- fix(ms-106): 担当絞り込みがメンバー未取得で常に「すべて」だけになるバグを修正 (案Y) (e-3394)
- Merge pull request #420 from kurogin23mech-source/feat/ms-106-sales-fb7
- feat(ms-106): Account タブにも担当絞り込み + 「商談」タブ名を Opportunity に (e-3394)
- feat(ms-106): 担当絞り込みをプロジェクトメンバー由来に (案A) — 無関係ユーザーを出さない (e-3394)
- Merge pull request #419 from kurogin23mech-source/feat/ms-106-sales-fb6
- feat(ms-106): 遷移日ラベル削除 + Account を展開(ナーチャリング)/詳細ボタン(モーダル)に再構成 (e-3394)
- Merge pull request #418 from kurogin23mech-source/feat/ms-106-sales-fb5
- feat(ms-106): 商談個別の見込み売上を表示 + 全体見込みを Objective 下に改行配置 (e-3394)
- Merge pull request #417 from kurogin23mech-source/feat/ms-106-sales-fb3
- feat(ms-106): 見込み売上（加重パイプライン）+ フェーズ成約率 + 商談金額 + メンバー目標売上/進捗 (e-3394)
- feat(ms-106): 営業 target の CLI + UI — 担当ユーザー / Nurturing / 担当絞り込み / account rename (e-3350, e-3394)
- feat(ms-106): 営業 target のモデル拡張 — 担当ユーザー / Nurturing entity / 顧客フェーズ連動 (e-3350, e-3394)
- Merge pull request #416 from kurogin23mech-source/feat/ms-106-sales-ui-fb2
- feat(ms-106): 商談ボード FB2 — 絞り込みを開発 Beacon の filter-bar と同型に + 期日超過の赤ハイライト (e-3394)
- Merge pull request #415 from kurogin23mech-source/feat/ms-106-sales-ui-fb1
- feat(ms-106): 商談ボード FB1 — カンバンモーダル/フェーズ色分け/絞り込み/顧客紐付け表示/決着列トグル + Contact 電話番号 (e-3394)
- Merge pull request #414 from kurogin23mech-source/feat/ms-106-sales-ui
- feat(ms-106): 商談ボードを v2 に — リスト/カンバン トグル + Account タブ/モーダル (e-3394)
- fix(ms-84): cloud upload-initial の初回移行が「already in cloud mode」で自爆する回帰を修正
- feat(ms-106): 営業 商談ボード UI (read-only) を Web UI に追加 (e-3394)
- Merge pull request #413 from kurogin23mech-source/feat/ms-107-sales-skills
- feat(ms-107): 基本4フェーズの営業方法論を seed に確定 (e-3375)
- feat(ms-107): 締切精査を target-class 汎用コアに + 相手ボール timeout を ball 分割で実現 (e-3271)
- feat(ms-107): advance 時にフェーズ固定アンカー活動を自動起票 (e-3270)
- feat(ms-107): 遷移日判定 engine (3分岐 advance/retry/terminal) + overdue 派生状態 (e-3372)
- feat(ms-107): 遷移日 (transition_date) + フェーズ methodology の engine 土台 (e-3371)
- feat(ms-107): 送信アカウント台帳に slack service を追加（namespace=workspace 切替）(e-3365)
- feat(ms-107): 営業メール/カレンダー Skill を台帳解決の複垢リアルタイム切替に再構築 (e-3365)
- feat(ms-107): 送信アカウント台帳 — bare email から label→email+MCP route へ格上げ (e-3365)
- feat(ms-107): 営業実務 Skill 3本 — 名刺取込 / カレンダー日程調整 / Drive格納 (e-3363)
- feat(ms-107): メール操作 Skill — 商談メールを下書き→identity照合→承認→送信→活動記録 (e-3362)
- feat(ms-107): 複数 Google アカウントの取り違え防止の土台 — 送信 identity pin + from 照合ゲート (e-3361)
- Merge pull request #412 from kurogin23mech-source/feat/ms-106-sales-entities
- feat(ms-106): 営業データ層を閉じる — account phase / delete / opportunity delete / phase list (e-3351)
- feat(ms-106): 商談/顧客のフェーズファネルを会社別設定に (案A) + 決着ルール (e-3349)
- feat(ms-106): 営業エンティティを CLI から操作可能に (account/opportunity/activity) (e-3348)
- feat(ms-106): 営業職種のエンティティ最小箱 + init 職種選択 (e-3347)
- Merge pull request #411 from kurogin23mech-source/fix/ms-93-e3340-qualgate-cli-parity
- feat(ms-93): 質的ゲートを CLI 送信経路にも入れ Codex armed を Claude と同等化 (e-3340)
- Merge pull request #410 from kurogin23mech-source/fix/ms-100-armed-hardening
- Merge remote-tracking branch 'origin/main' into fix/ms-100-armed-hardening
- Merge pull request #406 from kurogin23mech-source/fix/session-start-local-desktop-launch
- Merge pull request #409 from kurogin23mech-source/fix/ms-105-e3230-health-detect
- Merge pull request #408 from kurogin23mech-source/fix/ms-105-e3231-deploy-rollback
- Merge pull request #407 from kurogin23mech-source/fix/ms-105-deploy-health-tidy
- feat(ms-105): デプロイ健全性の独立監視 + アラート配線 (e-3230 後半)
- refactor(ms-100): armed から Monitor 配信複製を廃止し budget grant only に縮小 (e-3255)
- fix(ms-100): 自律返信 budget を送信中断/失敗時に refund する (e-2999)
- feat(ms-100): armed の通常会話返信を確認なしの構造既定にする (B芯, e-3309)
- feat(ms-100): armed の自律返信に質的ゲートを追加 — 外部宛/機密/action付きを構造的に hold (e-3308)
- fix(ms-100): budget gate の CLI/MCP 非対称を意図として明文化 + 契約テストで固定 (e-3310)
- feat(ms-105): デプロイ健全性の検知 + アラート宛先解決の中核 (e-3230 前半)
- feat(ms-105): デプロイ health 失敗時の auto-rollback + bad rev 隔離 (e-3231)
- fix(ms-105): /health の必須設定チェックを宣言的 readiness に整理 (e-3312)
- fix(ms-105): デプロイ設定雛形からハードコード client_id を削除 (e-3313)
- fix(ms-85): session-start Step 2.7 に local mode の desktop 起動を復元
- Merge pull request #405 from kurogin23mech-source/fix/ms-102-e3222-vps-restart-skip
- Merge pull request #404 from kurogin23mech-source/fix/ms-78-e2236-dist-identity
- fix(ms-102): VPS pull-deploy の restart-skip 永久 stuck を self-heal 化 (e-3222)
- fix(ms-78): 配布参照を実在しない r-kida2 から実体 kurogin23mech-source へ統一 (e-2236)
- Merge pull request #403 from kurogin23mech-source/fix/ms-61-e2900-trek-skill-release-ref
- fix(ms-61): regenerate Codex plugin skill copy after e-2900 edit
- fix(ms-61): beacon-trek-execute の存在しない beacon release 参照を除去 (e-2900)
- Merge pull request #402 from kurogin23mech-source/fix/ms-96-e3196-e3197-oauth-env
- Merge pull request #401 from kurogin23mech-source/fix/ms-96-e3240-dm-audit-mysql
- fix(ms-96): OAuth client_id を env 真値源化 + 空を本番で loud 検出 (e-3196/e-3197)
- fix(ms-96): DM 承認履歴の監査ビュー 500 を構造的に解消 (e-3240)
- Merge pull request #400 from kurogin23mech-source/fix/ms-93-e3225-codex-posttool-hook
- Merge origin/main into fix/ms-93-e3225 (resolve plugin.json conflict)
- Merge pull request #399 from kurogin23mech-source/ms-90-decision-log
- test(ms-90): dm-reply-no-context テストを hermetic 化 (stub _read_bus_budget)
- feat(ms-90): 各決定経路に判断理由 (rationale) を通す (e-3241)
- feat(ms-90): 残り3経路 (scope承認/trek-review/halt-resume) も decision-event 記録 (e-3247)
- feat(ms-90): DM 発信を decision-event ストリームに記録する主役経路 (e-3246)
- feat(ms-90): decision-event 統一スキーマ + 3 backend ストレージ primitive (e-3242)
- Merge pull request #398 from kurogin23mech-source/ms-85-surface-area
- refactor(ms-85): rationale 散文を doc/commit 参照化 (e-3181) + plugin cachebuster
- refactor(ms-85): DM/trek 検出器を単一 inbox 取得に統合 (e-3180)
- feat(ms-93): Codex plugin setupでAGENTS.mdへ常時ルールを反映 (e-3250)
- refactor(ms-85): archaeology コンサルタントモードを別 skill に切り出し (e-3179)
- refactor(ms-85): session-start の inline python を script/lib に抽出 (e-3178)
- chore(ms-93): verify Codex PostToolUse auto-record hook
- refactor(ms-85): session-start の不要ステップを削除 (e-3177)
- docs(release): update README/CHANGELOG for v0.58.0
- chore(release): bump formula to 0.58.0

## [v0.58.0] - 2026-07-11

- Merge pull request #397 from kurogin23mech-source/feat/ms-104-application-map
- fix(ms-104): CI green化 — test の git 深さ依存除去 + session-start skill 3コピー同期 (e-3155/e-3153)
- Merge pull request #396 from kurogin23mech-source/fix/ms-93-e3225-codex-posttool-hook
- feat(ms-93): Codex PostToolUse hook で Beacon 自動記録を配線 (e-3225)
- fix(ms-104): beacon-map skill の drift 例を修正 (e-3151)
- feat(ms-104): アプリケーション全貌マップの生成・照合・自動メンテ機構
- docs(release): update README/CHANGELOG for v0.57.0
- chore(release): bump formula to 0.57.0

## [v0.57.0] - 2026-07-10

## [v0.56.1] - 2026-07-08

## [v0.56.0] - 2026-07-07

- Merge pull request #355 from kurogin23mech-source/rescue-pr-utf8-title
- fix(pr): 日本語 PR タイトルの文字化けを構造的に解消 (BEACON_GH_ARGS_JSON)
- Merge pull request #354 from kurogin23mech-source/hotfix-mysql-threadlocal
- fix(mysql): use sk as doc_id in list_documents so migrated docs are readable
- fix(ms-96): mysql_client の DB 接続を thread-local 化し並行アクセス破損を解消
- Merge pull request #353 from kurogin23mech-source/ms-102-vps-deploy-ci
- ci(ms-102): pull-based VPS auto-deploy (VPS polls main, no GitHub secrets)
- Merge pull request #352 from kurogin23mech-source/ms-101-dm-live-bus-websocket-push
- fix(hooks): keep context_monitor Stop-hook output capsys-compatible (utf-8 via reconfigure)
- fix(ms-101): address self-review findings — WS-drop heartbeat stall, delivery robustness, Redis self-heal (e-3008〜3013)
- feat(ms-101): drop regular event-poll to backstop, decouple heartbeat (e-3013)
- Merge pull request #350 from kurogin23mech-source/ms-93-fork-8645e7
- feat(ms-101): make bridge push-receive explicit for cutover telemetry (e-3012)
- feat(ms-101): push new DM over WS directly, cross-process via Redis pub/sub (e-3011)
- feat(ms-101): switch directory live判定 to connection-registry union (e-3010)
- feat(ms-101): wire WS connect/disconnect into liveness registry + keepalive (e-3009)
- feat(ms-101): Redis WS connection registry + push pub/sub foundation (e-3008)
- feat(ms-93): bcodex DM-wake watcher を堅牢化 — pull-only 先行起動 + retry + liveness 検証 (e-2534, e-2535)
- Merge branch 'main' of github.com:kurogin23mech-source/beacon
- fix(ms-93): raise app-server WebSocket max_size so grown Codex threads wake (e-2997)
- feat(ms-93): bcodex --armed auto-grants reply budget (穴①, e-2992)
- docs(release): update README/CHANGELOG for v0.55.0
- chore(release): bump formula to 0.55.0
- Merge branch 'main' of github.com:kurogin23mech-source/beacon
- Merge branch 'main' of github.com:kurogin23mech-source/beacon
- Merge branch 'main' of github.com:kurogin23mech-source/beacon
- Merge branch 'main' of github.com:kurogin23mech-source/beacon
- fix(hooks): Windows cp932 対策 — beacon PATH フォールバックと stdout/subprocess encoding=utf-8 を追加
- fix: Windows cp932 でのコミットログ取得に encoding=utf-8 を指定

## [v0.55.0] - 2026-07-06

- Merge pull request #347 from kurogin23mech-source/feat/ms-54-dm-primitive-split
- feat(ms-54): DM primitive 2 経路 (session-scoped 即時 wake / user-scoped 次回 catch-up) の使い分けを Skill 側に実装 (e-2972 / e-2973 / e-2974)
- Merge pull request #346 from kurogin23mech-source/fix/ms-95-dm-visibility-session-user-id-stamp
- fix(ms-95): DM payload visibility gate stops redacting the intended recipient (e-2960)
- Merge pull request #345 from kurogin23mech-source/feat/ms-97-c3b-inbox-pending-banner
- feat(ms-97): [C3] inbox-hook に承認待ち DM の banner を出す (H3 可視性)
- Merge pull request #344 from kurogin23mech-source/fix/ms-97-p5-leader-review-self-approve
- fix(ms-97): [P5] leader review の自己承認を server で構造的に塞ぐ
- docs(release): update README/CHANGELOG for v0.54.0
- chore(release): bump formula to 0.54.0

## [v0.54.0] - 2026-07-06

- Merge pull request #343 from kurogin23mech-source/feat/ms-94-e2291-cross-project-defaults
- feat(ms-94): CLI cross-project defaults 全面改修 (e-2291/e-2811)
- Merge pull request #342 from kurogin23mech-source/fix/ms-97-p4-leader-dm-cross-project
- fix(ms-97): [P4] leader 宛 DM 3 経路を scope[0] 固定から leader home project 解決に
- Merge pull request #338 from kurogin23mech-source/fix/ms-97-p3-completion-ready-quiesce
- Merge pull request #339 from kurogin23mech-source/ms-96-e2381
- Merge pull request #341 from kurogin23mech-source/feat/ms-96-e2379-v3-entry-level
- Merge pull request #334 from kurogin23mech-source/ms-96-vps-1
- Merge pull request #340 from kurogin23mech-source/feat/ms-54-e2934-user-scoped-dm
- feat(ms-54): DM 送信先を project × user 単位でも指定できるようにする (e-2934)
- feat(ms-96): migrate script を v2→v3 直行に切替 (e-2379)
- feat(ms-96): v3 schema (entry-level split) の core 実装 (e-2379 follow-up)
- chore(ms-96): main を ms-96-vps-1 に取り込む (CI base 追従 + P1/P2 セキュリティ fix 統合)
- feat(ms-96): app/Redis 固定窓レート制限ミドルウェア (e-2381)
- fix(ms-97): [P3/C2] quiesce branch で completion_ready を評価し AC21 停止条件を成立させる
- Merge pull request #336 from kurogin23mech-source/fix/ms-97-p2-inbox-hook-envelope-verify
- Merge pull request #337 from kurogin23mech-source/fix/ms-97-p1-ws-bus-broadcast-signal-only
- fix(ms-97): [P1/H1] bus event の WS ブロードキャストを signal-only 化 (DM 本文の漏洩を塞ぐ)
- fix(ms-97): [P2/H2] inbox-hook で imperative 発火に T1-system provenance を強制 + payload id を sanitize
- Merge pull request #281 from kurogin23mech-source/feat/ms-93-e2557-skill-converter-mvp
- chore(ms-93): prune beacon-trek from SKILL_MANIFEST (drift refresh)
- fix(ms-93): align Skill converter with schema v2
- feat(ms-93): add canonical Skill converter MVP
- feat(ms-93): e-2558 add SKILL_MANIFEST.json — enumerated 39 Skill inventory
- Merge pull request #335 from kurogin23mech-source/fix/ms-95-main-red-pytest-pollution-wheel-glob
- fix(ms-95): test_beacon_find_root を CI checkout に非依存化 (残 2 red 解消)
- fix(ms-96): bus WS は Node 内蔵 global WebSocket を優先 (e-2380)
- fix(ms-95): 残 6 red を全部緑化 — main CI 完全 green (4274 passed)
- feat(ms-96): bus.mjs を WebSocket push 対応に (e-2380)
- fix(ms-95): main を green に近づける — pytest cross-file 汚染 + wheel glob 修正
- fix(ms-96): mysql backend の書き込み経路を whole-doc apply に載せる (e-2379)
- fix(ms-96): 移行スクリプトに v2→v1 collapse を追加 (e-2379)
- docs(release): update README/CHANGELOG for v0.53.1
- chore(release): bump formula to 0.53.1
- feat(ms-96): Firestore→MySQL 移行スクリプト + trek ログ永続化修正 (e-2379)
- feat(ms-96): MySQL JSON-blob ストアバックエンド新設 (e-2378)

## [v0.53.1] - 2026-07-04

- Merge pull request #333 from kurogin23mech-source/fix/ms-95-e2875-archived-trek-guards
- fix(ms-95): [e-2875] inbox-hook で archived Trek 進行 event を silent drop (layer 3-A)
- fix(ms-95): [e-2875] server 410 Gone guards on archived Trek writes (layer 3-B)
- docs(release): update README/CHANGELOG for v0.53.0
- chore(release): bump formula to 0.53.0

## [v0.53.0] - 2026-07-03

- Merge pull request #332 from kurogin23mech-source/fix/ms-95-e2870-cloud-first-recursion
- fix(ms-95): [Critical] BEACON_USE_CLOUD_FIRST_SESSION recursion guard (e-2870)
- Merge pull request #331 from kurogin23mech-source/feat/ms-99-e2834-observability
- Merge pull request #330 from kurogin23mech-source/feat/ms-99-e2833-scheduler-refactor
- Merge pull request #329 from kurogin23mech-source/feat/ms-99-e2832-materialize-slots
- feat(ms-99): [Trek slot schema v2] quiesce observability trio (e-2834)
- feat(ms-99): [Trek slot schema v2] scheduler refactor onto materialize_slots (e-2833)
- feat(ms-99): [Trek slot schema v2] materialize_slots primitive (e-2832)
- Merge pull request #328 from kurogin23mech-source/ms-99-trek-slot-schema-v2-inventory-silent
- Merge pull request #327 from kurogin23mech-source/fix/ms-99-e2828-scope-entry-v2-schema
- feat(ms-99): [Trek slot schema v2] API endpoints + README bundle (e-2830)
- test(ms-99): [Silent quiesce regression] test-first pin for Phase 2 (e-2840)
- feat(ms-99): [Trek slot schema v2] CLI 4 verbs (add / amend / claim / list) via staging (e-2829)
- test(ms-99): [Trek slot done precondition] gap-pin for 4 missing branches (e-2839)
- feat(ms-99): [Trek slot schema v2] scope entry v2 shape + identity match (e-2828)
- Merge pull request #326 from kurogin23mech-source/fix/ms-97-e2815-revert-revision
- Revert "Merge pull request #325 from kurogin23mech-source/fix/ms-97-e2815-revision-4rule-gate"
- Merge pull request #325 from kurogin23mech-source/fix/ms-97-e2815-revision-4rule-gate
- fix(ms-97): [Trek harness] e-2815 revision — 4-rule executor fanout gate
- Merge pull request #324 from kurogin23mech-source/fix/ms-97-e2815-executor-fanout
- fix(ms-97): [Trek harness] executor fanout に無条件 fire を復元 (e-2815)
- Merge pull request #323 from kurogin23mech-source/fix/ms-93-e2788-followup-auth-whoami-typo
- fix(ms-93): setup prompt の実在しない `beacon auth whoami` を `beacon auth status` に置換 (e-2802)
- Merge pull request #322 from kurogin23mech-source/fix/ms-93-e2788-followup-install-guide-link
- fix(ms-93): empty-state install guide のデッドリンクを実 repo に置換 (e-2798)
- Merge pull request #321 from kurogin23mech-source/fix/ms-95-e2794-list-projects-ownerless-leak
- fix(ms-95): [SECURITY] close ownerless project visibility leak (e-2794)
- Merge pull request #320 from kurogin23mech-source/feat/ms-93-e2788-empty-state-setup-prompt
- feat(ms-93): empty-state に Beacon CLI setup prompt block を追加 (e-2788)
- Merge pull request #319 from kurogin23mech-source/feat/ms-98-e2766-skill-explicit-tick
- feat(ms-98): migrate 6 Skills to explicit tick && check pattern
- Merge pull request #318 from kurogin23mech-source/feat/ms-98-e2775-fail-open-scope-narrowing
- Merge pull request #317 from kurogin23mech-source/feat/ms-98-e2774-api-client-circuit-breaker
- Merge pull request #316 from kurogin23mech-source/feat/ms-98-e2770-command-wall-clock-timeout
- Merge pull request #315 from kurogin23mech-source/feat/ms-98-e2765-session-cache-via-server
- Merge pull request #314 from kurogin23mech-source/feat/ms-98-e2764-trigger-check-local-only
- feat(ms-98): narrow operation-fire fail-open scope to skip rate-limit errors
- feat(ms-98): api_client circuit breaker to stop feeding a 429 storm
- feat(ms-98): wall-clock TTL on CLI dispatch to bound hung-process leaks
- feat(ms-98): cache cloud-first session mint to cut heartbeat spam
- feat(ms-98): split beacon trigger check/tick + auto-throttle to end API spam
- Merge pull request #313 from kurogin23mech-source/feat/cost-meta-only-load-polling-endpoints
- feat(cost): meta-only auth path for high-frequency polling endpoints
- docs(release): update README/CHANGELOG for v0.52.1
- chore(release): bump formula to 0.52.1

## [v0.52.1] - 2026-07-01

- Merge pull request #312 from kurogin23mech-source/ms-95-fork-705831
- fix(ms-95): e-2755 — bus.mjs 60s trigger check tick を廃止して orphan leak 経路を根絶
- docs(release): update README/CHANGELOG for v0.52.0
- chore(release): bump formula to 0.52.0

## [v0.52.0] - 2026-07-01

- Merge pull request #311 from kurogin23mech-source/feat/ms-97-e2650-slot-done-precondition
- Merge pull request #310 from kurogin23mech-source/feat/ms-95-e2726-task-done-forcing-function
- feat(ms-97): e-2650 — Trek slot done 構造防御 (= project pool 真値源 + AC28 manual 明文化)
- feat(ms-95): e-2726 — task done evidence gate (#8 phantom done forcing function)
- Merge pull request #309 from kurogin23mech-source/feat/ms-97-fresh-joiner-chain-e2636-e2637-e2638
- feat(ms-97): fresh joiner chain e-2636/e-2637/e-2638 — 同 user 別 session 2 件目 join silent no-op 解消 + welcome tick bootstrap
- Merge pull request #308 from kurogin23mech-source/fix/ms-95-e2723-leader-digest-same-user-collapse
- fix(ms-95): e-2723 — leader-digest が同 user の executor session に collapse する病理を解消 (#16)
- Merge pull request #307 from kurogin23mech-source/feat/ms-97-spec-chain-e2711-e2707-e2709
- Merge pull request #306 from kurogin23mech-source/feat/ms-95-e2640-cross-project-scope-entries
- feat(ms-97): SPEC chain Step 3-5 — Level 3 imperative + leader-digest aggregate + Skill idempotent (e-2711/e-2707/e-2709)
- feat(ms-95): e-2640 — cross-project Trek detail scope-entries endpoint (data モデル独立性を API/UI 層まで貫通)
- Merge pull request #305 from kurogin23mech-source/fix/ms-95-e2710-allowlist-invariants-observability
- Merge pull request #304 from kurogin23mech-source/fix/ms-97-e2706-review-trigger-states
- fix(ms-95): e-2710 — bus_auto_execute_channels invariants pin + downgrade diag frame
- fix(ms-97): e-2706 — REVIEW_TRIGGER_STATES で leader_review notify 復活 (5-state migration drift)
- docs(release): update README/CHANGELOG for v0.51.5
- chore(release): bump formula to 0.51.5

## [v0.51.5] - 2026-06-29

- Merge pull request #303 from kurogin23mech-source/fix/trigger-check-runaway
- fix: stop runaway trigger check processes
- docs(release): update README/CHANGELOG for v0.51.4
- chore(release): bump formula to 0.51.4

## [v0.51.4] - 2026-06-28

- Merge pull request #302 from kurogin23mech-source/fix/ms-97-trek-scheduler-import-flat-layout
- fix(ms-97): lib/trek_scheduler.py lazy import for Cloud Run flat layout (= dogfood 全 tick で executor skip 真因)
- docs(release): update README/CHANGELOG for v0.51.3
- chore(release): bump formula to 0.51.3

## [v0.51.3] - 2026-06-28

- Merge pull request #301 from kurogin23mech-source/fix/ms-97-fanout-empty-targets-and-broadcast-delivery
- fix(ms-97): broadcast-fallback DM delivery + executor target diagnostic
- docs(release): update README/CHANGELOG for v0.51.2
- chore(release): bump formula to 0.51.2

## [v0.51.2] - 2026-06-28

- Merge pull request #300 from kurogin23mech-source/fix/ms-97-project-ref-and-session-resolution
- fix(ms-97): project_ref + session_id resolution unification (= dogfood structural fixes)
- docs(release): update README/CHANGELOG for v0.51.1
- chore(release): bump formula to 0.51.1

## [v0.51.1] - 2026-06-28

- Merge pull request #299 from kurogin23mech-source/fix/ms-97-cloud-migration-endpoint
- fix(ms-97): cloud-mode migration endpoint (= live trek migrate without local store)
- docs(release): update README/CHANGELOG for v0.51.0
- chore(release): bump formula to 0.51.0

## [v0.51.0] - 2026-06-28

- Merge pull request #298 from kurogin23mech-source/feat/ms-97-phase7c-blanket-and-logs
- feat(ms-97): Phase 7-C — AC24 blanket approval + AC26/27 structured logs (ms-97 FINAL)
- Merge pull request #297 from kurogin23mech-source/feat/ms-97-phase7b-ac22-succession
- feat(ms-97): Phase 7-B — AC22 auto-succession (priority + threshold + consent + escalation)
- Merge pull request #296 from kurogin23mech-source/feat/ms-97-phase7a-ac20-ac21-completion-ready
- feat(ms-97): Phase 7-A — AC20/AC21/G6 completion_ready + summary_sent + meta seed
- Merge pull request #295 from kurogin23mech-source/feat/ms-97-phase6-ac15-invite-consent
- feat(ms-97): Phase 6 — AC15 invite consent (accident-time leader candidate notice + 1 hop consent hook)
- Merge pull request #294 from kurogin23mech-source/feat/ms-97-phase5-ui-cli-skill
- Merge pull request #293 from kurogin23mech-source/feat/ms-97-phase4-ac10-ac13-ac14-ac32
- feat(ms-97): Phase 5 — UI/CLI/Skill 動線整理 + Manual auto-show + Skill 重複解消
- feat(ms-97): Phase 4 — AC10/AC13/AC14/AC32 (MS slot precedence + leader/executor auth boundaries + halt 完全化)
- Merge pull request #292 from kurogin23mech-source/feat/ms-97-phase3-ac16-fanout-bypass
- feat(ms-97): Phase 3 — AC16/AC18/AC19/G3/G4 — fanout members iterate + DM bypass session-grain
- Merge pull request #291 from kurogin23mech-source/feat/ms-97-phase2-ac7-scope-strict
- feat(ms-97): Phase 2 — AC7/AC8/AC31/AC12 scope narrowing strict (3-layer reject + grandfather warning)
- Merge pull request #290 from kurogin23mech-source/feat/ms-97-phase1-ac6-members-session-keyed
- feat(ms-97): e-2658 Phase 1 — AC6 members[] cutover to session_id keyed (phase-gated dual-mode)
- Merge pull request #289 from kurogin23mech-source/feat/ms-97-e2658-phase0a-remainder
- Merge pull request #288 from kurogin23mech-source/feat/ms-97-e2658-phase0a-scaffolding
- feat(ms-97): e-2658 Phase 0-A remainder + e-2659 test scaffolding (migration script + alarming + red tests for AC6/7/16-19/34)
- feat(ms-97): e-2658 Phase 0-A scaffolding — add members_legacy_backup field + migration_phase tracker
- docs(release): update README/CHANGELOG for v0.50.1
- chore(release): bump formula to 0.50.1

## [v0.50.1] - 2026-06-28

- Merge pull request #287 from kurogin23mech-source/feat/ms-95-dogfood-tick-fixes
- fix(ms-95): e-2644/e-2645/e-2646 dogfood tick fixes (snapshot + narrow + 24h)
- docs(release): update README/CHANGELOG for v0.50.0
- chore(release): bump formula to 0.50.0

## [v0.50.0] - 2026-06-28

- Merge pull request #286 from kurogin23mech-source/feat/ms-95-e2639-tick-via-dm
- feat(ms-95): e-2639 migrate Trek tick to dm channel transport (per-member fanout)
- Merge pull request #284 from kurogin23mech-source/feat/ms-97-e2626-scope-add-pending
- feat(ms-97): e-2626 scope-add pending_user_approval flow (AC23)
- Merge pull request #282 from kurogin23mech-source/feat/ms-97-phase1b-ui
- Merge pull request #283 from kurogin23mech-source/feat/ms-97-phase1b-backend
- feat(ms-97): e-2613 tick fire lazy start (AC33)
- test(ms-97): Phase 1b UI invariants (AC1〜AC8/AC23 を tests で pin)
- feat(ms-97): e-2609 scope-add/remove approval surface (AC23/25)
- feat(ms-97): e-2608 leader_session_id 表示 + project-wide warning (AC5/8/31)
- feat(ms-97): e-2612 halt 中 tick fire 全停止 (AC32)
- feat(ms-97): e-2607 Trek list を user member 全 Trek に切替 (AC2)
- feat(ms-97): e-2606 ハンバーガー復活 + tab bar 削除 (AC1/3/4)
- feat(ms-97): e-2611 scope-remove approval flow (AC25)
- docs(release): update README/CHANGELOG for v0.49.2
- chore(release): bump formula to 0.49.2

## [v0.49.2] - 2026-06-27

## [v0.49.1] - 2026-06-27

## [v0.49.0] - 2026-06-25

- Merge pull request #267 from kurogin23mech-source/fix/ms-95-e2441-project-export-import-sys-modules-leak
- fix(ms-95): e-2441 project_export_import raw sys.modules.pop (-8 test_api)
- Merge pull request #266 from kurogin23mech-source/fix/ms-95-e2441-milestone-purge-ms-start-sys-modules-leak
- fix(ms-95): e-2441 milestone_purge + ms_start raw sys.modules.pop (-8 fails)
- Merge pull request #265 from kurogin23mech-source/fix/ms-95-e2441-env-integration-setup-teardown-delayed
- fix(ms-95): e-2441 env_integration + op_env delayed setup/teardown (-25 fails)
- Merge pull request #264 from kurogin23mech-source/fix/ms-95-e2441-revert-263-env-integration-teardown
- Revert "Merge pull request #263 from kurogin23mech-source/fix/ms-95-e2441-envelope-integration-module-teardown"
- Merge pull request #263 from kurogin23mech-source/fix/ms-95-e2441-envelope-integration-module-teardown
- fix(ms-95): e-2441 envelope_integration module mutations leak (-15 fails)
- Merge pull request #262 from kurogin23mech-source/fix/ms-95-e2441-operation-envelopes-module-teardown
- fix(ms-95): e-2441 operation_envelopes module mutations leak (-14 fails)
- Merge pull request #261 from kurogin23mech-source/fix/ms-95-e2441-trailnode-fixture-real-fc-db
- fix(ms-95): e-2441 trailnode fixture patches wrong firestore_client (-7 fails)
- Merge pull request #260 from kurogin23mech-source/fix/ms-95-e2441-ms73-dm-recipient-session-env
- fix(ms-95): e-2441 ms73 dm dispatch missing recipient_session env (-1 fail)
- Merge pull request #259 from kurogin23mech-source/fix/ms-95-e2441-ws-push-cross-instance-max-3
- fix(ms-95): e-2441 ws_push_cross_instance test pins old max-instances=1 (-1 fail)
- Merge pull request #258 from kurogin23mech-source/fix/ms-95-e2441-treks-tab-test-outdated
- fix(ms-95): e-2441 treks tab tests outdated post-e-2251 / e-2226 (-5 fails)
- Merge pull request #257 from kurogin23mech-source/fix/ms-95-e2441-credentials-reload-profile-class-identity
- fix(ms-95): e-2441 test_credentials reload-of-profile breaks test_profile (-12 fails)
- Merge pull request #256 from kurogin23mech-source/fix/ms-95-e2440-install-hooks-shutil-which-mock
- fix(ms-95): e-2440 install_hooks shutil.which mock — restore CI green (-2 fails)
- Merge pull request #254 from kurogin23mech-source/fix/ms-95-e2438-test-fixture-sys-modules-leak
- Merge pull request #255 from kurogin23mech-source/fix/ms-95-e2448-max-instances-3
- fix(ms-95): e-2448 bump Cloud Run max-instances 1 → 3 to relieve 429 saturation
- fix(ms-95): e-2438 test fixture sys.modules.pop leak (-14 fails)
- Merge pull request #253 from kurogin23mech-source/fix/ms-95-e2446-inbox-hook-cursor-prime
- fix(ms-95): e-2446 inbox-hook cursor priming — stop fork session storm-flood
- Merge pull request #252 from kurogin23mech-source/fix/ms-95-e2407-ws-protocol-redesign
- fix(ms-95): e-2407/e-2437 WS signal-only protocol — redesign 19 stale tests
- Merge pull request #251 from kurogin23mech-source/fix/ms-95-e2407-envelope-invitation
- fix(ms-95): e-2407 test_envelope_integration sys.modules alias (-9 fails)
- Merge pull request #250 from kurogin23mech-source/fix/ms-95-e2407-test-api
- fix(ms-95): e-2407 test_api mirror project mocks on store_router (-17 fails)
- Merge pull request #249 from kurogin23mech-source/fix/ms-95-e2407-bus-transport
- fix(ms-95): e-2407 test_bus_transport sys.modules alias breaks 38-test pollution cascade (-47 fails)
- Merge pull request #248 from kurogin23mech-source/fix/ms-95-e2407-store-router-reexport
- fix(ms-95): e-2407 store_router exposes _db / get_db / COLLECTION (~10 test errors + 1 prod silent failure)
- fix(ms-95): _resolve_session_id を resolve_active_session_id に切替 (e-2419)
- Revert "fix(ms-95): _resolve_session_id を resolve_active_session_id に切替 (e-2419)"
- fix(ms-95): _resolve_session_id を resolve_active_session_id に切替 (e-2419)
- Merge pull request #246 from kurogin23mech-source/fix/ms-95-e2411-cloud-list-owner-email
- feat(ms-95): e-2411 beacon cloud list shows owner email per project
- Merge pull request #245 from kurogin23mech-source/e-746/work
- Merge pull request #244 from kurogin23mech-source/e-2370/work
- Merge pull request #243 from kurogin23mech-source/e-1490/work
- fix(ms-95): e-746 cloud-mode CLI writes API response back to local .beacon/project.json (dead cache fix)
- fix(ms-95): e-2370 prevent install prompt from hallucinating GitHub owner/repo (use git remote, fall back to placeholder)
- fix(ms-95): e-1490 refresh bridges/<sid>.json pid/parent_pid/cwd periodically in bus.mjs poll loop
- Merge pull request #242 from kurogin23mech-source/e-1905/work
- Merge pull request #241 from kurogin23mech-source/e-2305/work
- Merge pull request #240 from kurogin23mech-source/e-2280/work
- test(ms-95): e-1905 mock Firestore in test_bus_directory email stamping cases (local-env pass)
- fix(ms-95): e-2305 session close → live cleanup propagation fix
- feat(ms-95): e-2280 bus send live-check structure + auto-swap for stale session_id
- Merge pull request #239 from kurogin23mech-source/e-2215/work
- Merge pull request #238 from kurogin23mech-source/e-2288/work
- Merge pull request #237 from kurogin23mech-source/e-2405/work
- fix(ms-95): e-2215 WebUI hamburger menu open is now instant (lazy fill pattern)
- fix(ms-95): e-2288 beacon member list shows project owner as first row
- fix(ms-95): e-2405 pre-flight subset check uses project-wide id set (MS move false-positive fix)
- Merge pull request #236 from kurogin23mech-source/e-2348/work
- Merge pull request #235 from kurogin23mech-source/e-2005/work
- feat(ms-61): e-2348 add retro subcommand to Windows beacon_cli/dispatch.py
- feat(ms-61): e-2005 PR lifecycle ↔ MS progress integration forcing function
- Merge pull request #234 from kurogin23mech-source/fix/ms-95-e2320-trek-scope-audit-log
- Merge pull request #233 from kurogin23mech-source/e-1892/work
- Merge pull request #232 from kurogin23mech-source/e-1778/work
- feat(ms-95): e-2320 Trek scope mutation audit log + structural caller boundary pin
- feat(ms-61): e-1892 /beacon-review-apply Skill prompts to activate parent MS after new MS issuance
- docs(ms-61): e-1778 enrich /beacon-cloud push warning with concrete past pathology examples
- Merge pull request #230 from kurogin23mech-source/fix/ms-95-e2308-trek-ttl-subagent-dispatch
- Merge pull request #229 from kurogin23mech-source/e-1843/work
- Merge pull request #228 from kurogin23mech-source/fix/ms-95-e1667-bridge-poll-timeout
- Merge pull request #227 from kurogin23mech-source/e-1825/work
- Merge pull request #226 from kurogin23mech-source/e-1776/work
- Merge pull request #225 from kurogin23mech-source/fix/ms-95-e2406-webui-nonactive-ms-entries
- Merge pull request #231 from kurogin23mech-source/fix/ms-61-e2349-ci-server-requirements
- fix(ms-61): e-2349 also install httpx for starlette TestClient
- fix(ms-61): e-2349 install server/requirements.txt + pyyaml in pytest CI workflow
- feat(ms-95): e-2308 add per-task TTL extension (= leader-side primitive for Agent subagent dispatch)
- test(ms-61): e-1843 verify session-start Operation activation discussion logic across pending states
- fix(ms-95): e-1667 bridge poll loop timeout / watchdog (root cause for 43-min stale heartbeat regression)
- feat(ms-61): e-1825 enforce parallel subagent cap (≤3) in /beacon-dispatch
- feat(ms-61): e-1776 add cloud mode state file consistency check to beacon doctor
- fix(ms-95): e-2406 lazy-fetch entries on expand for non-active milestones
- Merge pull request #223 from kurogin23mech-source/feat/ms-95-e2369-pr-approve-autodone
- Merge pull request #224 from kurogin23mech-source/feat/ms-95-e1454-bus-listen-retry
- Merge pull request #222 from kurogin23mech-source/feat/ms-95-e2007-current-project-id
- feat(ms-95): e-2369 auto-done bound tasks at beacon pr approve time
- fix(ms-95): e-1454 bus listen resilience: exponential backoff on transient network errors
- fix(ms-95): e-2007 pin _current_project_id cloud-mode fallback with tests
- Merge pull request #221 from kurogin23mech-source/feat/ms-84-e2339-migrate-from-local
- Merge pull request #220 from kurogin23mech-source/ms-95-ms-triage
- Merge pull request #219 from kurogin23mech-source/fix/ms-84-bus-poll-10s
- docs(ms-84): e-2339 register `cloud migrate-from-local` in help & drift allowlist
- docs(ms-84): e-2339 add `cloud migrate-from-local` to README CLI tables
- feat(ms-84): e-2339 add `beacon cloud migrate-from-local` to retire orphan project.json
- feat(ms-95): e-1668+e-2350 server-side claim gate for operation fire dedup
- fix(ms-84): e-2366 tone down poll interval bump 10s → 5s for combination fix
- fix(ms-84): e-2366 bump bridge poll interval default 2s → 10s
- Merge pull request #218 from kurogin23mech-source/ms-84-fork-321aff
- Merge pull request #217 from kurogin23mech-source/ms-86-fork-275318
- Merge pull request #216 from kurogin23mech-source/ms-84-fork-9f4ccd
- fix(ms-84): e-2325 disable on_snapshot listener to fix WS over-broadcast
- feat(ms-86): e-2227 add "last activity" column to MEMBERS table
- fix(ms-84): e-2338 collapse reload paint cascade to ≤2 renders
- feat(ms-86): e-2226 rename RECENT ACTIVITY → ACTIVITY, enrich rows + pagination
- Merge pull request #215 from kurogin23mech-source/e-2251/hamburger-trek
- Merge pull request #214 from kurogin23mech-source/e-2337/legacy-fallback
- Merge pull request #213 from kurogin23mech-source/e-1904/pytest-ci
- feat(ms-86): e-2251 promote Trek to top-level menu + all-user list view
- refactor(ms-84): e-2337 drop legacy 'type=project' fallback after signal-only rollover
- feat(ms-61): e-1904 add pytest workflow as PR merge gate
- Merge pull request #212 from kurogin23mech-source/ms-84/e-2326-signal-only-ws
- fix(ms-84): e-2326 third pass — signal-only WS, fetch state via REST
- Merge pull request #211 from kurogin23mech-source/ms-84/e-2326-followup-drop-tab-scoped-arrays
- fix(ms-84): e-2326 follow-up — drop tab-scoped arrays from slim WS broadcast
- Merge pull request #210 from kurogin23mech-source/ms-84/e-2326-ws-slim-broadcast
- fix(ms-84): e-2326 slim WS broadcast to escape 1MiB frame limit
- Merge pull request #209 from kurogin23mech-source/fix/ms-84-e2322-cloud-run-ws-timeout
- Merge pull request #208 from kurogin23mech-source/ms-60-fork-2025d0
- Merge pull request #207 from kurogin23mech-source/feat/ms-93-e2275-dm-payload-visibility
- fix(ms-84): e-2322 extend Cloud Run request timeout to 60 min for WS push live verify
- fix(ms-60): operation_approve 500 → expose private frontmatter helper through store_router (e-2306)
- feat(ms-93): e-2275 enforce DM payload visibility boundary on read endpoints
- Merge pull request #206 from kurogin23mech-source/fix/ms-43-e2304-ui-truncation
- Merge pull request #205 from kurogin23mech-source/fix/ms-84-e2303-ws-push-cloud-run-instances
- Merge pull request #203 from kurogin23mech-source/feat/ms-86-e2253-tauri-parity
- Merge pull request #202 from kurogin23mech-source/feat/ms-86-e2252-mockup-cross-project
- Merge pull request #201 from kurogin23mech-source/feat/ms-86-e2225-trek-session-history
- fix(ms-43): drop 8000px max-height clamp on expanded MS body (e-2304)
- fix(ms-84): e-2303 pin Cloud Run to single instance for WS push fanout
- Merge pull request #200 from kurogin23mech-source/fix/ms-43-e2281-creator-stamping
- Merge pull request #199 from kurogin23mech-source/ms-93-codex-openai-codex-cli-beacon-skill
- Merge pull request #204 from kurogin23mech-source/feat/ms-43-e2298-web-ui-session-30day
- feat(ms-43): e-2298 exchange Firebase id_token for 30-day bcli token in Web UI
- feat(ms-86): Trek session_history persistent join record (e-2225)
- feat(ms-86): Tauri Desktop App parity for Trek cross-project independence (e-2253)
- feat(ms-86): add mockup trek-detail-top-level.html as visual reference for cross-project Trek routing (e-2252)
- feat(ms-43): e-2281 stamp meta.author on MS/task/Operation creates
- fix(ms-93): e-2274 normalize bus send exit code on success path
- Merge pull request #198 from kurogin23mech-source/fix/ms-86-trek-detail-suppress-ws-rerender
- fix(ms-86): suppress WS-driven re-render while Trek detail is open (e-2270)
- Merge pull request #196 from kurogin23mech-source/feat/ms-86-e2250-trek-detail-state-openTrekId-axis
- feat(ms-86): Trek detail axis = state.openTrekId, URL = ?trek=<id>, header brand-only (e-2250)
- Merge pull request #197 from kurogin23mech-source/hotfix/ms-86-e2249-trek-members-scope-shadow-syntax-error
- fix(ms-86): rename _renderTrekMembersTable scope param to avoid shadowing local const (e-2249 hotfix)
- Merge pull request #195 from kurogin23mech-source/feat/ms-86-e2249-trek-lookup-helper-state-project-independent
- feat(ms-86): refactor Trek lookup helpers to be state.project-independent (e-2249)
- Merge pull request #194 from kurogin23mech-source/feat/ms-86-e2248-trek-scope-aggregate-endpoints
- feat(ms-86): add Trek scope aggregate endpoints for milestones/operations/tasks (e-2248)
- Merge pull request #193 from kurogin23mech-source/feat/ms-43-e2246-entry-creator-display
- feat(ms-43): gate entry author column on multi-actor detection (e-2246)
- feat(ms-43): stamp meta.author on milestones and operations (e-2246)
- Merge pull request #192 from kurogin23mech-source/fix/ms-86-agents-sid-column-and-header
- fix(ms-86): ヘッダ project 名漏れ箇所を全 fix (= 2026-06-23 dogfood)
- fix(ms-86): MEMBERS table に raw session_id 列を追加 (= 2026-06-23 dogfood)
- Merge pull request #191 from kurogin23mech-source/fix/ms-86-done-task-visual-grayout
- fix(ms-86): MEMBERS table の leader 行を leader_session_id にフォールバック + done タスク視覚 grayout
- Merge pull request #190 from kurogin23mech-source/fix/ms-86-v2-bugs-and-routing
- Merge pull request #189 from kurogin23mech-source/fix/ms-86-revert-pulse-ack-compliance
- fix(ms-86): show done ボタンを wire-through し done 状態 task を inline 表示する (e-2224)
- fix(ms-86): task leaf 行 / accordion child 行クリックで詳細 modal を開く (e-2223)
- fix(ms-86): TREK TASKS chevron 経由 accordion を user 操作で開閉できるようにする (e-2222)
- fix(ms-86): STOP card 幅を mockup 通り画面半分 (max-width 700px) に絞る (e-2221)
- fix(ms-43): Trek detail を開いた状態から project 戻り経路を復活させる (e-2220)
- fix(ms-86): Trek detail page ヘッダから project 名 / project tag を隠す (e-2219)
- revert(ms-86): PULSE-ACK COMPLIANCE section を Trek detail page から撤去
- Merge pull request #188 from kurogin23mech-source/feat/ms-86-v2-and-ms-88-phase4
- feat(ms-86): re-apply e-2133 s-N session badge on v2 layout (= cherry-pick recovery)
- feat(ms-86): Trek detail v2 — post-approve refinement (= e-2126 AC 完全充足)
- feat(ms-86): Trek detail page v2 layout reflow (= e-2126 mockup 通り実装)
- feat(ms-88): Phase 4 Trek UI pulse-ack compliance dashboard (= e-2108)
- docs(ms-86): Trek detail page wireframe mockup (= e-2126 visual reference)
- Merge pull request #187 from kurogin23mech-source/fix/skill-cli-drift-trek-execute
- Merge pull request #184 from kurogin23mech-source/ms-92-fork-aa2848
- feat(ms-92): Trek 終結 merge UX + CORE doc pr-review-autonomy-boundary (e-2169)
- Merge pull request #186 from kurogin23mech-source/ms-84/cloud-store
- Merge pull request #185 from kurogin23mech-source/ms-86-trek-ui-ms-83-dogfood-server-side-ui
- feat(ms-92): leader stance Skill 統合 + CORE doc 新設 (e-2166)
- feat(ms-92): leader-digest server push channel (e-2164)
- feat(ms-92): pulse-ack 構造化 payload schema 拡張 (e-2165)
- feat(ms-92): trek join consent gate 文面を 4 セクション化 (e-2182)
- feat(ms-92): cross-project task add via Trek scope (e-2141)
- feat(ms-84): Phase 5 retire project-stale doctor check + skill cleanup (e-2039)
- feat(ms-84): Phase 4 remove cloud push / pull / force-pull CLI (e-2038)
- feat(ms-92): /beacon-dm-send 確認 step を 1 prompt に集約 (e-2181)
- feat(ms-84): Phase 3 cut over local project.json in cloud mode (e-2037)
- fix(skills): beacon-trek-execute の skill-cli-drift を解消
- feat(ms-86): Trek 担当 session 列を local s-N 番号化 (= e-2133 AC6 of e-2126)
- docs(ms-84): Phase 3 write path audit (e-2037)
- Merge pull request #183 from kurogin23mech-source/fix/lint-docs-drift-trek-kickoff-reconcile
- fix(docs): bin/beacon usage + README CLI tables に trek kickoff / reconcile を追加 (= lint-docs drift fix)
- docs(release): update README/CHANGELOG for v0.48.0
- chore(release): bump formula to 0.48.0

## [v0.48.0] - 2026-06-22

- Merge pull request #182 from kurogin23mech-source/fix/ms-88-server-bugs-A
- fix(ms-88): server-side scheduler / task-state の 3 件の構造修正 (= 2026-06-19 dogfood で発見)
- Merge pull request #181 from kurogin23mech-source/feat/ms-88-trek-kickoff-cli
- Merge pull request #180 from kurogin23mech-source/feat/ms-88-pulse-picker-narrative
- fix(ms-88): peer 列挙 helper を kickoff_status keys 経由に修正 (= leader review)
- feat(ms-88): beacon trek kickoff CLI wrapper (= e-2139 残作業 #1)
- feat(ms-88): pulse picker narrative 4→5 択 + bus-autonomous-content 整流 (= e-2139 残作業)
- Merge pull request #178 from kurogin23mech-source/feat/ms-88-five-choice-picker
- Merge pull request #179 from kurogin23mech-source/feat/ms-88-kickoff-skill-side
- feat(ms-88): Trek Kickoff Ritual Skill side + coordinator norm narrative (= e-2138 / e-2140)
- feat(ms-88): 5-choice executor picker — 'dm-peer' を追加 (= e-2139)
- Merge pull request #177 from kurogin23mech-source/feat/ms-88-kickoff-server-side
- feat(ms-88): Trek Kickoff Ritual server-side (= e-2138 server part)
- docs(release): update README/CHANGELOG for v0.47.0
- chore(release): bump formula to 0.47.0

## [v0.47.0] - 2026-06-19

- Merge pull request #176 from kurogin23mech-source/deploy/ms-88-server-tick-v0.47
- chore: register beacon trek take-over in cmd_help_json + README (= cli-drift CI fix)
- fix(ms-61): credentials.json から identity を auto-read (= e-2132)
- fix(ms-43): explicit WS broadcast after every project write (= e-2128)
- feat(ms-88): Phase 3 state machine + TTL 12min + per-session fanout filter (= e-2107 / e-2109)
- feat(ms-88): Phase 1+2 Trek autonomy harness — consent gate / take-over / pulse-ack (= e-2090 / e-2089 / e-2105 / e-2106)
- docs(release): update README/CHANGELOG for v0.46.0
- chore(release): bump formula to 0.46.0

## [v0.46.0] - 2026-06-19

- Merge pull request #175 from kurogin23mech-source/ms-86-trek-ui-ms-83-dogfood-server-side-ui
- feat(ms-86): live session 表示を他 member + user-stop state まで拡張 (e-2045 step 3+4)
- feat(ms-86): self の live session を working/idle 別に内訳表示 (e-2045 step 2)
- Merge pull request #174 from kurogin23mech-source/ms-84/cloud-store
- feat(ms-86): self の live session 数を member row に小さく表示 (e-2045 step 1)
- refactor(ms-84): _load_session_logs を Store.list_session_logs 経由化 (e-2036)
- refactor(ms-84): cmd_cycle_status の document fetch を Store 経由化 (e-2036)
- refactor(ms-84): cmd_doc_image_upload と project_export source_mode を Store.is_cloud() 経由化 (e-2036)
- refactor(ms-84): cmd_trek_list を Store.list_treks 経由に統一 (e-2036)
- refactor(ms-84): cmd_trek_show を Store.get_trek 経由に統一 (e-2036)
- refactor(ms-84): cmd_doc_add / cmd_doc_update の read 経路を Store 経由化 (e-2036)
- refactor(ms-84): cmd_doc_list / cmd_doc_show を Store 経由に統一 (e-2036)
- refactor(ms-84): trek + document の read 経路を Store 経由に統一 (e-2036)
- docs(release): update README/CHANGELOG for v0.45.0
- chore(release): bump formula to 0.45.0
- feat(ms-86): aggregate state pill + review-pending banner (e-2058 #3+#4)
- feat(ms-86): Trek state の realtime 反映経路 — project frame piggyback (e-2022)
- refactor(ms-84): session log list / show を Store 経由に統一 (e-2036)
- feat(ms-86): NEXT FIRE 時刻 + RECENT ACTIVITY timeline 実装 (e-2019)
- feat(ms-86): halt UI を実 API call で wire-through (e-2018)
- feat(ms-86): 参加 session row 再構成 + task state badge 統合 (e-2017 + e-2058 #1+#2)
- refactor(ms-84): _aggregate_and_persist の session log fetch を Store 経由化 (e-2036)
- refactor(ms-84): _list_other_session_ids を Store 経由に統一 (e-2036)
- refactor(ms-84): session log push を Store 経由に統一 (e-2036)
- refactor(ms-84): cmd_operation_purge を Store 経由に統一 (e-2036)
- refactor(ms-84): cmd_entry_purge を Store 経由に統一 (e-2036)
- refactor(ms-84): cmd_milestone_purge を Store 経由に統一 (e-2036)
- feat(ms-86): Trek scope 行に drill-down (= 展開) 機構を追加 (e-2016)
- feat(ms-84): Phase 2 prep — Store.purge_milestone abstraction (e-2036)
- feat(ms-86): Trek detail page 骨格を 7 ブロック構造に書き換え (e-2015)
- feat(ms-84): Phase 1 — Store.get_milestone fine-grained read (e-2035)

## [v0.45.0] - 2026-06-19

- Merge pull request #164 from kurogin23mech-source/feat/local-cloud-docker-compose
- Merge pull request #173 from kurogin23mech-source/feat/ms-75-trek-autonomous-execution-completion
- feat(ms-75): Trek scope 内 DM の budget gate bypass + bus budget show に bypass 数を可視化 (= e-2044)
- feat(ms-75): beacon trek join に auto-arm を default 化 + --no-arm opt-out + session-start not-armed 警告 (= e-2047)
- feat(ms-75): server-side TTL safety net で working state の silent silence を auto-stall (= e-2067)
- feat(ms-75): bus.mjs CHANNEL_TO_SKILL hardcode で trek 系 channel を AI compliance 介さず自律起動 (= e-2069)
- docs(release): update README/CHANGELOG for v0.44.0
- chore(release): bump formula to 0.44.0
- feat(cli): ローカル開発ログインの口を CLI に追加 (ms-12 e-2041)
- feat(server): ローカルクラウドを DynamoDB Local で永続化 (ms-12 e-1987)
- docs(compose): note Firestore emulator non-persistence + DynamoDB plan (ms-12)
- feat(server): IdP不要のローカル開発ログイン (account分離対応) (ms-12)
- feat(server): add local docker-compose stack for cloud server (ms-12)

## [v0.44.0] - 2026-06-19

- Merge pull request #172 from kurogin23mech-source/feat/ms-75-trek-task-state-machine
- feat(ms-75): Trek task state machine + leader review 強制経路 (= e-2048)
- docs(release): update README/CHANGELOG for v0.43.0
- chore(release): bump formula to 0.43.0

## [v0.43.0] - 2026-06-19

- Merge pull request #171 from kurogin23mech-source/feat/ms-83-scheduler-session-fanout
- feat(ms-83): scheduler が Trek member の live session 全部に fanout する (= e-2036, leader 単独受信からの脱却)
- docs(release): update README/CHANGELOG for v0.42.0
- chore(release): bump formula to 0.42.0

## [v0.42.0] - 2026-06-19

- Merge pull request #170 from kurogin23mech-source/feat/ms-83-scheduler-autonomy-reminder
- feat(ms-83): scheduler payload に Trek 自律権限 reminder を埋め込む (= protocol drift 構造的防止)
- feat(ms-82): pre-commit に UI text 日本語 grep gate を追加 (e-1978)
- feat(ms-82): ハンバーガーメニュー Online Agents 行に renderName 適用 (e-1971)
- feat(ms-82): Trek detail / 一覧ページの UI text を英語化 (e-1976)
- feat(ms-82): server/static/index.html の非 Trek UI text を英語化 (e-1975)
- feat(ms-82): Settings panel から Profile タブを削除 (e-1973)
- feat(ms-82): avatar クリックで開く Profile modal を新設 (e-1972)
- feat(ms-82): Settings 各 section の長文 paragraph を tooltip 化 + 英語化 (e-1974)
- feat(ms-82): CSS hover tooltip card 機構を追加 (e-1970)
- docs(release): update README/CHANGELOG for v0.41.1
- chore(release): bump formula to 0.41.1

## [v0.41.1] - 2026-06-18

- Merge pull request #169 from kurogin23mech-source/fix/ms-83-current-project-id-e2007
- fix(ms-83): _current_project_id cloud-mode fallback (e-2007)
- docs(release): update README/CHANGELOG for v0.41.0
- chore(release): bump formula to 0.41.0

## [v0.41.0] - 2026-06-18

- Merge pull request #168 from kurogin23mech-source/ms-83-trek-server-side-continuity
- feat(ms-83): trek session idle detection + escalation DM (e-2001)
- feat(ms-83): AI autonomous task.add envelope decision (e-2000)
- feat(ms-83): /beacon-trek-execute recognises T1-system envelope (e-1999)
- feat(ms-83): Cloud Scheduler trek tick endpoint + payload builder (e-1997 e-1998)
- feat(ms-83): T1-system envelope mint + dm_gate bypass (e-1995)
- feat(ms-83): trek.meta cadence_minutes + manager_agent_url (e-1994)
- Merge pull request #167 from kurogin23mech-source/ms-75-phase3-trek-aggregation
- feat(ms-75): DM multi-recipient + Trek session-start + sensitivity gate
- feat(ms-75): trek aggregation view + goal_state + timeline + docs filter
- Merge pull request #166 from kurogin23mech-source/ms-76-ai-framework-envelope-tier-spec-ms-75
- Merge remote-tracking branch 'origin/main' into ms-76-ai-framework-envelope-tier-spec-ms-75
- feat(ms-76): operation-trigger unicast default + claim-based receiver (e-1860, e-1604)
- feat(ms-76): Operation execute に disclosure gate AND check を明文化 (e-1841)
- feat(ms-76): Operation setup Skill に tier 必須欄追加 (e-1840)
- feat(ms-76): bus budget grant に T1-only 構造的禁止帯を land (e-1852)
- Merge pull request #165 from kurogin23mech-source/ms-75-trek-ai-framework-operation-pattern
- feat(ms-76): DM Skill に envelope tier 判定セクション追加 (e-1850)
- feat(ms-75): codify Trek scope DM blanket exception (e-1856)
- feat(ms-75): /beacon-trek-execute Skill (e-1868)
- feat(ms-75): Trek-aware trigger system (e-1870)
- docs(release): update README/CHANGELOG for v0.40.0
- chore(release): bump formula to 0.40.0

## [v0.40.0] - 2026-06-18

- Merge pull request #163 from kurogin23mech-source/ms-81-ms-status-assignee-worktree
- feat(ms-81): doctor state-machine warnings + occupations CLI verb (e-1921)
- feat(ms-81): swap /beacon-dispatch workspace verb for start + skill drift detector (e-1920)
- feat(ms-81): transition + done-MS re-open prompts (e-1919)
- fix(ms-81): gate occupation claim with NO_BRANCH/NO_ASSIGNEE + add session-end auto-release (e-1918 follow-up)
- feat(ms-81): session occupation model + worktree_sessions audit log (e-1918)
- feat(ms-81): unify activation entry + project-type detect for milestone start (e-1917)
- feat(ms-81): CLI status write gate — warn before writing to non-active MS (e-1916)
- docs(ms-81): register beacon milestone wait in cmd_help_json (e-1915 follow-up)
- docs(ms-81): add `beacon milestone wait` row to README CLI table (e-1915 follow-up)
- feat(ms-81): waiting status formal CLI + transition rules (e-1915)
- Merge pull request #162 from kurogin23mech-source/ms-78/work
- Merge pull request #161 from kurogin23mech-source/ms-70/work
- feat(ms-78): display_name end-to-end propagation (e-1909)
- feat(ms-70): beacon dm log CLI for approval audit history (e-1923 / e-1718 AC 4)
- Merge pull request #159 from kurogin23mech-source/ms-72/work
- Merge origin/main into ms-72/work: resolve conflicts in desktop/layer.js + regen dist
- Merge pull request #160 from kurogin23mech-source/ms-78/work
- Merge pull request #158 from kurogin23mech-source/ms-70/work
- fix(ms-78): setup prompt に skill install + restart 動線を追加 (UC11-F6 ギャップ補修)
- feat(ms-70): DM approval history audit view (e-1718)
- feat(ms-70): denied notification reply chain to sender (e-1717)
- feat(ms-72): Tauri Rust member + invitation commands + UI parity (e-1774 / e-1779)
- feat(ms-70): beacon dm respond CLI primitive (e-1716)
- feat(ms-70): inline pending-DM banner in bus listen / receive (e-1715)
- feat(ms-78): beacon member invite CLI + display_name 優先表示 (e-1805/e-1807)
- feat(ms-70): cross-session pending DM action flush at session-start (e-1714)
- feat(ms-78): token-based invitation flow + /join landing (e-1803/e-1804)
- feat(ms-70): cross-user DM action authorization gate (e-1713)
- feat(ms-70): bus_event_approvals sidecar subcollection (e-1712)
- docs(release): update README/CHANGELOG for v0.39.0
- chore(release): bump formula to 0.39.0

## [v0.39.0] - 2026-06-17

- feat(ms-80): release-marker auto-clear + PR claim 競合検知 (e-1829 / e-1821)
- feat(ms-80): reviewer 任命動線 + deploy backend 記録 (e-1819 / e-1831)
- feat(ms-78): 招待 UI / CLI に GitHub repo collaborator は範疇外と明示 (e-1806)
- feat(ms-80): PR review DM template + 取り込み戦略の構造防御 (e-1820 / e-1823)
- Merge pull request #157 from kurogin23mech-source/ms-79-beacon-log-retro-retrospect-uc3-uc5
- Merge pull request #156 from kurogin23mech-source/ms-77-onboarding-beacon-init-archaeology-ux
- Merge pull request #155 from kurogin23mech-source/ms-61-cli-skill-forcing-function-drift
- merge e-1862/work into ms-61 branch: cloud push/pull cleanup + resolve conflicts with e-1861 (= cloud off section unified, default picker open/status, alias rename)
- merge e-1861/work into ms-61 branch: local mode removal
- merge e-1859/work into ms-61 branch: doc op CLI fix
- test(ms-79): retrospect fork/Trek/DM 取り込み検証 + source filter (e-1835 / e-1832 / e-1833)
- feat(ms-79): retro / retrospect Skill markdown を ms-79 拡張に対応 (e-1837 / e-1832 / e-1833 / e-1834 / e-1835)
- docs(ms-79): /beacon-log と /beacon-task の責務分界 CORE doc 参照誘導 (e-1818)
- feat(ms-79): /beacon-log Step 4 で actor / source を表示 (e-1815 / e-1817)
- fix(ms-79): /beacon-log honors fork.json target_ms_id (e-1816)
- feat(ms-79): tag auto-op commits with meta.source (e-1817)
- feat(ms-79): retro_prepare uses unified base + catch-up batch (e-1836 / e-1837)
- feat(ms-79): wire cmd_search to retro_query for ms-79 extensions  (e-1832 / e-1833 / e-1834 / e-1835)
- feat(ms-79): retro/retrospect unified query base (e-1836)
- feat(ms-77): extend entry-writing-principle to AI responses (e-1801)
- feat(ms-61): remove local mode, cloud.json is single source of truth (e-1861)
- fix(ms-61): doc update --op flag + list --op filter + frontmatter preservation (e-1859)
- chore(ms-61): align CLI help drift surfaces for cloud upload-initial / force-pull (e-1862 follow-up)
- feat(ms-61): cloud subaction picker default to open/status only, push/pull → special-purpose with explicit aliases (e-1862)
- Merge pull request #154 from kurogin23mech-source/ms-74/work
- Merge pull request #153 from kurogin23mech-source/ms-73/work
- Merge pull request #152 from kurogin23mech-source/ms-72/work
- feat(ms-74): /beacon-cloud Skill — push/pull/off/open 4 subaction (e-1770)
- feat(ms-73): dispatch.py Win parity for 11 session/bus/envelope verbs (e-1762/e-1763/e-1764)
- feat(ms-72): SHARED purity 復旧 — dataSource に member 系 5 メソッド + PLATFORM.accountMenuItemsHTML (e-1772/e-1773/e-1774/e-1775)
- feat(ms-74): /beacon-member Skill — invite/role/remove 二段確認 (e-1769)
- feat(ms-74): /beacon-trek Skill — 8 subaction 統合 (e-1768)
- feat(ms-74): /beacon-dm-respond Skill (e-1767)
- docs(release): update README/CHANGELOG for v0.38.1
- chore(release): bump formula to 0.38.1

## [v0.38.1] - 2026-06-14

- Merge ms-55-amended: follow-up 6 件 (receive-side halt / rollback log / morning doc / dispatch.py mirror / cloud claims / CLI table)
- fix(ms-55): stop signal の receive 側 halt 実装 (e-1721)
- fix(ms-55): cloud-mode active_claims subcollection 永続化 (e-1730)
- fix(ms-55): dispatch.py Windows mirror for 6 coordination verbs (e-1735)
- docs(ms-55): cmd_help_json + README CLI table — 14 coordination verbs (e-1736)
- fix(ms-55): morning briefing → report doc (e-1733)
- fix(ms-55): rollback 履歴記録 — save entry on successful rollback (e-1727)
- docs(release): update README/CHANGELOG for v0.38.0
- chore(release): bump formula to 0.38.0

## [v0.38.0] - 2026-06-14

- chore(ms-55): exempt new coordination CLIs from drift gate (Win parity follow-up)
- Merge ms-55/work: stop / rollback / claim primitives + STUCK detector + morning briefing CLI
- Merge ms-63/work: envelope disclosure_contract + beacon init --sensitivity + T5 schema enforcement
- Merge ms-68/work: entry-writing principle marker + draft display step in write Skills
- feat(ms-55): beacon morning — 4-category briefing of overnight autonomous activity (e-1650)
- feat(ms-55): STUCK signal detector — idle timeout escalation (e-1649)
- feat(ms-55): claim primitives (request / handoff / post) + local persistence (e-1648)
- feat(ms-68): embed draft display step in remaining write Skills (e-1643)
- feat(ms-55): rollback boundary CLI — auto-undo local, report on pushed (e-1647)
- feat(ms-63): T5 in_reply_to chain → T3 disclosure promotion (e-1432 方向 A)
- feat(ms-68): embed draft display step in mid-freq write Skills (e-1642)
- feat(ms-63): beacon init --sensitivity (default high) writes disclosure_policy (e-1428, e-1441)
- feat(ms-68): embed draft display step + autonomous-path exceptions in high-freq write Skills (e-1641)
- feat(ms-55): stop signal CLI + bus broadcast schema (e-1646)
- feat(ms-63): envelope disclosure_contract schema + receive-side gate (e-1428, e-1429, e-1430, e-1431, e-1432, e-1433, e-1443)
- feat(ms-68): embed entry-writing principle marker + doctor check (e-1639, e-1640)
- docs(release): update README/CHANGELOG for v0.37.4
- chore(release): bump formula to 0.37.4

## [v0.37.4] - 2026-06-14

- fix(ms-69): Settings の Archive ボタン無反応 + Export JSON が別プロジェクト
- docs(release): update README/CHANGELOG for v0.37.3
- chore(release): bump formula to 0.37.3

## [v0.37.3] - 2026-06-14

- fix(ms-69): settings dropdown peeks instead of navigating + menu paints once
- docs(release): update README/CHANGELOG for v0.37.2
- chore(release): bump formula to 0.37.2

## [v0.37.2] - 2026-06-14

- refactor(ms-69): My Agents & Treks の CLI ラベルを削除 + Milestones の Graph 機能を完全削除
- fix(ms-69): Settings Projects プルダウンを /api/me/projects 化 + 権限別表示 (e-1659 v3 follow-up)
- docs(ms-52): version-rules + /beacon-push Skill を MS 駆動 bump ルールに改訂
- docs(release): update README/CHANGELOG for v0.37.1
- chore(release): bump formula to 0.37.1

## [v0.37.1] - 2026-06-14

- fix(ms-69): Web UI 9 件の UX 修正 + Settings 機能補完 (e-1659 v3 follow-up)
- docs(release): update README/CHANGELOG for v0.37.0
- chore(release): bump formula to 0.37.0

## [v0.37.0] - 2026-06-14

- feat(ms-69): Web UI Navigation を mock 通りに再構成 (e-1659 v3)
- docs(release): update README/CHANGELOG for v0.36.0
- chore(release): bump formula to 0.36.0

## [v0.36.0] - 2026-06-14

- feat(ms-69): Web UI Trek 詳細をワイヤーフレームに準拠した full-page に refactor (e-1659 v2)
- docs(ms-69): README + bin/beacon usage + help_json に Trek を追加
- docs(release): update README/CHANGELOG for v0.35.0
- chore(release): bump formula to 0.35.0

## [v0.35.0] - 2026-06-14

- Merge pull request #151 from kurogin23mech-source/ms-69-trek-cross-project-cross-session
- feat(ms-69): work item 詳細に Related Treks widget を追加 (e-1664)
- feat(ms-69): Web UI に Treks タブ + trek 詳細ページを追加 (e-1659)
- feat(ms-69): doc.trek_id field + 関連 trek の逆引き / 順引き API (e-1663)
- test(ms-69): ms-55 が依存する trek API contract を pin (e-1657)
- feat(ms-69): beacon trek CLI を cloud-mode 対応 (e-1681)
- feat(ms-69): server に /api/treks/ CRUD + member ops + halt + transfer + summary endpoint (e-1656)
- test(ms-69): trek full-lifecycle smoke (SPEC AC #14) — e-1658
- feat(ms-69): beacon trek stop / resume / transfer-leader (e-1662)
- feat(ms-69): beacon trek plan — scope 編集 CLI (e-1655)
- feat(ms-69): beacon trek member CLI (invite / join / leave) — e-1654
- chore(ms-69): mirror beacon trek in beacon_cli/dispatch.py — Win pipx 対応
- feat(ms-69): beacon trek CLI 基本 CRUD + schema v2 (e-1653)
- feat(ms-69): UI mock + lifecycle 簡素化 (3-state, archived terminal)
- feat(ms-69): trek data schema — top-level collection + dual backend (e-1652)
- chore: fix CLI drift for beacon doc image-upload
- feat(ms-43): doc image upload — agent CLI/API for embedding images in SPECs (e-1660)
- docs(release): update README/CHANGELOG for v0.34.1
- chore(release): bump formula to 0.34.1

## [v0.34.1] - 2026-06-13

- fix(release): rename PyPI distribution to beacon-ai
- docs(release): update README/CHANGELOG for v0.34.0
- chore(release): bump formula to 0.34.0

## [v0.34.0] - 2026-06-13

- refactor: enforce beacon vs beacon-cloud separation principle
- feat(ms-64): apply_operation routes to DynamoDB when backend=dynamodb (e-1631)
- feat(ms-64): prompt profile choice at init / first push when multi-login (e-1633)
- Merge pull request #150 from kurogin23mech-source/ms-64-e1628-spa-cognito
- feat(ms-64): SPA に Cognito Hosted UI redirect flow を追加 (e-1628)
- Merge pull request #149 from kurogin23mech-source/ms-64-cloud-json-profile-auto-switch
- feat(ms-64): cwd cloud.json.profile で自動 profile 切替 (e-1627 follow-up)
- Merge pull request #148 from kurogin23mech-source/ms-64-load-project-consistent-dynamodb
- fix(ms-64): load_project_consistent も DynamoDB に対応 (e-1627 follow-up)
- Merge pull request #147 from kurogin23mech-source/ms-64-e1627-replace-project-dynamodb
- fix(ms-64): cloud push (replace_project) を DynamoDB バックエンドに対応 + auth profile precedence (e-1627 follow-up)
- Merge pull request #146 from kurogin23mech-source/ms-64-e1627-cli-cognito-login
- feat(ms-64): CLI Cognito login flow + /api/auth/config provider switch (e-1627)
- Merge pull request #145 from kurogin23mech-source/ms-64-e1545-cognito-auth
- Merge pull request #144 from kurogin23mech-source/ms-64-e1544-phase2-documents-retros
- feat(ms-64): Cognito User Pool JWT verification path (e-1545)
- feat(ms-64): DynamoDB bus + sessions + envelopes CRUD (e-1544 Phase 3+4)
- feat(ms-64): DynamoDB documents + retros CRUD (e-1544 Phase 2)
- Merge pull request #143 from kurogin23mech-source/ms-64-e1618-server-lib-drift-check
- feat(ms-64): server/ ↔ lib/ name collision drift check (e-1618)
- Merge pull request #142 from kurogin23mech-source/ms-64-e1544-phase1-projects-users
- Merge branch 'main' into ms-64-e1544-phase1-projects-users
- Merge pull request #141 from kurogin23mech-source/hotfix-ms-64-store-name-collision
- hotfix(ms-64): rename server/store.py to store_router (e-1544 follow-up)
- feat(ms-64): DynamoDB projects + users CRUD (e-1544 Phase 1)
- Merge pull request #140 from kurogin23mech-source/ms-64-e1544-store-router-scaffold
- feat(ms-64): store.py router + dynamodb_client skeleton (e-1544 Phase 0)
- Merge pull request #139 from kurogin23mech-source/ms-64-e1542-lambda-entry
- feat(ms-64): Lambda entry point + zip build script (e-1542 Phase A)
- Merge pull request #138 from kurogin23mech-source/feat/ms-64-e1458-profile-url-token-unification
- feat(ms-64): profile-aware desktop + Web UI launch URL + profile list CLI (e-1461)
- feat(ms-64): route api_url + token through profile resolver (e-1458)
- docs(release): update README/CHANGELOG for v0.33.0
- chore(release): bump formula to 0.33.0

## [v0.33.0] - 2026-06-12

- Merge pull request #137 from kurogin23mech-source/feat/ms-54-e1587-cross-project-sessions
- feat(ms-54): cross-project session directory (e-1587)
- Merge pull request #134 from kurogin23mech-source/ms-61-fork-4aa06a
- Merge pull request #135 from kurogin23mech-source/fix/gitignore-iac-private-handoff
- Merge pull request #136 from kurogin23mech-source/feat/ms-64-e1459-bus-profile-aware
- fix(ms-61): e-1573 memo の 3 件 drift を解消、e-1363 を吸収 (e-1574)
- feat(ms-64): channel/bus.mjs を profile-aware に書き換え + Python ↔ Node cross-lang probe test (e-1459)
- feat(ms-61): /beacon-drift-check Skill 新規作成 (e-1572)
- Merge remote-tracking branch 'origin/main' into ms-61-fork-4aa06a
- feat(ms-61): beacon doctor に .beacon/project.json staleness check 追加 (e-1571)
- chore(ms-64): gitignore で iac/ と terraform 作業ファイルを除外 (private 分離)
- feat(ms-61): beacon doctor に Skill ↔ CLI 整合性 check 追加 (e-1570)
- Merge pull request #133 from kurogin23mech-source/ms-64-auth-profile-aware
- feat(ms-64): lib/auth.py profile-aware path resolution (e-1457)
- Merge pull request #132 from kurogin23mech-source/fix/ms-67-fork-stale-cache
- fix(ms-67): force-refresh project cache in forked worktree (e-1554 follow-up)
- Merge pull request #131 from kurogin23mech-source/fix/ms-67-fork-project-json-symlink
- fix(ms-67): symlink .beacon/project.json into forked worktree (e-1554)
- Merge pull request #130 from kurogin23mech-source/ms-67-bclaude-1-worktree-fork-skill-beacon
- feat(ms-67): fork list CLI + /beacon-session-merge-back Skill (e-1553 + e-1552)
- feat(ms-67): session-start surfaces parent info from .beacon/fork.json (e-1551)
- feat(ms-67): /beacon-session-fork Skill + README usage (e-1550)
- feat(ms-67): beacon session fork — 1-command parallel worktree setup (e-1549)
- Merge pull request #129 from kurogin23mech-source/ms-64-cli-skill-profile-ga-aws-byoc
- Merge pull request #128 from kurogin23mech-source/fix/ms-54-bus-heartbeat-shutdown-clear
- fix(ms-54): bus heartbeat body must always include shutdown:false (e-1518)
- Merge pull request #127 from kurogin23mech-source/ms-62-cwd-dm-dm-discover
- fix(ms-62): expose beacon-find-root as a Python console_script (e-1512 follow-up)
- chore(ms-62): mint_fresh_session / find_my_bridge_claim に deprecation warning を追加 (e-1511 phase 1)
- test(ms-62): E2E in-process tests for cloud-first identity (e-1506)
- feat(ms-62): bclaude bootstrap + lib/session.py に server-first 経路を追加 (e-1510)
- feat(ms-62): dm_discover server-first refactor + picker project annotation (e-1502, e-1504)
- feat(ms-62): server identity endpoints (/api/me/projects, /machine, /heartbeat) (e-1509)
- feat(ms-62): Skill 群の .beacon/project.json チェックを walk-up に統一 (e-1512)
- Merge pull request #126 from kurogin23mech-source/fix/ms-43-dm-discover-bus-mjs-needle
- fix(ms-43): dm_discover dual-needle for cross-project bridge discovery (e-1498)
- feat(ms-65): branch/workspace 乖離 warning を session-start と pre-commit に追加 (e-1481)
- feat(ms-65): /beacon-dispatch に Task Mode を追加 (e-1480、e-1221 吸収)
- feat(ms-65): cwd-aware milestone start: main root → worktree, in worktree → in-place (e-1477)
- feat(ms-65): worktree creation helper in lib/worktree.py (e-1476)
- Merge pull request #125 from kurogin23mech-source/fix/ms-43-webui-milestones-disappear-v2-snapshot
- fix(ms-43): rehydrate milestones from subcollection in _on_snapshot v2 broadcast (e-1473)
- docs(release): update README/CHANGELOG for v0.32.0
- chore(release): bump formula to 0.32.0
- feat(ms-64): profile resolver + silent migration (e-1456)

## [v0.32.0] - 2026-06-11

- Merge pull request #124 from kurogin23mech-source/fix/ms-57-e1460-per-bclaude-session-id
- fix(ms-57): per-bclaude session_id via bridges/<sid>.json + pid-tree resolver (e-1460 Phase 1)
- Merge pull request #123 from kurogin23mech-source/feat/ms-60-bus-process-title-e1466
- feat(ms-60): tag bus.mjs process.title by cwd for cross-project pkill safety (e-1466)
- feat(ms-54): bus ack --event + Skill auto-ack forcing function (e-1423)
- fix(ms-54): bridge writes last_active to local session.json (e-1424)
- Merge branch 'main' of https://github.com/kurogin23mech-source/beacon
- feat(ms-60): emit AUTONOMOUS imperative on MCP push route (e-1417 prototype)
- fix(ms-55): doc CLI 2 bugs found in PE cross-project dogfood (e-1413 follow-up)
- docs(release): update README/CHANGELOG for v0.31.0
- chore(release): bump formula to 0.31.0

## [v0.31.0] - 2026-06-10

- docs(ms-54): /beacon-dm-send receipt sleep 短縮 + heredoc 規約展開 (e-1400 + e-1401)
- feat(ms-54): slim ping MCP <channel> notification, defer full body to inbox-hook (e-1403)
- docs(release): update README/CHANGELOG for v0.30.0
- chore(release): bump formula to 0.30.0

## [v0.30.0] - 2026-06-10

- feat(ms-54): unify /beacon-dm-send and /beacon-dm-reply into single Skill
- feat(ms-60): server-side enforce envelope on 5 high-risk endpoints (e-1344)
- feat(ms-61): bus send --to dead-session live-check gate (e-1402)
- docs(release): update README/CHANGELOG for v0.29.0
- chore(release): bump formula to 0.29.0

## [v0.29.0] - 2026-06-10

- fix(ms-60): separate bridge watermark from inbox cursor (autonomous loop hand-off bug)
- fix(ms-60): mirror bus_auto_execute_channels into local project.json (e-1396)
- feat(ms-60): bus.mjs bridge integrated Operation scheduler (e-1390 Phase 1)
- fix(ms-60): mint T2 envelope in operation trigger bus push (e-1393)
- docs(release): update README/CHANGELOG for v0.28.0
- chore(release): bump formula to 0.28.0

## [v0.28.0] - 2026-06-09

- Merge pull request #122 from kurogin23mech-source/ms-60-tier-2-envelope-spec-trigger-awake
- feat(ms-54): structural cross-project DM pre-flight in `bus send` (ms-60 follow-up)
- fix(ms-17): /beacon-dispatch subagent permission preflight (e-1221)
- feat(ms-60): inbox autonomous action block + Skill budget gate (e-1384 / e-1340 Phase B)
- feat(ms-60): operation autonomous wake + execute foundation (e-1340 Phase A)
- docs(ms-60): document operation approve/revoke in README + cmd_help_json (e-1339 drift follow-up)
- feat(ms-60): CLI for operation approve/revoke + show envelope section (e-1339 step 3+4)
- feat(ms-60): server endpoints for operation envelope approve/revoke/list (e-1339 step 2)
- feat(ms-60): approved_actions syntax module + tier-aware envelope wildcards (e-1339 step 1)
- fix(ms-54): align CLI session_id with bus.mjs bridge via local claim file (e-1331 quick fix)
- chore(ms-53): bump TrailNode capability to 2026-06-09.2 (v0.27.0)
- docs(release): update README/CHANGELOG for v0.27.0
- chore(release): bump formula to 0.27.0

## [v0.27.0] - 2026-06-09

- feat(ms-54): session transparency in 4 + 1 layers (e-1369)
- chore(ms-53): bump TrailNode capability version to 2026-06-09.1 (v0.26.0)
- docs(release): update README/CHANGELOG for v0.26.0
- chore(release): bump formula to 0.26.0

## [v0.26.0] - 2026-06-09

- fix(ms-43): Skill drift fixes — session log read, summary path, dm-send PYTHONPATH (e-1360 + e-1364 + e-1362 short-term)
- feat(ms-54): DM read receipt + directory email attribution (e-1348 + e-1349)
- Merge pull request #121 from kurogin23mech-source/worktree-agent-acac8c87f3d98c8b0
- Merge remote-tracking branch 'origin/main' into worktree-agent-acac8c87f3d98c8b0
- Merge pull request #120 from kurogin23mech-source/worktree-agent-a423a1477ff2c7512
- Merge remote-tracking branch 'origin/main' into worktree-agent-a423a1477ff2c7512
- Merge pull request #119 from kurogin23mech-source/worktree-agent-aded8b6de59e28147
- Merge remote-tracking branch 'origin/main' into worktree-agent-aded8b6de59e28147
- Merge pull request #118 from kurogin23mech-source/worktree-agent-aa74255d527ef97b3
- Merge remote-tracking branch 'origin/main' into worktree-agent-aa74255d527ef97b3
- Merge pull request #117 from kurogin23mech-source/worktree-agent-a7444d64d05ceba72
- Merge remote-tracking branch 'origin/main' into worktree-agent-a7444d64d05ceba72
- Merge pull request #116 from kurogin23mech-source/worktree-agent-ad8a083d851515c3c
- Merge remote-tracking branch 'origin/main' into worktree-agent-ad8a083d851515c3c
- Merge pull request #115 from kurogin23mech-source/worktree-agent-a230f49e94281f3fc
- Merge remote-tracking branch 'origin/main' into worktree-agent-a230f49e94281f3fc
- Merge pull request #114 from kurogin23mech-source/worktree-agent-a4f9d65ebf4a08f18
- Merge remote-tracking branch 'origin/main' into worktree-agent-a4f9d65ebf4a08f18
- Merge pull request #113 from kurogin23mech-source/worktree-agent-abc3b4842f58001d7
- Merge remote-tracking branch 'origin/main' into worktree-agent-abc3b4842f58001d7
- Merge pull request #112 from kurogin23mech-source/worktree-agent-a33a6f112dd4333fc
- Merge remote-tracking branch 'origin/main' into worktree-agent-a33a6f112dd4333fc
- refactor(ms-54): heartbeat responsibility separation post Option C (e-1319)
- refactor(ms-54): T5 allowlist drift prevention via cross-lang probe test (e-1306)
- feat(ms-52): record version on release/deploy/push entries (e-1274)
- chore(ms-4): archive legacy tmux/curses dashboard (e-764)
- feat(ms-43): expose Beacon server version in /health + UI display (e-1273)
- feat(ms-53): rewrite manifest to TrailNode declarative install schema (e-1329 a+b)
- refactor(ms-39): unify auth checks via _require_project_role (e-1257)
- feat(ms-44): pip-installable bclaude entry-point for Win/pip paths (e-1328)
- fix(ms-43): reset search state on project switch (e-1023)
- feat(ms-57): Tauri Rust binding for cloud_list_session_logs (e-1073)
- feat(ms-43): add retro/report to Documents scope filter (e-1277)
- chore(trailnode): bump capability version to 2026-06-08.3 (v0.25.0)
- docs(release): update README/CHANGELOG for v0.25.0
- chore(release): bump formula to 0.25.0

## [v0.25.0] - 2026-06-09

- feat(ms-54): cross-project DM discovery + local-mode friendly error (e-1330)
- chore(trailnode): bump capability version to 2026-06-08.2 (v0.24.0)
- docs(release): update README/CHANGELOG for v0.24.0
- chore(release): bump formula to 0.24.0

## [v0.24.0] - 2026-06-09

- Merge pull request #111 from kurogin23mech-source/feat/ms-54-true-heartbeat-poll-gated
- Merge pull request #110 from kurogin23mech-source/feat/ms-54-beacon-dm-skills
- Merge pull request #109 from kurogin23mech-source/fix/ms-44-windows-bash-delegation
- feat(ms-54): /beacon-dm-send + /beacon-dm-reply Skills for stable DM UX
- feat(ms-54): poll-gated heartbeat for true session liveness (e-1318)
- fix(ms-44): skip bash delegation on Windows to avoid mojibake (e-1311)
- chore(trailnode): bump capability version to 2026-06-08.1 + add .trailnodeignore
- docs(release): update README/CHANGELOG for v0.23.0
- chore(release): bump formula to 0.23.0

## [v0.23.0] - 2026-06-08

- Merge pull request #108 from kurogin23mech-source/feat/ms-54-persistence-poisoning-defense
- Merge pull request #107 from kurogin23mech-source/feat/ms-54-bus-envelope-client-adoption
- Merge pull request #106 from kurogin23mech-source/fix/ms-54-envelope-secret-hardening
- Merge pull request #105 from kurogin23mech-source/fix/ms-54-chain-depth-invariant
- feat(ms-54): persistence poisoning defense via --bus-origin flag (e-1293)
- feat(ms-54): bus envelope client-side adoption (e-1290)
- fix(ms-54): refuse-to-start when BEACON_ENVELOPE_SECRET unset in production (e-1291)
- fix(ms-54): tighten chain_depth invariant to 0 <= depth <= limit (e-1292)
- Merge pull request #104 from kurogin23mech-source/feat/ms-54-bus-injection-defense-phase1
- Merge pull request #103 from kurogin23mech-source/fix/ms-17-prepare-worktree-head
- Merge pull request #102 from kurogin23mech-source/fix/ms-43-doc-add-scope
- Merge pull request #101 from kurogin23mech-source/fix/ms-43-copy-link-project-id
- test(ms-54): end-to-end envelope integration tests (e-1155)
- feat(ms-54): wire envelope verify + audit into bus receive path (e-1155)
- fix(ms-17): beacon log --prepare resolves worktree HEAD correctly (e-1227)
- feat(ms-54): bus envelope schema + 9-step verify pipeline (e-1155)
- fix(ms-43): doc add --scope accepts report and retro (e-1222)
- fix(ms-43): Web UI project switch updates URL projectId (e-1275)
- docs(release): update README/CHANGELOG for v0.22.0
- chore(release): bump formula to 0.22.0

## [v0.22.0] - 2026-06-08

- Merge pull request #100 from kurogin23mech-source/ms-54/work
- feat(ms-54): bclaude wrapper with opt-out gate (e-1167)
- feat(ms-54): auto-install with opt-out gate (e-1238 部分)
- feat(ms-54): channel uninstall + opt-out + status (e-1266)
- Merge pull request #99 from kurogin23mech-source/chore/test-suite-state-pollution-and-stale-tests
- chore(test): 状態汚染と stale テストを解消、全 suite を green に戻す
- docs(release): update README/CHANGELOG for v0.21.6
- chore(release): bump formula to 0.21.6

## [v0.21.6] - 2026-06-08

- Merge pull request #98 from kurogin23mech-source/ms-39/work
- Merge pull request #97 from kurogin23mech-source/ms-46/work
- Merge pull request #96 from kurogin23mech-source/ms-43/work
- fix(ms-46): Tauri 検索の local fallback で entry-id 完全一致を拾う (e-1228)
- fix(ms-39): WS endpoint で他人のプロジェクトが読める穴を塞ぐ + 認可ヘルパー統合 (e-1252 + e-1254)
- fix(ms-43): empty state から Existing Project セクションを削除 (e-1253)
- docs(release): update README/CHANGELOG for v0.21.5
- chore(release): bump formula to 0.21.5

## [v0.21.5] - 2026-06-08

- Merge pull request #95 from kurogin23mech-source/fix/ms-44-e1250-isTokenExpired-b64url
- fix(ms-44): isTokenExpired と admin.html も base64url 対応に統一 (e-1250)
- docs(release): update README/CHANGELOG for v0.21.4
- chore(release): bump formula to 0.21.4

## [v0.21.4] - 2026-06-08

- Merge pull request #94 from kurogin23mech-source/fix/ms-44-e1247-base64url-jwt
- fix(ms-44): JWT payload を base64url 対応で decode する (e-1248)
- docs(release): update README/CHANGELOG for v0.21.3
- chore(release): bump formula to 0.21.3

## [v0.21.3] - 2026-06-08

- Merge pull request #93 from kurogin23mech-source/fix/ms-44-e1246-coop-signin
- fix(ms-44): COOP ヘッダで新規ユーザーの Web サインインを通す (e-1246)
- docs(release): update README/CHANGELOG for v0.21.2
- chore(release): bump formula to 0.21.2

## [v0.21.2] - 2026-06-08

- Merge pull request #92 from kurogin23mech-source/fix/ms-43-e1243-empty-state-ui
- chore(ms-43): add join-by-id to WEB_ONLY_ACTIONS allowlist
- fix(ms-43): 新規ユーザーの sign-in 後 empty state UI (e-1243)
- docs(release): update README/CHANGELOG for v0.21.1
- chore(release): bump formula to 0.21.1

## [v0.21.1] - 2026-06-08

- Merge pull request #91 from kurogin23mech-source/fix/ms-44-e1240-oauth-verification
- fix(ms-44): Google OAuth verification 通過の前提整備 (e-1240)
- docs(release): update README/CHANGELOG for v0.21.0
- chore(release): bump formula to 0.21.0

## [v0.21.0] - 2026-06-08

- Merge pull request #90 from kurogin23mech-source/feat/writing-principle-all-skills
- feat(ms-43): 「平易に書く」を Beacon 全体哲学として 21 Skill に直接埋め込み
- Merge pull request #86 from kurogin23mech-source/fix/ms-54-bus-guardrails-1145-1193
- Merge remote-tracking branch 'origin/main' into fix/ms-54-bus-guardrails-1145-1193
- Merge pull request #89 from kurogin23mech-source/ms-43-e-809-documents-ws-push
- Merge pull request #88 from kurogin23mech-source/fix/ms-46-e-750-retros-render
- Merge pull request #87 from kurogin23mech-source/fix/complete-summary-deprecation
- feat(ms-43): Documents タブを WebSocket push で reactive 化 (e-809)
- feat(ms-43): entry-writing-principle CORE doc + 4 Skill prompt 参照を追加
- fix(ms-46): Tauri Documents タブで W22 retro が表示されない問題を修正 (e-750)
- feat(ms-57): complete summary deprecation — Skill / CLI / API / docs (e-1040)
- fix(ms-54): bus guardrail を server/CLI/MCP の 3 経路で揃える (e-1145 + e-1193)
- Merge pull request #83 from kurogin23mech-source/ms-54-dm-server-side-routing
- Merge pull request #84 from kurogin23mech-source/fix/ms-54-bus-directory-heartbeat-e1189
- Merge pull request #82 from kurogin23mech-source/fix-e855-local-lock-deadlock-retry
- Merge pull request #85 from kurogin23mech-source/ms-44/e-854-context-monitor-python-port
- feat(ms-44): context-usage-monitor を Python port、Windows 環境で動作可能に (e-854)
- fix(ms-54): bus directory heartbeat を PostToolUse hook で周期化 (e-1189)
- fix(ms-54): bus DM の 3 層欠陥を server-side enforce で塞ぐ (e-1209)
- fix(ms-44): local mode file lock の高並行 deadlock を解消 (e-855)
- Merge pull request #81 from kurogin23mech-source/ms-59-firestore-subcollection-migration-cli
- feat(ms-44): release.yml fan-out に PyPI publish step を追加 (e-1190)
- fix(ms-53): TrailNode push の version race を Firestore transaction で塞ぐ (e-1163)
- Merge pull request #80 from kurogin23mech-source/ms-tbd-firestore-1mib-unblock
- feat(server): v1→v2 migration endpoint + replace_project v2 hardening (Firestore 1MiB unblock)
- feat(ms-54): bus subcommand を Python dispatch に port + --project flag で cross-project DM/directory 成立 (e-1151)
- fix(ms-57): セッションノートを「意思決定の記録」中心に書き換え (e-1195)
- chore(release): align manifest.json to v0.20.1
- docs(release): update README/CHANGELOG for v0.20.1
- chore(release): bump formula to 0.20.1

## [v0.20.1] - 2026-06-07

- Merge pull request #79 from kurogin23mech-source/ms-44-v0.21.0-bugfix
- fix(ms-44): Win の beacon task add でフィールド永続化、env var 経由パスを修復 (e-1192)
- fix(ms-44): hook command を install-location 非依存に + doctor で shadow 検知 (e-1170)
- fix(ms-54): Win subprocess の npm 解決 + bus.mjs ログ fail-soft 化 (e-1191)
- fix(ms-44): manifest.json recipe を python3 -m pip に + version 0.21.0 同期
- docs(release): update README/CHANGELOG for v0.20.0
- chore(release): bump formula to 0.20.0

## [v0.20.0] - 2026-06-07

- Merge pull request #78 from kurogin23mech-source/ms-54-e1159-mcp-json-os-path-final
- Merge pull request #77 from kurogin23mech-source/ms-54-e1169-channel-packaging
- Merge pull request #76 from kurogin23mech-source/ms-44-e1171-dispatch-channel-parity
- Merge pull request #75 from kurogin23mech-source/ms-54-e1173-session-start-mcp-detect
- feat(ms-54): .mcp.json を OS detect で生成、Windows 経路を成立させる (e-1159)
- feat(ms-54): channel/ packaging for brew + pypi + install-aware path resolution (e-1169)
- feat(ms-44): Python dispatch parity for session id / channel install + drift lint (e-1171)
- feat(ms-54): session-start で beacon-bus channel 未 install を検出 (e-1173)
- docs(release): update README/CHANGELOG for v0.19.0
- chore(release): bump formula to 0.19.0

## [v0.19.0] - 2026-06-07

- Merge pull request #66 from kurogin23mech-source/ms-8-trunk-branch-auto-version
- docs(release): update README/CHANGELOG for v0.18.0
- chore(release): bump formula to 0.18.0
- feat(trailnode/ms-8): auto-version + trunk/branch routing at push time (e-85)

## [v0.18.0] - 2026-06-07

- Merge pull request #74 from kurogin23mech-source/ms-54-trigger-bus-dogfood
- feat(ms-54): beacon channel install + beacon session id + session-start heartbeat (e-1150, e-1152)
- feat(ms-54): beacon-bus Claude Code Channel MCP server (e-1152)
- docs(release): update README/CHANGELOG for v0.17.0
- chore(release): bump formula to 0.17.0

## [v0.17.0] - 2026-06-07

- Merge pull request #73 from kurogin23mech-source/ms-54-trigger-bus-dogfood
- feat(ms-54): mirror trigger fires to the bus — UC2 dogfood (e-1136)
- Merge pull request #72 from kurogin23mech-source/ms-54-bus-armed-skill
- feat(ms-54): /beacon-bus-armed Skill — autonomous DM mode setup
- docs(release): update README/CHANGELOG for v0.16.0
- chore(release): bump formula to 0.16.0

## [v0.16.0] - 2026-06-07

- Merge pull request #71 from kurogin23mech-source/ms-54-bus-budget
- feat(ms-54): bus budget gate — replies require human approval by default (e-1000)
- docs(release): update README/CHANGELOG for v0.15.0
- chore(release): bump formula to 0.15.0

## [v0.15.0] - 2026-06-07

- Merge pull request #70 from kurogin23mech-source/ms-54-bus-inbox
- feat(ms-54): bus inbox hook — auto-surface unread DMs in AI context (e-1140)
- docs(release): update README/CHANGELOG for v0.14.2
- chore(release): bump formula to 0.14.2

## [v0.14.2] - 2026-06-07

- Merge pull request #69 from kurogin23mech-source/ms-54-bus-index-fix
- fix(ms-54): drop Firestore composite-index requirement for bus channel filter
- docs(release): update README/CHANGELOG for v0.14.1
- chore(release): bump formula to 0.14.1

## [v0.14.1] - 2026-06-07

- Merge pull request #68 from kurogin23mech-source/ms-54-directory-fix
- fix(ms-54): surface session_id in directory query response (e-1134 hotfix)
- docs(release): update README/CHANGELOG for v0.14.0
- chore(release): bump formula to 0.14.0

## [v0.14.0] - 2026-06-07

- Merge pull request #67 from kurogin23mech-source/ms-54-directory
- Merge pull request #65 from kurogin23mech-source/ms-54-rendezvous
- Merge pull request #64 from kurogin23mech-source/ms-54-ws-push
- feat(ms-54): bus directory query — pick DM target by user/machine/agent (e-1134)
- feat(ms-54): rendezvous CLI + delivery field (e-999 + e-1135 minimal)
- feat(ms-54): per-recipient bus cursor — at-least-once + forward-only ack (e-998)
- feat(ms-54): WS push for /bus events (e-997)
- feat(ms-54): minimal /bus transport — POST + append-only + cursor read (e-996)
- docs(release): update README/CHANGELOG for v0.13.0
- chore(release): bump formula to 0.13.0

## [v0.13.0] - 2026-06-06

- Merge pull request #63 from kurogin23mech-source/ms-58-beacon-trailnode-dogfood
- Merge pull request #62 from kurogin23mech-source/ms-57-e2e-hermetic-fix
- fix(ms-57): make e2e script hermetic vs CLAUDE_CODE_SESSION_ID (e-1042)
- feat(ms-58): add TrailNode manifest.json for org-internal distribution (e-1128)
- Merge pull request #61 from kurogin23mech-source/fix/auto-note-content-enrichment
- fix(monitor): auto-enrich threshold notes so they aren't empty templates
- Merge pull request #60 from kurogin23mech-source/ms-57-notes-session-log-summary
- test(ms-57): fix Windows teardown — restore CWD before TemporaryDirectory cleanup
- merge: integrate Windows ms-57 e-1035 part 1 (env-var-first session id)
- test(ms-57): single-host e2e script for session log flow (e-1042 partial)
- feat(ms-57): Session tab with Notes/Session Log toggle (e-1041)
- feat(ms-57): deprecate beacon summary + drop Session Context banner (e-1040)
- feat(ms-57): session-end + rescue CLI commands (e-1038 + e-1039)
- feat(ms-57): session log collection + aggregation core (e-1037)
- feat(ms-57): tag session notes with session_id (e-1036)
- feat(ms-57): tag commit / PR entries with meta.session_id (e-1062)
- feat(ms-57): cloud session registry + debounced heartbeat sync (e-1063)
- Merge pull request #59 from kurogin23mech-source/ms-5/server-app-type-gate
- feat(ms-57): mint local session_id + heartbeat per CLI exec (e-1035 slice 1)
- feat(trailnode/ms-5): accept 4 capability types in server push gate
- Merge pull request #58 from kurogin23mech-source/trailnode/ms-3-e32-org-authz
- feat(trailnode): manifests endpoint に org 越境防止認可を追加 (ms-3 e-32)
- Merge pull request #57 from kurogin23mech-source/trailnode/ms-3-e31-list-endpoint
- feat(trailnode): manifests 一覧 endpoint で差分同期を提供 (ms-3 e-31)
- Merge pull request #56 from kurogin23mech-source/trailnode/ms-3-pull-timestamp-fix
- fix(trailnode): pull endpoint で updated_at / deleted_at の Timestamp 変換漏れ (ms-3 e-30 hotfix)
- docs(release): update README/CHANGELOG for v0.12.0
- chore(release): bump formula to 0.12.0
- feat(ms-57): session identity primitive (e-1035 part 1)

## [v0.12.0] - 2026-06-05

- Merge pull request #55 from kurogin23mech-source/ms-37-onboarding-polish
- feat(ms-37): onboarding polish — brew caveats / setup output / init defaults (e-519/520/539/540)
- Merge pull request #54 from kurogin23mech-source/ci-drop-macos-x64
- ci: drop macOS-x64 from Desktop build matrix
- Merge pull request #53 from kurogin23mech-source/trailnode/ms-3-manifest-fields-e30
- Merge pull request #51 from kurogin23mech-source/ms-37-windows-hook-path
- fix(ms-37): migrate stale PostCompact hook path too (e-1043 follow-up)
- Merge pull request #52 from kurogin23mech-source/ms-14-purge-owner-only
- fix(ms-37): write bash-safe hook paths on Windows (e-1043)
- feat(ms-14): purge endpoints owner-only — defense against multi-user misops (e-1030)
- feat(trailnode): manifest に updated_at + deleted_at field を追加 (ms-3 e-30)
- Merge pull request #50 from kurogin23mech-source/remove-trash-tab-and-restore
- refactor(ms-14): remove Trash tab + restore endpoints (e-1006/e-1011/e-827 cancel)
- docs(release): update README/CHANGELOG for v0.11.1
- chore(release): bump formula to 0.11.1

## [v0.11.1] - 2026-06-05

- Merge pull request #49 from kurogin23mech-source/fix-ms43-tauri-state-init
- fix(ms-43): Tauri cloud project bounce + WS-open flash (e-1024)
- docs(release): update README/CHANGELOG for v0.11.0
- chore(release): bump formula to 0.11.0

## [v0.11.0] - 2026-06-05

- Merge pull request #48 from kurogin23mech-source/ms-43-entry-id-search
- Merge pull request #45 from kurogin23mech-source/ms-14-changelog-sweep
- Merge pull request #47 from kurogin23mech-source/ms-53/orgs
- feat(ms-43): search q matches entry id / doc_id by number (e-1010)
- feat(trailnode): organization scope — server-side OrgService + capability authz (TrailNode ms-6)
- Merge pull request #44 from kurogin23mech-source/ms-31-stop-hook-fix
- Merge pull request #43 from kurogin23mech-source/ms-14-cloud-trash-restore
- Merge pull request #46 from kurogin23mech-source/ms-39-hook-observability
- fix(ms-39): flatten newlines in bash hook debug log (review nit, e-940)
- feat(ms-39): BEACON_HOOK_DEBUG observability for post-commit hook (e-940)
- feat(ms-14): cloud changelog persistence + 30-day trash sweep (e-825 + e-826/e-991 retention)
- fix(ms-31): Stop hook must use hookSpecificOutput.additionalContext
- feat(ms-14): cloud doc trash/restore + unified Trash tab (e-826 / e-991)
- Merge pull request #42 from kurogin23mech-source/ms-14-doc-trash-restore
- feat(ms-14): doc trash + restore in local mode (e-973)
- Merge pull request #41 from kurogin23mech-source/ms-32-done-reason-required
- feat(ms-32): require --reason on done/observe + Web UI auto-link reasons (e-976)
- Merge pull request #40 from kurogin23mech-source/ms-14-trash-export
- feat(ms-14): trash + restore for milestones and tasks (e-826)
- feat(ms-14): project export/import — full snapshot ZIP backup (e-828)
- docs(release): update README/CHANGELOG for v0.10.0
- chore(release): bump formula to 0.10.0

## [v0.10.0] - 2026-06-05

- Merge pull request #39 from kurogin23mech-source/ms-52-remove-health-assertion
- fix(ms-52): drop /health version assertion from release.yml fan-out (e-960 retro)
- Merge pull request #38 from kurogin23mech-source/ms-53-trailnode-capability-registry-beacon
- feat(ms-53): TrailNode capability registry on beacon-api-prod (e-978/979/980)
- docs(release): update README/CHANGELOG for v0.9.2
- chore(release): bump formula to 0.9.2

## [v0.9.2] - 2026-06-05

- Merge pull request #37 from kurogin23mech-source/ms-52-fix-fanout-perms
- fix(ms-52): release.yml fan-out needs `actions: write` permission (e-960 finding #3)
- docs(release): update README/CHANGELOG for v0.9.1
- chore(release): bump formula to 0.9.1

## [v0.9.1] - 2026-06-05

- Merge pull request #36 from kurogin23mech-source/ms-52-fix-fanout-pyimport
- fix(ms-52): release.yml fan-out + /health import-safe version source (e-960 finding)
- docs(release): update README/CHANGELOG for v0.9.0
- chore(release): bump formula to 0.9.0

## [v0.9.0] - 2026-06-05

- Merge pull request #35 from kurogin23mech-source/ms-52-forcing-function-release-pipeline-ai
- feat(ms-52): auto-derive release-<version> trigger from latest v* tag (e-952)
- feat(ms-52): /beacon-push routes release.yml-first, demotes manual tag (e-959)
- feat(ms-52): release-due trigger fires on feat 3+ or fix 5+ since last v* tag (e-958)
- fix(ms-52): release-build.yml accepts v* tags + release.yml fans out (e-954)
- fix(ms-52): release.yml fans out to deploy-cloud-run.yml + /health version (e-953)
- docs(ms-43): list ms-40/41 skills in README Skills table (e-682)
- chore: gitignore .beacon-design/ (internal pitch deck work area)
- docs(release): update README/CHANGELOG for v0.8.0
- chore(release): bump formula to 0.8.0

## [v0.8.0] - 2026-06-03

## [v0.7.2] - 2026-06-03

## [v0.7.1] - 2026-06-03

## [v0.7.0] - 2026-06-03

## [v0.6.0] - 2026-06-02

- docs(readme): cross-OS install matrix + pipx + Tauri Desktop guidance (ms-44)
- feat(skill,ci): OS-specific Tauri install hint + cross-OS CLI smoke job (ms-44 e-778 e-779)
- feat(cli): wire 'beacon cloud push' / 'cloud pull' on PowerShell (ms-44)
- feat(skill): beacon-log Step 1.9 adds "unverified facets" tag for audit pointers (ms-5)
- fix(windows): UTF-8 follow-up for subprocess + legacy trigger files (ms-44 #19 #21)
- fix(windows): force UTF-8 on stdout + all open() + wire bash-less cloud nav (ms-44 #19 #20 #21)
- fix(windows): cross-platform file locking + symlink-with-copy-fallback for pre-commit hook (ms-44)
- feat(cli): wire pr / issue / member subcommands through PowerShell dispatch (ms-44)
- feat(cli): wire 'beacon auth login|logout|status' through PowerShell dispatch (ms-44)
- Merge pull request #17 from kurogin23mech-source/ms-44/work
- feat(skill): AC-based self-judgment in beacon-log Step 1.9 (ms-5 e-791)
- feat(cli,dispatch): wire 'beacon skill install' for PowerShell + wheel layout (ms-44 e-777 e-813)
- feat(packaging,hooks): bundle skills in wheel + cross-platform Python hooks (ms-44 e-777 e-811 e-812)
- Merge pull request #15 from kurogin23mech-source/ms-44/work
- feat(cli): PowerShell-native dispatch for Day-1 commands (ms-44 e-695)
- Merge pull request #13 from kurogin23mech-source/ms-44/work
- fix(ui): preserve IME composition in the global search box
- fix(ui): partial-render falls back to full render when shell isn't mounted
- feat(ui): move search to shell header, exclusive facet chips, preserve search on result click
- fix(ui): preserve loading state instead of bouncing back to project selector
- Merge pull request #12 from kurogin23mech-source/ms-43/work
- feat(ui,cli): deep-link hashes + milestone done/observe --reason + skill install PostCompact (ms-43 e-618 e-672 e-674)
- feat(skill): session-start/end + retro magic (ms-43 e-564 e-566 e-567 e-568 e-570)
- feat(ui): cross-entity search + Documents tab filter (ms-43 e-616 e-631)
- feat(packaging): scaffold pyproject.toml + Python entry-point for cross-OS install (ms-44 e-695)
- fix(hook): post-commit-hook drops heredoc bodies before pattern match (ms-43 e-613)
- feat(packaging): scaffold cross-platform release pipeline + WinGet/cask manifests (ms-44 e-696)
- docs(install): rewrite INSTALL.md OS-by-OS for cross-platform distribution (ms-44 e-697/e-730)
- fix(cli): task update accepts motivation/ac/behavior/priority (ms-43 e-553)
- docs(deploy): fix gcloud flag — --build-arg → --set-build-env-vars (ms-46)
- fix(arch): task counts disappear in Tauri — 3-layer defense (ms-46 e-755/756/757)
- feat(arch): DataSource adapter — SHARED data fetching through interface (ms-46 e-728)
- feat(arch): renderShell to SHARED — single-source tab-bar/section dispatch (ms-46 e-743)
- feat(arch,skill): Tauri Operations/Notes tab + browser-explicit open (ms-46)
- fix(arch): entry-detail-modal default to display:none in CSS (ms-46)
- feat(arch): frontend drift detector + pre-commit integration (ms-46 e-744)
- feat(tauri): cloud WS live-update client for cloud mode (e-738 / e-723)
- feat(tauri): cloud auth token commands + CSP for WS connect (prep for e-723)
- refactor(arch): move entry-detail-modal into SHARED for Tauri parity (ms-46)
- refactor(arch): handleCommonAction in SHARED + auto-install dev hook (ms-46)
- feat(arch): unify connection indicator + add Tauri rebuild warning hook (ms-46)
- feat(desktop,arch): kill Tauri 2s polling + add pre-commit dist sync hook (ms-46)
- docs(release): update README/CHANGELOG for v0.5.0
- chore(release): bump formula to 0.5.0

## [v0.5.0] - 2026-05-30

- feat(skill,desktop): UC1/UC2 polish — Tauri scroll fix, /beacon-init v2.2, session-start v0.7, single-instance plugin
- feat(skill): /beacon-init v2 — explicit name/objective form, post-confirmation mkdir, opt-in roadmap chain
- feat(skill): align init/roadmap/vision/spec with バイブコーダー Philosophy
- fix(skill): /beacon-spec stops asking confirmation for AI-inferable sections
- fix(skill): /beacon-spec ends at MS-planning question, not task-by-task
- fix(skill): show document save location after vision/spec write (mode-aware)
- fix(skill): /beacon-init adds one terminal confirmation before irreversible init
- feat(skills): polish sweep — "Act first, confirm next-step" across dialog skills
- fix(skill): explain what /beacon-roadmap does instead of just naming the slash command
- feat(skill): default to local mode, cloud opt-in only on explicit mention
- Merge pull request #11 from kurogin23mech-source/ms-42/work
- feat(pr,skill): review_history + /beacon-onboard + push generalisation (e-609,e-627,e-578)
- feat(pr,dispatch,release): commit↔PR link + dynamic dep check + notify trigger (e-610,e-602,e-580)
- feat(deploy,ms,ui): rollback + decision-trail + version badge (e-581,e-630,e-587)
- feat(release): maintainer banner + explicit preview + README/CHANGELOG auto-update (e-577,e-579,e-582)
- feat(member): project members CLI + MS owner/assignee (e-624, e-625)
- feat(pr,dispatch): pr show + dispatch failure/merge protocols (e-608,e-600,e-601)
- feat(skill): /beacon-pr-create + MS auto-inference (e-606, e-607, e-611)
- feat(cli): beacon update — brew upgrade + skill install in one shot (e-576)
- Merge pull request #10 from kurogin23mech-source/ms-40/work
- feat(skill): /beacon-retrospect for AI-driven project history retrospection (e-621)
- feat(search): unified search API across all Beacon entities (e-622)
- fix(cli): use plain var instead of 'local' in top-level cycle dispatch (e-585)
- feat(incident): beacon incident list + auto-escalate proposal (e-591, e-619)
- feat(retro): persistent retro_due trigger + CORE doc promotion (e-574, e-575)
- feat(cycle): lib/cycle.py + cwd-aware Skill (e-551, e-586, e-588, e-598, e-550)
- Merge pull request #9 from kurogin23mech-source/ms-41/work
- feat(spec): promote SPEC creation on milestone add (warning only)
- feat(skill): /beacon-spec for SPEC (要求書/判断軌跡) creation
- fix(skill): correct Web UI URL format (path → query string)
- Merge pull request #8 from kurogin23mech-source/ms-39/work
- feat(skill): structural Incident close-and-report flow (e-595)
- fix(ws): break the auth-fail reconnect loop (e-639)
- feat(hooks): dynamic context limit + PostCompact orientation (e-561, e-565)
- feat(schema): default new projects to v2 β subcollection (e-632 step 1d/1e)
- refactor(api): route all project writes through apply_operation (e-632 step 1c)
- feat(operations): introduce apply_operation layer (e-632 step 1a/1b)
- feat(skill): /beacon-review series + companion file support
- fix(cli): beacon task cancel routing was hitting deprecated delete handler
- chore(release): bump formula to 0.4.0

