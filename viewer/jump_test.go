package main

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"strings"
	"testing"
)

func TestTTYFromPS(t *testing.T) {
	cases := []struct{ in, want, why string }{
		{"ttys000\n", "ttys000", "そのままの表記"},
		{"s001", "ttys001", "ps が tty を省いた短縮形"},
		{"/dev/ttys002\n", "ttys002", "フルパス表記"},
		{"  ttys003  ", "ttys003", "前後の空白"},
		{"?", "", "制御端末なし (? 表記)"},
		{"??", "", "制御端末なし (?? 表記)"},
		{"-", "", "制御端末なし (- 表記)"},
		{"", "", "空"},
	}
	for _, c := range cases {
		if got := ttyFromPS(c.in); got != c.want {
			t.Errorf("ttyFromPS(%q) = %q, want %q (%s)", c.in, got, c.want, c.why)
		}
	}
}

func TestAppleTerminalJumpScript(t *testing.T) {
	script := appleTerminalJumpScript("ttys004")
	if !strings.Contains(script, "/dev/ttys004") {
		t.Errorf("対象 tty のデバイスパスが含まれていない: %q", script)
	}
	if !strings.Contains(script, `application "Terminal"`) {
		t.Errorf("Terminal.app を狙っていない: %q", script)
	}
	if !strings.Contains(script, "return false") || !strings.Contains(script, "return true") {
		t.Errorf("見つかったかを true/false で返していない (見つからない時に落とさないため): %q", script)
	}
}

func TestTerminalAppName(t *testing.T) {
	cases := []struct{ in, want string }{
		{"", "Terminal.app"},
		{"apple-terminal", "Terminal.app"},
		{" Apple_Terminal ", "Terminal.app"},
		{"iterm2", "iTerm2"},
		{"ITERM.APP", "iTerm2"},
		{"kitty", "Terminal.app"},
	}
	for _, c := range cases {
		if got := terminalAppName(c.in); got != c.want {
			t.Errorf("terminalAppName(%q) = %q, want %q", c.in, got, c.want)
		}
	}
}

func TestJumpScriptBuilder(t *testing.T) {
	b, err := jumpScriptBuilder("apple-terminal")
	if err != nil || !strings.Contains(b("ttys000"), `application "Terminal"`) {
		t.Errorf("apple-terminal が Terminal.app を狙っていない (err=%v)", err)
	}
	b, err = jumpScriptBuilder("iterm2")
	if err != nil || !strings.Contains(b("ttys000"), `application "iTerm2"`) {
		t.Errorf("iterm2 が iTerm2 を狙っていない (err=%v)", err)
	}
	for _, unknown := range []string{"", "terminal"} {
		if b, err := jumpScriptBuilder(unknown); err == nil || b != nil {
			t.Errorf("harness %q を既定の端末で埋めている (不明は断ること)", unknown)
		}
	}
	if b, err := jumpScriptBuilder("kitty"); err == nil || b != nil {
		t.Error("未対応端末で fallback エラーを返していない (silent に飛ばそうとしてはいけない)")
	}
}

func TestITerm2JumpScript(t *testing.T) {
	s := iTerm2JumpScript("ttys007")
	if !strings.Contains(s, "/dev/ttys007") {
		t.Errorf("対象 tty が含まれていない: %q", s)
	}
	if !strings.Contains(s, `application "iTerm2"`) {
		t.Errorf("iTerm2 を狙っていない: %q", s)
	}
	if !strings.Contains(s, "return false") || !strings.Contains(s, "return true") {
		t.Errorf("見つかったかを true/false で返していない: %q", s)
	}
}

func TestJumpableHarness(t *testing.T) {
	for _, h := range jumpableHarnessKinds() {
		if !jumpableHarness(h) {
			t.Errorf("jumpableHarness(%q) = false, want true (テーブルに在る別名)", h)
		}
	}
	if !jumpableHarness(" ITerm2 ") {
		t.Error("大文字/空白付きの別名が jumpable と判定されない")
	}
	for _, h := range []string{"terminal:iTerm.app", "terminal:Apple_Terminal", " Terminal:ITERM.APP "} {
		if !jumpableHarness(h) {
			t.Errorf("jumpableHarness(%q) = false, want true (生の形は接頭辞を剥がして表引き)", h)
		}
	}
	for _, h := range []string{"kitty", "vscode", "tmux", "wezterm", "terminal:kitty", "terminal:WezTerm"} {
		if jumpableHarness(h) {
			t.Errorf("jumpableHarness(%q) = true, want false", h)
		}
	}
	for _, h := range []string{"terminal:", "terminal:terminal", "terminal:Terminal", "terminal:iterm", "terminal:iterm2", "terminal:apple-terminal"} {
		if jumpableHarness(h) {
			t.Errorf("jumpableHarness(%q) = true, want false (生の形は rawNames 完全一致のみ)", h)
		}
	}
}

func TestSplitHarnessKind(t *testing.T) {
	cases := []struct {
		in   string
		raw  bool
		want string
	}{
		{"terminal:iTerm.app", true, "iterm.app"},
		{"terminal:Apple_Terminal", true, "apple_terminal"},
		{" Terminal:ITERM2 ", true, "iterm2"},
		{"terminal:", true, ""},
		{"iterm2", false, "iterm2"},
		{"terminal", false, "terminal"},
		{"terminal:kitty", true, "kitty"},
		{"", false, ""},
	}
	for _, c := range cases {
		raw, got := splitHarnessKind(c.in)
		if raw != c.raw || got != c.want {
			t.Errorf("splitHarnessKind(%q) = (%v, %q), want (%v, %q)", c.in, raw, got, c.raw, c.want)
		}
	}
	for _, d := range terminalDrivers {
		for _, rn := range d.rawNames {
			if rn != strings.ToLower(rn) || rn == "" {
				t.Errorf("%s の rawName %q は小文字・非空でなければならない", d.appName, rn)
			}
			if driverForHarness(rawTerminalPrefix+rn) != driverForHarness(rn) {
				t.Errorf("%s: 生の形 %q と素の %q が別の driver に着く", d.appName, rawTerminalPrefix+rn, rn)
			}
		}
	}
	if got := terminalAppName("terminal:iTerm.app"); got != "iTerm2" {
		t.Errorf("terminalAppName(terminal:iTerm.app) = %q, want iTerm2", got)
	}
	b, err := jumpScriptBuilder("terminal:iTerm.app")
	if err != nil || !strings.Contains(b("ttys000"), `application "iTerm2"`) {
		t.Errorf("terminal:iTerm.app が iTerm2 を狙っていない (err=%v)", err)
	}
}

func TestResolveTTYRejectsZeroPID(t *testing.T) {
	if _, err := resolveTTY(0); err == nil {
		t.Error("pid 0 でエラーを返していない (別マシンのセッションを黙って飛ばそうとしてはいけない)")
	}
}

func TestJumpSupported(t *testing.T) {
	cases := []struct {
		goos, host string
		expose     bool
		want       bool
		why        string
	}{
		{"darwin", "127.0.0.1", false, true, "macOS + loopback + 非公開"},
		{"darwin", "localhost", false, true, "localhost も loopback"},
		{"linux", "127.0.0.1", false, false, "非 macOS は osascript が無い"},
		{"darwin", "0.0.0.0", false, false, "外向き host は loopback でない"},
		{"darwin", "127.0.0.1", true, false, "外部公開時は無効"},
	}
	for _, c := range cases {
		if got := jumpSupported(c.goos, c.host, c.expose); got != c.want {
			t.Errorf("jumpSupported(%q,%q,%v) = %v, want %v (%s)",
				c.goos, c.host, c.expose, got, c.want, c.why)
		}
	}
}

func TestResolveTTYWith(t *testing.T) {
	ok := func(name string, args ...string) ([]byte, error) {
		return []byte("ttys009\n"), nil
	}
	if got, err := resolveTTYWith(ok, 123); err != nil || got != "ttys009" {
		t.Errorf("正常系: got %q err %v, want ttys009", got, err)
	}
	boom := func(name string, args ...string) ([]byte, error) {
		return nil, errForTest("no such process")
	}
	if _, err := resolveTTYWith(boom, 123); err == nil {
		t.Error("ps 失敗時にエラーを返していない")
	}
	noTTY := func(name string, args ...string) ([]byte, error) {
		return []byte("??\n"), nil
	}
	if _, err := resolveTTYWith(noTTY, 123); err == nil {
		t.Error("制御端末なしでエラーを返していない")
	}
	called := false
	spy := func(name string, args ...string) ([]byte, error) {
		called = true
		return nil, nil
	}
	if _, err := resolveTTYWith(spy, 0); err == nil || called {
		t.Errorf("pid 0 は実行器を呼ばずに弾くべき (called=%v err=%v)", called, err)
	}
}

type errForTest string

func (e errForTest) Error() string { return string(e) }

func TestJumpVerdict(t *testing.T) {
	cases := []struct {
		envBlocked string
		remote     bool
		pid        int
		harness    string
		wantOK     bool
		wantWhy    string
		why        string
	}{
		{"", false, 100, "apple-terminal", true, "", "このマシン・対応端末は飛べる"},
		{"", false, 100, "", false, JumpBlockedUnsupportedTerminal,
			"harness 不明は既定で埋めず unsupported-terminal (e-7261)"},
		{"", false, 100, "terminal", false, JumpBlockedUnsupportedTerminal,
			"名乗り側の下限値 terminal も「分からない」なので同じ扱い (e-7261)"},
		{JumpBlockedExposed, false, 100, "apple-terminal", false, JumpBlockedExposed,
			"環境 (公開中/非loopback) が最優先で塞ぐ"},
		{JumpBlockedUnsupportedOS, true, 0, "kitty", false, JumpBlockedUnsupportedOS,
			"環境起因は他のどの理由よりも優先。OS 起因は exposed に潰れない (#756 AX)"},
		{"", true, 0, "apple-terminal", false, JumpBlockedRemoteMachine,
			"別マシンは pid 無しでも remote-machine と名乗る (no-pid に潰れない)"},
		{"", false, 0, "apple-terminal", false, JumpBlockedNoPID,
			"このマシンで pid 不明"},
		{"", false, 100, "kitty", false, JumpBlockedUnsupportedTerminal,
			"未対応端末は fallback (パスのコピー) に回す理由として区別"},
	}
	for _, c := range cases {
		ok, why := jumpVerdict(c.envBlocked, c.remote, c.pid, c.harness)
		if ok != c.wantOK || why != c.wantWhy {
			t.Errorf("jumpVerdict(%q,%v,%d,%q) = (%v,%q), want (%v,%q) — %s",
				c.envBlocked, c.remote, c.pid, c.harness, ok, why, c.wantOK, c.wantWhy, c.why)
		}
	}
}

func TestJumpEnvBlocked(t *testing.T) {
	cases := []struct {
		goos, host string
		expose     bool
		want       string
	}{
		{"darwin", "127.0.0.1", false, ""},
		{"linux", "127.0.0.1", false, JumpBlockedUnsupportedOS},
		{"linux", "0.0.0.0", true, JumpBlockedUnsupportedOS},
		{"darwin", "0.0.0.0", true, JumpBlockedExposed},
		{"darwin", "192.168.1.10", false, JumpBlockedExposed},
	}
	for _, c := range cases {
		if got := jumpEnvBlocked(c.goos, c.host, c.expose); got != c.want {
			t.Errorf("jumpEnvBlocked(%q,%q,%v) = %q, want %q",
				c.goos, c.host, c.expose, got, c.want)
		}
	}
}

func TestJumpBlockedEnumClosed(t *testing.T) {
	want := map[string]bool{
		"exposed": true, "unsupported-os": true, "remote-machine": true,
		"no-pid": true, "unsupported-terminal": true,
		"background-session": true,
		"process-unreadable": true,
		"terminal-unnamed":   true,
	}
	got := AllJumpBlockedReasons
	if len(got) != len(want) {
		t.Fatalf("enum の数が合わない: %d / %d — 理由を足したら "+
			"AllJumpBlockedReasons と この表の両方に入れること", len(got), len(want))
	}
	for _, v := range got {
		if !want[v] {
			t.Errorf("未知の理由値 %q (閉じた enum の外)", v)
		}
	}
}

func TestJumpBlockedLiteralMatchesPage(t *testing.T) {
	page, err := os.ReadFile("page.html")
	if err != nil {
		t.Fatalf("page.html が読めない: %v", err)
	}
	for _, v := range AllJumpBlockedReasons {
		needle := `"` + v + `"`
		if !strings.Contains(string(page), needle) {
			t.Errorf("page.html に %s が無い — Go 定数と画面の理由対応表"+
				" (JUMP_BLOCKED_REASON) がずれている (飛べない理由の表示が silent に壊れる)", needle)
		}
	}
}

func TestApplyJumpVerdicts(t *testing.T) {
	rows := []SessionOverview{
		{PID: 100, Harness: "apple-terminal"},
		{Remote: true},
		{PID: 100, Harness: "kitty"},
	}
	applyJumpVerdicts(rows, "")
	if !rows[0].Jumpable || rows[0].JumpBlocked != "" {
		t.Errorf("飛べる行が飛べる印になっていない: %+v", rows[0])
	}
	if rows[1].Jumpable || rows[1].JumpBlocked != JumpBlockedRemoteMachine {
		t.Errorf("別マシン行の理由が違う: %+v", rows[1])
	}
	if rows[2].Jumpable || rows[2].JumpBlocked != JumpBlockedUnsupportedTerminal {
		t.Errorf("未対応端末行の理由が違う: %+v", rows[2])
	}
	applyJumpVerdicts(rows, JumpBlockedExposed)
	if rows[0].Jumpable || rows[0].JumpBlocked != JumpBlockedExposed {
		t.Errorf("環境起因の塞ぎが効いていない: %+v", rows[0])
	}
}

func noProbe(t *testing.T) probeRunner {
	t.Helper()
	return func(_ context.Context, name string, args ...string) ([]byte, error) {
		t.Errorf("名乗りが特定済みなのにプローブが走った: %s %v", name, args)
		return nil, errForTest("probe should not run")
	}
}

func TestJumpToTerminalWithStatuses(t *testing.T) {
	runner := func(psOut string, psErr error, osaOut string, osaErr error) commandRunner {
		return func(name string, args ...string) ([]byte, error) {
			if name == "ps" {
				return []byte(psOut), psErr
			}
			return []byte(osaOut), osaErr
		}
	}
	status := func(err error) int {
		jf, ok := err.(*jumpFailure)
		if !ok {
			t.Fatalf("jumpFailure でないエラー: %v", err)
		}
		return jf.Status
	}
	if err := jumpToTerminalWith(runner("ttys000", nil, "true", nil), noProbe(t),
		"linux", 100, "apple-terminal"); status(err) != 501 {
		t.Errorf("非 macOS が 501 でない: %v", err)
	}
	if err := jumpToTerminalWith(runner("ttys000", nil, "true", nil), noProbe(t),
		"darwin", 100, "kitty"); status(err) != 501 {
		t.Errorf("未対応端末が 501 でない: %v", err)
	}
	if err := jumpToTerminalWith(runner("ttys000", nil, "true", nil), noProbe(t),
		"darwin", 0, "apple-terminal"); status(err) != 400 {
		t.Errorf("pid 無効が 400 でない: %v", err)
	}
	if err := jumpToTerminalWith(runner("", errForTest("gone"), "true", nil), noProbe(t),
		"darwin", 100, "apple-terminal"); status(err) != 404 {
		t.Errorf("プロセス不在が 404 でない: %v", err)
	}
	if err := jumpToTerminalWith(runner("ttys000", nil, "false", nil), noProbe(t),
		"darwin", 100, "apple-terminal"); status(err) != 404 {
		t.Errorf("タブ不在が 404 でない: %v", err)
	}
	if err := jumpToTerminalWith(runner("ttys000", nil, "", errForTest("boom")), noProbe(t),
		"darwin", 100, "apple-terminal"); status(err) != 500 {
		t.Errorf("osascript 失敗が 500 でない: %v", err)
	}
	if err := jumpToTerminalWith(runner("ttys000", nil, "true\n", nil), noProbe(t),
		"darwin", 100, "apple-terminal"); err != nil {
		t.Errorf("正常系でエラー: %v", err)
	}
}

func windowLoopBody(script string) (string, bool) {
	lines := strings.Split(script, "\n")
	start := -1
	for i, ln := range lines {
		t := strings.TrimSpace(ln)
		if strings.HasPrefix(t, "repeat with ") && strings.HasSuffix(t, " in windows") {
			start = i
			break
		}
	}
	if start < 0 {
		return "", false
	}
	depth := 0
	for i := start; i < len(lines); i++ {
		t := strings.TrimSpace(lines[i])
		switch {
		case t == "end repeat":
			depth--
			if depth == 0 {
				return strings.Join(lines[start+1:i], "\n"), true
			}
		case strings.HasPrefix(t, "repeat"):
			depth++
		}
	}
	return "", false
}

func scanPhaseViolation(body string) string {
	for _, raw := range strings.Split(body, "\n") {
		t := strings.TrimSpace(raw)
		if t == "" || strings.HasPrefix(t, "--") {
			continue
		}
		if t == "end repeat" || t == "end if" || t == "exit repeat" ||
			strings.HasPrefix(t, "repeat ") || strings.HasPrefix(t, "repeat\t") {
			continue
		}
		if strings.HasPrefix(t, "if ") {
			if idx := strings.LastIndex(t, " then"); idx >= 0 {
				tail := strings.TrimSpace(t[idx+len(" then"):])
				if tail == "" || tail == "exit repeat" {
					continue
				}
			}
			return t
		}
		if strings.HasPrefix(t, "set ") {
			if idx := strings.Index(t, " to "); idx >= 0 {
				target := strings.TrimSpace(strings.TrimPrefix(t[:idx], "set "))
				if !strings.Contains(target, " of ") && target != "" {
					continue
				}
			}
			return t
		}
		return t
	}
	return ""
}

func TestJumpScriptsDoNotMutateWhileScanning(t *testing.T) {
	for _, d := range terminalDrivers {
		script := d.script("ttys005")
		body, ok := windowLoopBody(script)
		if !ok {
			t.Errorf("%s: windows をなめるブロックが見つからない (形が変わった?): %q",
				d.appName, script)
			continue
		}
		if bad := scanPhaseViolation(body); bad != "" {
			t.Errorf("%s: 窓をなめている最中に副作用のある文がある: %q\n"+
				"並びが変わって相対参照が壊れる (-1719) 原因そのもの。第 1 段は"+
				"読むだけにして、選択は id の絶対参照で解決し直した第 2 段で行うこと (e-7219)",
				d.appName, bad)
		}
		if !strings.Contains(script, "first window whose id is") {
			t.Errorf("%s: 選択対象を id の絶対参照で解決し直していない: %q",
				d.appName, script)
		}
	}
}

func legacyMutatingJumpScript(harness, tty string) string {
	dev := "/dev/" + tty
	if harness == "iterm2" {
		return `tell application "iTerm2"
  set matched to false
  repeat with w in windows
    repeat with t in tabs of w
      repeat with s in sessions of t
        if tty of s is "` + dev + `" then
          set matched to true
          select w
          select t
          select s
        end if
      end repeat
    end repeat
  end repeat
  if matched then activate
  return matched
end tell`
	}
	return `tell application "Terminal"
  set matched to false
  repeat with w in windows
    repeat with t in tabs of w
      if tty of t is "` + dev + `" then
        set matched to true
        set selected of t to true
        set frontmost of w to true
      end if
    end repeat
  end repeat
  if matched then activate
  return matched
end tell`
}

func TestJumpScriptGuardCatchesTheOldForm(t *testing.T) {
	for _, harness := range []string{"iterm2", "apple-terminal"} {
		body, ok := windowLoopBody(legacyMutatingJumpScript(harness, "ttys005"))
		if !ok {
			t.Fatalf("%s: 旧形式から windows ループを抜き出せない (抽出器が壊れている)", harness)
		}
		if scanPhaseViolation(body) == "" {
			t.Errorf("%s: 旧形式 (実機で落ちた形) を検出できていない。"+
				"このガードは drift で赤くならないので偽の安全になっている", harness)
		}
	}

	for _, stmt := range []string{
		"select w",
		"set frontmost of w to true",
		"set selected of t to true",
		"activate",
		"set index of w to 1",
		"set bounds of w to {0, 0, 100, 100}",
		"close w",
		"reveal w",
		"if true then select w",
	} {
		body := "    repeat with t in tabs of w\n      " + stmt + "\n    end repeat"
		if bad := scanPhaseViolation(body); bad == "" {
			t.Errorf("走査段の副作用 %q を検出できていない (許可リストに穴がある)", stmt)
		}
	}

	for _, stmt := range []string{
		"set wid to id of w",
		"set sid to id of s",
		"if tty of s is \"/dev/ttys005\" then",
		"end if",
		"exit repeat",
		"if sid is not \"\" then exit repeat",
		"-- コメント",
	} {
		if bad := scanPhaseViolation("      " + stmt); bad != "" {
			t.Errorf("走査段に在ってよい形 %q を誤って弾いている (偽陽性)", bad)
		}
	}
}

func TestOsascriptFailureDetail(t *testing.T) {
	ee := &exec.ExitError{ProcessState: nil}
	ee.Stderr = []byte("  execution error: ... 正しくないインデックスです。 (-1719)\n")
	got := osascriptFailureDetail(ee)
	if !strings.Contains(got, "-1719") {
		t.Errorf("標準エラーの中身を拾っていない: %q", got)
	}
	if !strings.Contains(got, "並び") {
		t.Errorf("-1719 に平叙文の説明が添えられていない (番号だけでは原因が辿れない): %q", got)
	}
	plain := errors.New("exec: \"osascript\": executable file not found")
	if got := osascriptFailureDetail(plain); !strings.Contains(got, "osascript") {
		t.Errorf("標準エラーが無い場合に元のエラーを失っている: %q", got)
	}
}

func TestDumpJumpScriptsForManualVerification(t *testing.T) {
	out := os.Getenv("BEACON_JUMP_SCRIPT_OUT")
	ttys := os.Getenv("BEACON_JUMP_SCRIPT_TTYS")
	harness := os.Getenv("BEACON_JUMP_SCRIPT_HARNESS")
	if out == "" || ttys == "" || harness == "" {
		t.Skip("BEACON_JUMP_SCRIPT_OUT / _TTYS / _HARNESS 未設定 (実機検証時のみ使う)")
	}
	build, err := jumpScriptBuilder(harness)
	if err != nil {
		t.Fatalf("harness %q の生成器が無い: %v", harness, err)
	}
	for _, tty := range strings.Split(ttys, ",") {
		tty = strings.TrimSpace(tty)
		if tty == "" {
			continue
		}
		if err := os.WriteFile(out+"/jump_"+tty+".applescript",
			[]byte(build(tty)), 0o644); err != nil {
			t.Fatalf("書き出せない: %v", err)
		}
		if os.Getenv("BEACON_JUMP_SCRIPT_LEGACY") == "1" {
			if err := os.WriteFile(out+"/legacy_"+tty+".applescript",
				[]byte(legacyMutatingJumpScript(harness, tty)), 0o644); err != nil {
				t.Fatalf("旧形式を書き出せない: %v", err)
			}
		}
	}
}
