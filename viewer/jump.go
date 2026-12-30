package main

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"os/exec"
	"runtime"
	"strconv"
	"strings"
	"time"
)

type commandRunner func(name string, args ...string) ([]byte, error)

func defaultRunner(name string, args ...string) ([]byte, error) {
	return exec.Command(name, args...).Output()
}

const psProbeTimeout = 2 * time.Second

type probeRunner func(ctx context.Context, name string, args ...string) ([]byte, error)

func execProbeRunner(ctx context.Context, name string, args ...string) ([]byte, error) {
	return exec.CommandContext(ctx, name, args...).Output()
}

func jumpEnvBlocked(goos, host string, expose bool) string {
	if goos != "darwin" {
		return JumpBlockedUnsupportedOS
	}
	if !isLoopback(host) || expose {
		return JumpBlockedExposed
	}
	return ""
}

func jumpSupported(goos, host string, expose bool) bool {
	return jumpEnvBlocked(goos, host, expose) == ""
}

func ttyFromPS(out string) string {
	t := strings.TrimSpace(out)
	if t == "" || t == "?" || t == "??" || t == "-" {
		return ""
	}
	t = strings.TrimPrefix(t, "/dev/")
	if !strings.HasPrefix(t, "tty") {
		t = "tty" + t
	}
	return t
}

func resolveTTY(pid int) (string, error) {
	return resolveTTYWith(defaultRunner, pid)
}

func resolveTTYWith(run commandRunner, pid int) (string, error) {
	if pid <= 0 {
		return "", &jumpFailure{http.StatusBadRequest, fmt.Sprintf(
			"プロセス番号が指定されていないか無効です (pid=%d)", pid)}
	}
	out, err := run("ps", "-o", "tty=", "-p", strconv.Itoa(pid))
	if err != nil {
		return "", fmt.Errorf(
			"プロセス %d の端末を辿れません (すでに終了している可能性)", pid)
	}
	tty := ttyFromPS(string(out))
	if tty == "" {
		return "", fmt.Errorf(
			"プロセス %d に制御端末がありません (端末の外で動いている可能性)", pid)
	}
	return tty, nil
}

func appleTerminalJumpScript(tty string) string {
	dev := "/dev/" + tty
	return fmt.Sprintf(`tell application "Terminal"
  -- 第 1 段: 読むだけ。ここで選択すると windows の並びが変わり、
  -- なめている最中の相対参照が無効になって -1719 で落ちる (e-7219)。
  set wid to missing value
  repeat with w in windows
    repeat with t in tabs of w
      if tty of t is %[1]q then
        set wid to id of w
        exit repeat
      end if
    end repeat
    if wid is not missing value then exit repeat
  end repeat
  if wid is missing value then return false
  -- 第 2 段: id の絶対参照で解決し直してから選択する。並びが変わっても
  -- 同じ窓/タブを指し続ける。
  set tw to (first window whose id is wid)
  set selected of (first tab of tw whose tty is %[1]q) to true
  set frontmost of tw to true
  activate
  return true
end tell`, dev)
}

type terminalDriver struct {
	kinds    []string
	rawNames []string
	script   func(tty string) string
	appName  string
}

var terminalDrivers = []terminalDriver{
	{
		kinds:    []string{"apple-terminal", "apple_terminal"},
		rawNames: []string{"apple_terminal"},
		script:   appleTerminalJumpScript,
		appName:  "Terminal.app",
	},
	{
		kinds:    []string{"iterm2", "iterm", "iterm.app"},
		rawNames: []string{"iterm.app"},
		script:   iTerm2JumpScript,
		appName:  "iTerm2",
	},
}

const rawTerminalPrefix = "terminal:"

func splitHarnessKind(harness string) (raw bool, key string) {
	k := strings.ToLower(strings.TrimSpace(harness))
	if strings.HasPrefix(k, rawTerminalPrefix) {
		return true, strings.TrimSpace(strings.TrimPrefix(k, rawTerminalPrefix))
	}
	return false, k
}

var unknownHarnessKinds = map[string]bool{"": true, "terminal": true}

func unknownHarness(harness string) bool {
	_, k := splitHarnessKind(harness)
	return unknownHarnessKinds[k]
}

const termProgramPrefix = "TERM_PROGRAM="

type probeResult int

const (
	probeOK probeResult = iota
	probeNoTerminal
	probeUnreadable
)

func termProgramForPIDWith(run probeRunner, pid int) (string, probeResult) {
	if pid <= 0 {
		return "", probeUnreadable
	}
	ctx, cancel := context.WithTimeout(context.Background(), psProbeTimeout)
	defer cancel()
	out, err := run(ctx, "ps", "-E", "-o", "command=", "-p", strconv.Itoa(pid))
	if err != nil {
		return "", probeUnreadable
	}
	for _, field := range strings.Fields(string(out)) {
		if strings.HasPrefix(field, termProgramPrefix) {
			v := strings.TrimSpace(strings.TrimPrefix(field, termProgramPrefix))
			if v == "" {
				return "", probeNoTerminal
			}
			return v, probeOK
		}
	}
	return "", probeNoTerminal
}

func resolveHarnessWith(run probeRunner, pid int, declared string) (string, probeResult) {
	if !unknownHarness(declared) {
		return declared, probeOK
	}
	tp, res := termProgramForPIDWith(run, pid)
	if res == probeOK {
		return rawTerminalPrefix + tp, probeOK
	}
	return declared, res
}

func driverForHarness(harness string) *terminalDriver {
	raw, k := splitHarnessKind(harness)
	for i := range terminalDrivers {
		names := terminalDrivers[i].kinds
		if raw {
			names = terminalDrivers[i].rawNames
		}
		for _, want := range names {
			if k == want {
				return &terminalDrivers[i]
			}
		}
	}
	return nil
}

func jumpableHarness(harness string) bool {
	return driverForHarness(harness) != nil
}

const (
	JumpBlockedExposed             = "exposed"
	JumpBlockedUnsupportedOS       = "unsupported-os"
	JumpBlockedRemoteMachine       = "remote-machine"
	JumpBlockedNoPID               = "no-pid"
	JumpBlockedUnsupportedTerminal = "unsupported-terminal"
	JumpBlockedBackgroundSession   = "background-session"
	JumpBlockedProcessUnreadable   = "process-unreadable"
	JumpBlockedTerminalUnnamed     = "terminal-unnamed"
)

var AllJumpBlockedReasons = []string{
	JumpBlockedExposed,
	JumpBlockedUnsupportedOS,
	JumpBlockedRemoteMachine,
	JumpBlockedNoPID,
	JumpBlockedBackgroundSession,
	JumpBlockedProcessUnreadable,
	JumpBlockedTerminalUnnamed,
	JumpBlockedUnsupportedTerminal,
}

func jumpVerdict(envBlocked string, remote bool, pid int, harness string) (bool, string) {
	return jumpVerdictKind(envBlocked, remote, pid, harness, "", "")
}

func jumpVerdictKind(envBlocked string, remote bool, pid int,
	harness, kind, probe string) (bool, string) {
	switch {
	case envBlocked != "":
		return false, envBlocked
	case remote:
		return false, JumpBlockedRemoteMachine
	case pid <= 0:
		return false, JumpBlockedNoPID
	case kind == sessionKindBackground:
		return false, JumpBlockedBackgroundSession
	case probe == harnessProbeUnreadable && !jumpableHarness(harness):
		return false, JumpBlockedProcessUnreadable
	case probe == harnessProbeUnnamed && !jumpableHarness(harness):
		return false, JumpBlockedTerminalUnnamed
	case !jumpableHarness(harness):
		return false, JumpBlockedUnsupportedTerminal
	}
	return true, ""
}

const sessionKindBackground = "bg"

func resolveHarnessesWith(run probeRunner, sessions []SessionOverview) {
	resolveHarnessesCached(run, nil, sessions)
}

const harnessProbeUnreadable = "unreadable"

const harnessProbeUnnamed = "unnamed"

func (r probeResult) rowMark() string {
	switch r {
	case probeOK:
		return ""
	case probeNoTerminal:
		return harnessProbeUnnamed
	case probeUnreadable:
		return harnessProbeUnreadable
	}
	return harnessProbeUnreadable
}

func applyJumpVerdicts(sessions []SessionOverview, envBlocked string) {
	for i := range sessions {
		sessions[i].Jumpable, sessions[i].JumpBlocked = jumpVerdictKind(
			envBlocked, sessions[i].Remote, sessions[i].PID,
			sessions[i].Harness, sessions[i].Kind, sessions[i].HarnessProbe)
	}
}

func jumpableHarnessKinds() []string {
	var out []string
	for _, d := range terminalDrivers {
		out = append(out, d.kinds...)
	}
	return out
}

func terminalAppName(harness string) string {
	if d := driverForHarness(harness); d != nil {
		return d.appName
	}
	return "Terminal.app"
}

func iTerm2JumpScript(tty string) string {
	dev := "/dev/" + tty
	return fmt.Sprintf(`tell application "iTerm2"
  -- 第 1 段: 読むだけ。ここで select すると windows の並びが変わり、
  -- なめている最中の相対参照が無効になって -1719 で落ちる (e-7219)。
  set wid to missing value
  set sid to ""
  repeat with w in windows
    repeat with t in tabs of w
      repeat with s in sessions of t
        if tty of s is %[1]q then
          set wid to id of w
          set sid to id of s
          exit repeat
        end if
      end repeat
      if sid is not "" then exit repeat
    end repeat
    if sid is not "" then exit repeat
  end repeat
  if sid is "" then return false
  -- 第 2 段: id の絶対参照で解決し直してから選択する。窓の選択 (= 並び替えを
  -- 起こす唯一の操作) は最後に 1 回だけ。
  set tw to (first window whose id is wid)
  repeat with t in tabs of tw
    set hit to false
    repeat with s in sessions of t
      if id of s is sid then
        select t
        select (first session of (current tab of tw) whose id is sid)
        set hit to true
        exit repeat
      end if
    end repeat
    if hit then exit repeat
  end repeat
  select tw
  activate
  return true
end tell`, dev)
}

func jumpScriptBuilder(harness string) (func(tty string) string, error) {
	if d := driverForHarness(harness); d != nil {
		return d.script, nil
	}
	return nil, fmt.Errorf(
		"この端末 (%s) への前面化は未対応です — 作業フォルダを手で開いてください", harness)
}

const appleScriptIndexErrorCode = "-1719"

func osascriptFailureDetail(err error) string {
	detail := err.Error()
	var ee *exec.ExitError
	if errors.As(err, &ee) {
		if d := strings.TrimSpace(string(ee.Stderr)); d != "" {
			detail = d
		}
	}
	if strings.Contains(detail, appleScriptIndexErrorCode) {
		detail += " — 端末の窓やタブの並びが、探している最中に変わったようです" +
			" (前面化の途中で並び替えが起きた)。もう一度試すと通ることがあります"
	}
	return detail
}

type jumpFailure struct {
	Status int
	Msg    string
}

func (e *jumpFailure) Error() string { return e.Msg }

func jumpToTerminal(pid int, harness string) error {
	return jumpToTerminalWith(defaultRunner, execProbeRunner, runtime.GOOS, pid, harness)
}

func jumpToTerminalWith(run commandRunner, probe probeRunner,
	goos string, pid int, harness string) error {
	if goos != "darwin" {
		return &jumpFailure{http.StatusNotImplemented,
			"端末の前面化はこの OS では未対応です (現状 macOS のみ)"}
	}
	harness, probeRes := resolveHarnessWith(probe, pid, harness)

	if probeRes == probeUnreadable && !jumpableHarness(harness) {
		return &jumpFailure{http.StatusNotFound, fmt.Sprintf(
			"プロセス %d を読めませんでした (すでに終了した / 権限が無い / "+
				"確認が時間内に終わらなかった)。少し待って一覧を読み直すと"+
				"変わることがあります", pid)}
	}
	build, err := jumpScriptBuilder(harness)
	if err != nil {
		return &jumpFailure{http.StatusNotImplemented, err.Error()}
	}
	tty, err := resolveTTYWith(run, pid)
	if err != nil {
		var jf *jumpFailure
		if errors.As(err, &jf) {
			return jf
		}
		return &jumpFailure{http.StatusNotFound, err.Error()}
	}
	out, err := run("osascript", "-e", build(tty))
	if err != nil {
		return &jumpFailure{http.StatusInternalServerError,
			fmt.Sprintf("端末の前面化に失敗しました: %s", osascriptFailureDetail(err))}
	}
	if strings.TrimSpace(string(out)) != "true" {
		return &jumpFailure{http.StatusNotFound, fmt.Sprintf(
			"その端末 (tty %s) を持つ %s のタブが見つかりませんでした "+
				"(別の端末アプリで開いている可能性)", tty, terminalAppName(harness))}
	}
	return nil
}
