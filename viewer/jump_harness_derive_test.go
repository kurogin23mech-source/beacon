package main

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"testing"
)

func fakeRunner(env map[int]string, calls *[]string) probeRunner {
	return func(_ context.Context, name string, args ...string) ([]byte, error) {
		if calls != nil {
			*calls = append(*calls, name+" "+strings.Join(args, " "))
		}
		if name == "ps" && len(args) >= 5 && args[0] == "-E" {
			pid := 0
			fmt.Sscanf(args[len(args)-1], "%d", &pid)
			v, ok := env[pid]
			if !ok {
				return nil, errors.New("no such process")
			}
			if v == "" {
				return []byte("/bin/claude PATH=/usr/bin SHELL=/bin/zsh\n"), nil
			}
			return []byte("/bin/claude PATH=/usr/bin TERM_PROGRAM=" + v +
				" TERM=xterm-256color\n"), nil
		}
		return nil, errors.New("unexpected call")
	}
}

func TestTermProgramForPID(t *testing.T) {
	run := fakeRunner(map[int]string{10: "iTerm.app", 11: "Apple_Terminal", 12: ""}, nil)
	for _, c := range []struct {
		pid     int
		want    string
		wantRes probeResult
		why     string
	}{
		{10, "iTerm.app", probeOK, "読めた"},
		{11, "Apple_Terminal", probeOK, "読めた"},
		{12, "", probeNoTerminal, "読めたが端末の外 (TERM_PROGRAM 無し)"},
		{99, "", probeUnreadable, "プロセスが居ない = 読めなかった"},
		{0, "", probeUnreadable, "pid 無効 — ps を叩かずに読めなかった扱い"},
		{-1, "", probeUnreadable, "同上"},
	} {
		got, res := termProgramForPIDWith(run, c.pid)
		if got != c.want || res != c.wantRes {
			t.Errorf("termProgramForPIDWith(pid=%d) = (%q,%v), want (%q,%v) — %s",
				c.pid, got, res, c.want, c.wantRes, c.why)
		}
	}
}

func TestResolveHarnessPrefersDeclarationThenProcess(t *testing.T) {
	run := fakeRunner(map[int]string{10: "iTerm.app", 11: "Apple_Terminal", 12: ""}, nil)
	for _, c := range []struct {
		pid      int
		declared string
		want     string
		why      string
	}{
		{10, "iterm2", "iterm2", "特定済みの名乗りは尊重する"},
		{10, "apple-terminal", "apple-terminal", "特定済みの名乗りは尊重する (別端末でも)"},
		{10, "terminal:iTerm.app", "terminal:iTerm.app", "生の形も特定済み"},
		{10, "", "terminal:iTerm.app", "空 → プロセスの TERM_PROGRAM から導出"},
		{10, "terminal", "terminal:iTerm.app", "下限値 → 同じく導出 (これが実機の 1 行)"},
		{11, "", "terminal:Apple_Terminal", "Apple Terminal も同じ経路で導出"},
		{12, "", "", "端末の外のプロセスは導出できない"},
		{99, "terminal", "terminal", "プロセスが居なければ名乗りのまま"},
		{0, "", "", "pid が無ければ導出しない"},
	} {
		got, _ := resolveHarnessWith(run, c.pid, c.declared)
		if got != c.want {
			t.Errorf("resolveHarnessWith(pid=%d, %q) = %q, want %q — %s",
				c.pid, c.declared, got, c.want, c.why)
		}
	}
}

func TestDerivedHarnessResolvesToTheRightDriver(t *testing.T) {
	run := fakeRunner(map[int]string{10: "iTerm.app", 11: "Apple_Terminal"}, nil)
	for _, c := range []struct {
		pid     int
		wantApp string
	}{
		{10, "iTerm2"}, {11, "Terminal.app"},
	} {
		h, _ := resolveHarnessWith(run, c.pid, "")
		d := driverForHarness(h)
		if d == nil {
			t.Fatalf("導出した %q が受け付け表で解決しない (語彙がずれている)", h)
		}
		if d.appName != c.wantApp {
			t.Errorf("pid=%d → %q を狙っている, want %s", c.pid, d.appName, c.wantApp)
		}
		ok, reason := jumpVerdict("", false, c.pid, h)
		if !ok {
			t.Errorf("pid=%d は導出後に飛べるべき (reason=%q)", c.pid, reason)
		}
	}
}

func TestResolveHarnessesOnlyAsksWhenNeeded(t *testing.T) {
	var calls []string
	run := fakeRunner(map[int]string{10: "iTerm.app", 20: "iTerm.app", 30: "iTerm.app"}, &calls)
	sessions := []SessionOverview{
		{PID: 10, Harness: ""},
		{PID: 20, Harness: "terminal"},
		{PID: 30, Harness: "iterm2"},
		{PID: 40, Harness: "", Remote: true},
		{PID: 0, Harness: ""},
	}
	resolveHarnessesWith(run, sessions)

	if sessions[0].Harness != "terminal:iTerm.app" || sessions[1].Harness != "terminal:iTerm.app" {
		t.Errorf("名乗りが無い行が埋まっていない: %q / %q",
			sessions[0].Harness, sessions[1].Harness)
	}
	if sessions[2].Harness != "iterm2" {
		t.Errorf("特定済みの名乗りを上書きした: %q", sessions[2].Harness)
	}
	if sessions[3].Harness != "" || sessions[4].Harness != "" {
		t.Errorf("別マシン / pid 無しの行を埋めた: %q / %q",
			sessions[3].Harness, sessions[4].Harness)
	}
	if len(calls) != 2 {
		t.Errorf("ps を %d 回叩いた (埋めるべき 2 行だけのはず): %v", len(calls), calls)
	}
}

func TestJumpResolvesHarnessItself(t *testing.T) {
	var script string
	run := func(name string, args ...string) ([]byte, error) {
		switch {
		case name == "ps":
			return []byte("ttys003\n"), nil
		case name == "osascript":
			script = args[len(args)-1]
			return []byte("true\n"), nil
		}
		return nil, errors.New("unexpected " + name)
	}
	probe := fakeRunner(map[int]string{123: "iTerm.app"}, nil)
	if err := jumpToTerminalWith(run, probe, "darwin", 123, ""); err != nil {
		t.Fatalf("空 harness で飛べなかった: %v", err)
	}
	if !strings.Contains(script, `application "iTerm2"`) {
		t.Errorf("Terminal.app を狙っている (導出が効いていない): %.80s", script)
	}
}

func TestBackgroundSessionGetsItsOwnReason(t *testing.T) {
	for _, c := range []struct {
		kind    string
		harness string
		wantOK  bool
		wantWhy string
		why     string
	}{
		{"bg", "iterm2", false, JumpBlockedBackgroundSession,
			"端末種別が対応済みでも、bg は飛び先が無い"},
		{"bg", "", false, JumpBlockedBackgroundSession,
			"bg は端末種別より先に判定する (端末の話に潰さない)"},
		{"interactive", "iterm2", true, "",
			"interactive は従来どおり飛べる"},
		{"interactive", "kitty", false, JumpBlockedUnsupportedTerminal,
			"interactive で未対応端末なら端末種別の理由"},
		{"", "iterm2", true, "",
			"素性が分からない道具は従来どおり端末種別だけで判定する"},
		{"", "kitty", false, JumpBlockedUnsupportedTerminal,
			"素性不明を bg 扱いにして止めない"},
	} {
		ok, why := jumpVerdictKind("", false, 100, c.harness, c.kind, "")
		if ok != c.wantOK || why != c.wantWhy {
			t.Errorf("jumpVerdictKind(kind=%q, harness=%q) = (%v,%q), want (%v,%q) — %s",
				c.kind, c.harness, ok, why, c.wantOK, c.wantWhy, c.why)
		}
	}
}

func TestBroaderReasonsWinOverKind(t *testing.T) {
	if _, why := jumpVerdictKind(JumpBlockedExposed, false, 100, "iterm2", "bg", ""); why != JumpBlockedExposed {
		t.Errorf("公開中は盤全体の話なので素性より先: got %q", why)
	}
	if _, why := jumpVerdictKind("", true, 100, "iterm2", "bg", ""); why != JumpBlockedRemoteMachine {
		t.Errorf("別マシンは素性より先: got %q", why)
	}
	if _, why := jumpVerdictKind("", false, 0, "iterm2", "bg", ""); why != JumpBlockedNoPID {
		t.Errorf("pid 無しは素性より先: got %q", why)
	}
}

func TestUnreadableProcessIsNotCalledAnUnsupportedTerminal(t *testing.T) {
	for _, c := range []struct {
		harness string
		kind    string
		probe   string
		wantOK  bool
		wantWhy string
		why     string
	}{
		{"", "", harnessProbeUnreadable, false, JumpBlockedProcessUnreadable,
			"読めず名乗りも無い → 読めなかったと言う"},
		{"terminal", "", harnessProbeUnreadable, false, JumpBlockedProcessUnreadable,
			"下限値のままで読めなかった場合も同じ"},
		{"iterm2", "", harnessProbeUnreadable, true, "",
			"読めなくても名乗りで解決するなら飛べる (読めなかったことは問題にならない)"},
		{"kitty", "", harnessProbeUnreadable, false, JumpBlockedProcessUnreadable,
			"未対応端末 + 読めない: 読めないほうが上位 (端末表に足しても直らない)"},
		{"kitty", "", "", false, JumpBlockedUnsupportedTerminal,
			"読めたのに表に無い → 端末種別の話"},
		{"", "bg", harnessProbeUnreadable, false, JumpBlockedBackgroundSession,
			"素性が分かっているならそちらが上位 (より確定した事実)"},
		{"", "", harnessProbeUnnamed, false, JumpBlockedTerminalUnnamed,
			"名乗りが無く名乗りでも解決しない → 端末種別の話にしない"},
		{"terminal", "", harnessProbeUnnamed, false, JumpBlockedTerminalUnnamed,
			"下限値 (= 分からない) のままなら同じ"},
		{"iterm2", "", harnessProbeUnnamed, true, "",
			"名乗りで解決するなら飛べる (名乗りが無かったことは問題にならない)"},
		{"kitty", "", harnessProbeUnnamed, false, JumpBlockedTerminalUnnamed,
			"未対応端末 + 名乗り無し: 名乗り無しが上位 (表に足しても直らない)"},
		{"", "bg", harnessProbeUnnamed, false, JumpBlockedBackgroundSession,
			"宣言された素性が、観測より上位"},
	} {
		ok, why := jumpVerdictKind("", false, 100, c.harness, c.kind, c.probe)
		if ok != c.wantOK || why != c.wantWhy {
			t.Errorf("probe=%q harness=%q kind=%q → (%v,%q), want (%v,%q) — %s",
				c.probe, c.harness, c.kind, ok, why, c.wantOK, c.wantWhy, c.why)
		}
	}
}

func TestRowMarkKeepsTheThreeProbeStatesApart(t *testing.T) {
	marks := map[probeResult]string{
		probeOK:         "",
		probeNoTerminal: harnessProbeUnnamed,
		probeUnreadable: harnessProbeUnreadable,
	}
	seen := map[string]probeResult{}
	for res, want := range marks {
		got := res.rowMark()
		if got != want {
			t.Errorf("probeResult(%d).rowMark() = %q, want %q", res, got, want)
		}
		if prev, dup := seen[got]; dup {
			t.Errorf("probeResult(%d) と probeResult(%d) が同じ印 %q に畳まれている "+
				"— 対処が違う状態を 1 値に潰すと、画面が誤った回復手順を出す",
				prev, res, got)
		}
		seen[got] = res
	}
}

func TestResolveHarnessesMarksUnreadable(t *testing.T) {
	run := fakeRunner(map[int]string{10: "iTerm.app"}, nil)
	rows := []SessionOverview{
		{PID: 10, Harness: ""},
		{PID: 99, Harness: ""},
	}
	resolveHarnessesWith(run, rows)
	if rows[0].HarnessProbe != "" {
		t.Errorf("読めた行に印が付いている: %q", rows[0].HarnessProbe)
	}
	if rows[1].HarnessProbe != harnessProbeUnreadable {
		t.Errorf("読めなかった行に印が無い: %q", rows[1].HarnessProbe)
	}
	applyJumpVerdicts(rows, "")
	if rows[1].JumpBlocked != JumpBlockedProcessUnreadable {
		t.Errorf("一覧が印を判定に渡していない: %q", rows[1].JumpBlocked)
	}
}

func TestApplyJumpVerdictsPassesKind(t *testing.T) {
	rows := []SessionOverview{
		{PID: 1, Harness: "iterm2", Kind: "bg"},
		{PID: 2, Harness: "iterm2", Kind: "interactive"},
	}
	applyJumpVerdicts(rows, "")
	if rows[0].Jumpable || rows[0].JumpBlocked != JumpBlockedBackgroundSession {
		t.Errorf("一覧が素性を渡していない: jumpable=%v blocked=%q",
			rows[0].Jumpable, rows[0].JumpBlocked)
	}
	if !rows[1].Jumpable {
		t.Error("interactive の行まで落ちている")
	}
}

func TestJumpSaysTheProcessWasUnreadable(t *testing.T) {
	run := func(name string, args ...string) ([]byte, error) {
		return nil, errForTest("should not reach tty/osascript")
	}
	dead := func(_ context.Context, _ string, _ ...string) ([]byte, error) {
		return nil, errForTest("no such process")
	}
	err := jumpToTerminalWith(run, dead, "darwin", 4242, "")
	if err == nil {
		t.Fatal("読めないプロセスで成功を返した")
	}
	jf, ok := err.(*jumpFailure)
	if !ok {
		t.Fatalf("jumpFailure でない: %v", err)
	}
	if jf.Status != 404 {
		t.Errorf("status=%d (実体不在なので 404 のはず)", jf.Status)
	}
	if strings.Contains(jf.Msg, "未対応") {
		t.Errorf("端末種別の話にしている: %q — 読めなかったのと未対応端末は"+
			"対処が真逆 (待てば変わる / 何をしても変わらない)", jf.Msg)
	}
	if !strings.Contains(jf.Msg, "読めませんでした") {
		t.Errorf("読めなかったことを言っていない: %q", jf.Msg)
	}
}

func TestJumpStillWorksWhenDeclarationSuffices(t *testing.T) {
	var script string
	run := func(name string, args ...string) ([]byte, error) {
		switch name {
		case "ps":
			return []byte("ttys007\n"), nil
		case "osascript":
			script = args[len(args)-1]
			return []byte("true\n"), nil
		}
		return nil, errForTest("unexpected " + name)
	}
	dead := func(_ context.Context, _ string, _ ...string) ([]byte, error) {
		return nil, errForTest("no such process")
	}
	if err := jumpToTerminalWith(run, dead, "darwin", 4242, "iterm2"); err != nil {
		t.Fatalf("名乗りが特定済みなのに飛べなかった: %v", err)
	}
	if !strings.Contains(script, `application "iTerm2"`) {
		t.Errorf("iTerm2 を狙っていない: %.60s", script)
	}
}
