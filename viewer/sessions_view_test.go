package main

import (
	"os"
	"strings"
	"testing"
	"time"
)

func TestTaskFromSubject(t *testing.T) {
	cases := []struct{ subject, want, why string }{
		{"feat(ms-170): 画面を足す (e-6342)", "e-6342", "末尾の括弧"},
		{"fix: e-42 を直す", "e-42", "文中"},
		{"feat(ms-1): 何かする", "", "番号が無い"},
		{"", "", "件名が無い"},
		{"docs: E-999 大文字", "e-999", "大文字でも拾い小文字で返す"},
		{"chore: nice-1 は違う", "", "似ているだけの語は拾わない"},
	}
	for _, c := range cases {
		if got := taskFromSubject(c.subject); got != c.want {
			t.Errorf("taskFromSubject(%q) = %q, want %q (%s)",
				c.subject, got, c.want, c.why)
		}
	}
}

func TestTargetFromCommitSubject(t *testing.T) {
	if got := targetFromBranch("feat(ms-170): 画面を足す"); got != "ms-170" {
		t.Errorf("件名から対象を拾えていない: %q", got)
	}
	if got := targetFromBranch("このセッションの記録を残す (ms-13)"); got != "ms-13" {
		t.Errorf("末尾の対象を拾えていない: %q", got)
	}
}

func TestNormalisePath(t *testing.T) {
	a := normalisePath(`C:\Users\dolph\Documents\Projects\beacon`)
	b := normalisePath("c:/users/dolph/documents/projects/beacon/")
	if a != b {
		t.Errorf("同じ場所が一致しない: %q vs %q", a, b)
	}
}

func TestFindEntryLabel(t *testing.T) {
	entries := []Entry{
		{ID: "e-1", Description: "親"},
		{ID: "e-2", Description: "別の親", Entries: []Entry{
			{ID: "e-3", Description: "子"},
		}},
	}
	if got := findEntryLabel(entries, "e-3"); got != "子" {
		t.Errorf("入れ子を辿れていない: %q", got)
	}
	if got := findEntryLabel(entries, "E-1"); got != "親" {
		t.Errorf("大文字小文字を吸収できていない: %q", got)
	}
	if got := findEntryLabel(entries, "e-999"); got != "" {
		t.Errorf("無い番号に %q を返した", got)
	}
}

func TestRemoteNamedSessionsAreIncluded(t *testing.T) {
	named := []SessionRow{{
		ID: "sv-remote", Who: "someone@example.com", Machine: "Mac-mini",
		Agent: "claude-code", Cwd: "/Users/someone/proj",
		Target: "ms-42", TargetLabel: "何かの対象",
		Activity: "テストを書いている",
		Live:     true, LastActive: "2030-01-01T00:00:00Z",
	}}
	view := AllSessions(24*time.Hour, time.Now(), named)

	var found *SessionOverview
	for i := range view.Sessions {
		if view.Sessions[i].SessionID == "sv-remote" {
			found = &view.Sessions[i]
		}
	}
	if found == nil {
		t.Fatal("他のマシンの名乗っているセッションが一覧から抜けている")
	}
	if !found.Remote {
		t.Error("別のマシンであることが分からない")
	}
	if !found.Named || found.Running || !found.TransportLive || !alive(*found) {
		t.Errorf("名乗り/生存 (transport live) が落ちている: %+v", found)
	}
	if found.Target == nil || found.Target.ID != "ms-42" ||
		found.Target.Source != "beacon" {
		t.Errorf("担当が名簿の値になっていない: %+v", found.Target)
	}
	if found.Machine != "Mac-mini" || found.Who != "someone@example.com" {
		t.Errorf("誰のどのマシンかが落ちている: %+v", found)
	}
	if found.Activity != "テストを書いている" {
		t.Errorf("activity が名簿から引き継がれていない: %q", found.Activity)
	}
}

func TestContextPctCarriedToOverview(t *testing.T) {
	now := time.Date(2026, 9, 16, 12, 0, 0, 0, time.UTC)
	ts := now.Add(-1 * time.Hour).Format(time.RFC3339)
	pct57 := 57
	pct0 := 0

	local := []LocalSessionRow{
		{Tool: "claude-code", Directory: "/Users/x/local", LastActive: ts},
	}
	named := []SessionRow{
		{ID: "sv-local", Agent: "claude-code", Cwd: "/Users/x/local",
			Live: true, LastActive: ts, ContextPct: &pct57},
		{ID: "sv-remote", Agent: "claude-code", Cwd: "/Users/y/remote",
			Who: "other@example.com", Live: true, LastActive: ts, ContextPct: &pct0},
	}

	view := assembleSessions(local, named, 24*time.Hour, now)

	byID := map[string]*SessionOverview{}
	for i := range view.Sessions {
		byID[view.Sessions[i].SessionID] = &view.Sessions[i]
	}

	loc := byID["sv-local"]
	if loc == nil || loc.ContextPct == nil {
		t.Fatalf("手元に痕跡のある名乗りセッションに context_pct が運ばれていない: %+v", loc)
	}
	if *loc.ContextPct != 57 {
		t.Errorf("context_pct の値がずれている: got %d, want 57", *loc.ContextPct)
	}

	rem := byID["sv-remote"]
	if rem == nil || rem.ContextPct == nil {
		t.Fatalf("別マシンの名乗りセッションに context_pct が運ばれていない: %+v", rem)
	}
	if *rem.ContextPct != 0 {
		t.Errorf("0%% (使いたて) が nil に化けている / 値がずれている: got %d, want 0", *rem.ContextPct)
	}
}

func TestActivityKindCarriedToOverview(t *testing.T) {
	now := time.Date(2026, 9, 16, 12, 0, 0, 0, time.UTC)
	ts := now.Add(-1 * time.Hour).Format(time.RFC3339)

	local := []LocalSessionRow{
		{Tool: "claude-code", Directory: "/Users/x/local", LastActive: ts},
	}
	named := []SessionRow{
		{ID: "sv-local", Agent: "claude-code", Cwd: "/Users/x/local",
			Live: true, LastActive: ts, ActivityKind: "wait"},
		{ID: "sv-remote", Agent: "claude-code", Cwd: "/Users/y/remote",
			Who: "other@example.com", Live: true, LastActive: ts, ActivityKind: "work"},
	}

	view := assembleSessions(local, named, 24*time.Hour, now)
	byID := map[string]*SessionOverview{}
	for i := range view.Sessions {
		byID[view.Sessions[i].SessionID] = &view.Sessions[i]
	}

	if loc := byID["sv-local"]; loc == nil || loc.ActivityKind != "wait" {
		t.Errorf("手元に痕跡のある名乗りセッションに activity_kind=wait が運ばれていない: %+v", loc)
	}
	if rem := byID["sv-remote"]; rem == nil || rem.ActivityKind != "work" {
		t.Errorf("別マシンの名乗りセッションに activity_kind=work が運ばれていない: %+v", rem)
	}
}

func TestUnnamedSessionHasNoContextPct(t *testing.T) {
	now := time.Date(2026, 9, 16, 12, 0, 0, 0, time.UTC)
	local := []LocalSessionRow{
		{Tool: "codex", Directory: "/Users/x/fresh",
			LastActive: now.Add(-time.Hour).Format(time.RFC3339)},
	}
	view := assembleSessions(local, nil, 24*time.Hour, now)
	for _, s := range view.Sessions {
		if !s.Named && s.ContextPct != nil {
			t.Errorf("名乗っていないセッションに context_pct が付いている: %v (%s)",
				*s.ContextPct, s.Directory)
		}
	}
}

func TestBusLiveSurvivesConversationCutoff(t *testing.T) {
	now := time.Date(2026, 9, 13, 12, 0, 0, 0, time.UTC)
	old := now.Add(-36 * time.Hour).Format(time.RFC3339)

	local := []LocalSessionRow{
		{Tool: "claude-code", Directory: "/Users/x/cairn-sales", LastActive: old},
		{Tool: "claude-code", Directory: "/Users/x/orphan", LastActive: old},
	}
	named := []SessionRow{{
		ID: "sv-cairn", Who: "me@example.com", Agent: "claude-code",
		Cwd: "/Users/x/cairn-sales", ProjectID: "cairn-abc",
		Live: true, LastActive: old,
	}}

	view := assembleSessions(local, named, 24*time.Hour, now)

	var cairn, orphan *SessionOverview
	for i := range view.Sessions {
		switch view.Sessions[i].Directory {
		case "/Users/x/cairn-sales":
			cairn = &view.Sessions[i]
		case "/Users/x/orphan":
			orphan = &view.Sessions[i]
		}
	}
	if cairn == nil {
		t.Fatal("bus-live なのに会話時刻カットオフで運用室から落ちている (e-6431 の実バグ)")
	}
	if !cairn.Named || cairn.SessionID != "sv-cairn" {
		t.Errorf("名乗り/識別子が落ちている: %+v", cairn)
	}
	if !cairn.TransportLive || cairn.Running || !alive(*cairn) {
		t.Errorf("transport live による生存が落ちている / Running を誤上書き: %+v", cairn)
	}
	if cairn.Project == nil || cairn.Project.ProjectID != "cairn-abc" {
		t.Errorf("DM 宛先のプロジェクトが載っていない: %+v", cairn.Project)
	}
	if orphan != nil {
		t.Error("名乗っていない古い痕跡はカットオフで落ちるべき (溢れ防止)")
	}
}

func TestUnnamedRecentSessionStillShown(t *testing.T) {
	now := time.Date(2026, 9, 13, 12, 0, 0, 0, time.UTC)
	recent := now.Add(-1 * time.Hour).Format(time.RFC3339)
	local := []LocalSessionRow{
		{Tool: "codex", Directory: "/Users/x/fresh", LastActive: recent},
	}
	view := assembleSessions(local, nil, 24*time.Hour, now)
	found := false
	for _, s := range view.Sessions {
		if s.Directory == "/Users/x/fresh" {
			found = true
			if s.Named {
				t.Error("名簿が空なのに名乗り扱いになっている")
			}
		}
	}
	if !found {
		t.Error("新しい未名乗りセッションが落ちている")
	}
}

func TestRemoteSessionCarriesOwnProjectForDM(t *testing.T) {
	named := []SessionRow{{
		ID: "sv-remote", Who: "peer@example.com", Machine: "Mac-mini",
		Agent: "claude-code", Cwd: "/Users/peer/other-proj",
		ProjectID: "other-xyz", Live: true, LastActive: "2030-01-01T00:00:00Z",
	}}
	view := assembleSessions(nil, named, 24*time.Hour, time.Now())
	var found *SessionOverview
	for i := range view.Sessions {
		if view.Sessions[i].SessionID == "sv-remote" {
			found = &view.Sessions[i]
		}
	}
	if found == nil {
		t.Fatal("別マシンの名乗りセッションが一覧から抜けている")
	}
	if found.Project == nil || found.Project.ProjectID != "other-xyz" {
		t.Errorf("宛先ルーティング用のプロジェクトが載っていない: %+v", found.Project)
	}
}

func TestDuplicateLocalTraceDoesNotInheritLiveIdentity(t *testing.T) {
	now := time.Date(2026, 9, 14, 12, 0, 0, 0, time.UTC)
	newer := now.Add(-1 * time.Hour).Format(time.RFC3339)
	older := now.Add(-3 * time.Hour).Format(time.RFC3339)

	local := []LocalSessionRow{
		{Tool: "claude-code", Directory: "/Users/x/proj", LastActive: older, Running: false},
		{Tool: "claude-code", Directory: "/Users/x/proj", LastActive: newer, Running: true},
	}
	named := []SessionRow{{
		ID: "sv-live", Who: "me@example.com", Agent: "claude-code",
		Cwd: "/Users/x/proj", ProjectID: "proj-abc",
		Live: true, LastActive: newer,
	}}

	view := assembleSessions(local, named, 24*time.Hour, now)

	namedCount := 0
	for _, s := range view.Sessions {
		if s.Directory != "/Users/x/proj" {
			continue
		}
		if s.Named {
			namedCount++
			if s.LastActive != newer {
				t.Errorf("名乗りの主が最新行でない: last_active=%s", s.LastActive)
			}
			if s.SessionID != "sv-live" {
				t.Errorf("主の SessionID が名簿と一致しない: %q", s.SessionID)
			}
		} else {
			if s.SessionID != "" {
				t.Errorf("重複行が live の SessionID を継いでいる: %q", s.SessionID)
			}
			if s.Running {
				t.Error("死んだ重複行が稼働中に見えている (偽稼働)")
			}
		}
	}
	if namedCount != 1 {
		t.Errorf("名乗りの主はキーあたり 1 行のはずが %d 行", namedCount)
	}
}

func TestAllDuplicatesBeyondCutoffKeepOnlyClaimer(t *testing.T) {
	now := time.Date(2026, 9, 14, 12, 0, 0, 0, time.UTC)
	newer := now.Add(-30 * time.Hour).Format(time.RFC3339)
	older := now.Add(-40 * time.Hour).Format(time.RFC3339)
	local := []LocalSessionRow{
		{Tool: "claude-code", Directory: "/Users/x/p", LastActive: older, Running: false},
		{Tool: "claude-code", Directory: "/Users/x/p", LastActive: newer, Running: false},
	}
	named := []SessionRow{{
		ID: "sv-live", Agent: "claude-code", Cwd: "/Users/x/p",
		ProjectID: "p-abc", Live: true, LastActive: newer,
	}}
	view := assembleSessions(local, named, 24*time.Hour, now)
	rows := 0
	for _, s := range view.Sessions {
		if s.Directory == "/Users/x/p" {
			rows++
			if !s.Named || s.LastActive != newer {
				t.Errorf("残ったのが最新の主でない: %+v", s)
			}
		}
	}
	if rows != 1 {
		t.Errorf("カットオフ外の重複が畳まれず %d 行残った (退化)", rows)
	}
}

func TestCollapsedPeersDisclosed(t *testing.T) {
	named := []SessionRow{
		{ID: "sv-a", Agent: "claude-code", Cwd: "/Users/x/p", ProjectID: "p", Live: true, LastActive: "2030-01-01T00:00:00Z"},
		{ID: "sv-b", Agent: "claude-code", Cwd: "/Users/x/p", ProjectID: "p", Live: true, LastActive: "2030-01-01T00:00:00Z"},
	}
	local := []LocalSessionRow{
		{Tool: "claude-code", Directory: "/Users/x/p", LastActive: "2030-01-01T00:00:00Z", Running: true},
	}
	view := assembleSessions(local, named, 24*time.Hour, time.Now())
	var claimer *SessionOverview
	for i := range view.Sessions {
		if view.Sessions[i].Named && view.Sessions[i].Directory == "/Users/x/p" {
			claimer = &view.Sessions[i]
		}
	}
	if claimer == nil {
		t.Fatal("名乗りの主が出ていない")
	}
	if claimer.CollapsedPeers != 1 {
		t.Errorf("畳まれた live の開示が誤り: CollapsedPeers=%d (want 1)", claimer.CollapsedPeers)
	}
}

func TestUnnamedSessionHasNoActivity(t *testing.T) {
	view := AllSessions(24*time.Hour, time.Now(), nil)
	for _, s := range view.Sessions {
		if !s.Named && s.Activity != "" {
			t.Errorf("名乗っていないセッションに activity が付いている: %q (%s)",
				s.Activity, s.Directory)
		}
	}
}

func TestNamedSessionOnThisMachineIsNotDuplicated(t *testing.T) {
	a := normalisePath(`C:\Users\x\proj`)
	b := normalisePath("c:/users/x/proj/")
	if a != b {
		t.Fatalf("突き合わせの規則が壊れている: %q vs %q", a, b)
	}
}

func TestNeedsAttention(t *testing.T) {
	cases := []struct {
		name string
		s    SessionOverview
		want bool
	}{
		{"生きていて道具が止まっている = 要対応",
			SessionOverview{Running: true, ToolRunning: false}, true},
		{"道具が動いている = 作業中なので要対応でない",
			SessionOverview{Running: true, ToolRunning: true}, false},
		{"止まっている = 要対応でない",
			SessionOverview{Running: false, ToolRunning: false}, false},
		{"別マシンは道具の状態が分からないので要対応に挙げない",
			SessionOverview{Running: true, ToolRunning: false, Remote: true}, false},
	}
	for _, c := range cases {
		if got := NeedsAttention(c.s); got != c.want {
			t.Errorf("%s: NeedsAttention = %v, want %v", c.name, got, c.want)
		}
	}
}

func TestIsSelf(t *testing.T) {
	me := "me@example.com"
	cases := []struct {
		name  string
		s     SessionOverview
		email string
		want  bool
	}{
		{"名乗っていない (Who 空) = このマシンの分 = 自分",
			SessionOverview{Who: ""}, me, true},
		{"持ち主が自分",
			SessionOverview{Who: "me@example.com"}, me, true},
		{"持ち主が他人",
			SessionOverview{Who: "other@example.com", Remote: true}, me, false},
		{"identity 不明なら別マシンは自分でない",
			SessionOverview{Who: "x@example.com", Remote: true}, "", false},
		{"identity 不明でもこのマシンの名乗りは自分",
			SessionOverview{Who: "x@example.com", Remote: false}, "", true},
	}
	for _, c := range cases {
		if got := isSelf(c.s, c.email); got != c.want {
			t.Errorf("%s: isSelf = %v, want %v", c.name, got, c.want)
		}
	}
}

func TestFilterSessions(t *testing.T) {
	me := "me@example.com"
	pA := &ProjectRef{Name: "A"}
	pB := &ProjectRef{Name: "B"}
	sessions := []SessionOverview{
		{Who: "", Project: pA, Running: true, ToolRunning: true},
		{Who: "me@example.com", Project: pB, Running: true, ToolRunning: false},
		{Who: "other@example.com", Project: pA, Remote: true, Running: true},
	}

	if got := FilterSessions(sessions, SessionFilter{}, me); len(got) != 2 {
		t.Errorf("既定 self で自分の 2 件にならない: %d 件", len(got))
	}
	if got := FilterSessions(sessions, SessionFilter{Scope: "all"}, me); len(got) != 3 {
		t.Errorf("all で 3 件にならない: %d 件", len(got))
	}
	got := FilterSessions(sessions, SessionFilter{Scope: "attention"}, me)
	if len(got) != 1 || got[0].Project.Name != "B" {
		t.Errorf("attention で B の 1 件にならない: %+v", got)
	}
	if got := FilterSessions(sessions, SessionFilter{Scope: "???"}, me); len(got) != 2 {
		t.Errorf("未知 scope が self に倒れていない: %d 件", len(got))
	}
	if len(sessions) != 3 {
		t.Errorf("入力が変更された: %d 件", len(sessions))
	}
}

func TestFilterSessionsAtScale(t *testing.T) {
	const projects, perProject = 40, 25
	me := "me@example.com"
	refs := make([]*ProjectRef, projects)
	for i := range refs {
		refs[i] = &ProjectRef{Name: string(rune('A'+i%26)) + itoaSmall(i)}
	}
	sessions := make([]SessionOverview, 0, projects*perProject)
	wantSelf, wantAttention := 0, 0
	for p := 0; p < projects; p++ {
		for k := 0; k < perProject; k++ {
			s := SessionOverview{Project: refs[p]}
			if k%3 == 0 {
				s.Who = "other@example.com"
				s.Remote = true
				s.Running = true
			} else {
				s.Who = ""
				wantSelf++
				if k%2 == 0 {
					s.Running = true
					s.ToolRunning = false
					wantAttention++
				} else {
					s.Running = true
					s.ToolRunning = true
				}
			}
			sessions = append(sessions, s)
		}
	}
	if got := FilterSessions(sessions, SessionFilter{Scope: "all"}, me); len(got) != projects*perProject {
		t.Errorf("all が全件を返さない: %d / %d", len(got), projects*perProject)
	}
	if got := FilterSessions(sessions, SessionFilter{Scope: "self"}, me); len(got) != wantSelf {
		t.Errorf("self が自分の件数と合わない: %d / %d", len(got), wantSelf)
	}
	if got := FilterSessions(sessions, SessionFilter{Scope: "attention"}, me); len(got) != wantAttention {
		t.Errorf("attention が件数と合わない: %d / %d", len(got), wantAttention)
	}
}

func groupByProjectName(sessions []SessionOverview) map[string][]SessionOverview {
	groups := map[string][]SessionOverview{}
	for _, s := range sessions {
		key := "(プロジェクト外)"
		if s.Project != nil {
			key = s.Project.Name
		}
		groups[key] = append(groups[key], s)
	}
	return groups
}

func TestOpsRoomAtScale(t *testing.T) {
	const projects, perProject = 50, 20
	me := "me@example.com"
	harnesses := []string{"apple-terminal", "iterm2", "kitty", "vscode", ""}
	refs := make([]*ProjectRef, projects)
	for i := range refs {
		refs[i] = &ProjectRef{Name: "proj-" + itoaSmall(i)}
	}
	sessions := make([]SessionOverview, 0, projects*perProject)
	wantSelf, wantAttention, wantJumpEligible := 0, 0, 0
	for p := 0; p < projects; p++ {
		for k := 0; k < perProject; k++ {
			h := harnesses[k%len(harnesses)]
			s := SessionOverview{Project: refs[p], Harness: h}
			if k%4 == 0 {
				s.Who = "other@example.com"
				s.Remote = true
				s.Running = true
			} else {
				s.Who = ""
				s.PID = 1000 + p*perProject + k
				wantSelf++
				if k%2 == 0 {
					s.Running, s.ToolRunning = true, false
					wantAttention++
				} else {
					s.Running, s.ToolRunning = true, true
				}
				if jumpableHarness(h) {
					wantJumpEligible++
				}
			}
			sessions = append(sessions, s)
		}
	}
	applyJumpVerdicts(sessions, "")
	total := projects * perProject

	groups := groupByProjectName(sessions)
	if len(groups) != projects {
		t.Errorf("グループ数がプロジェクト数と合わない: %d / %d", len(groups), projects)
	}
	sum := 0
	for _, g := range groups {
		sum += len(g)
	}
	if sum != total {
		t.Errorf("グループ合計が総数と合わない (取りこぼし/重複): %d / %d", sum, total)
	}

	if got := FilterSessions(sessions, SessionFilter{Scope: "all"}, me); len(got) != total {
		t.Errorf("all が全件を返さない: %d / %d", len(got), total)
	}
	if got := FilterSessions(sessions, SessionFilter{Scope: "self"}, me); len(got) != wantSelf {
		t.Errorf("self が自分の件数と合わない: %d / %d", len(got), wantSelf)
	}
	if got := FilterSessions(sessions, SessionFilter{Scope: "attention"}, me); len(got) != wantAttention {
		t.Errorf("attention が件数と合わない: %d / %d", len(got), wantAttention)
	}

	gotJumpEligible := 0
	for _, s := range sessions {
		if s.Jumpable {
			gotJumpEligible++
		}
	}
	if gotJumpEligible != wantJumpEligible {
		t.Errorf("飛べる対象の解決が規模で崩れている: %d / %d", gotJumpEligible, wantJumpEligible)
	}
	self := FilterSessions(sessions, SessionFilter{Scope: "self"}, me)
	selfJump := 0
	for _, s := range self {
		if s.Jumpable {
			selfJump++
		}
	}
	if selfJump != wantJumpEligible {
		t.Errorf("自分のみ表示に飛べる対象が全部含まれない: %d / %d", selfJump, wantJumpEligible)
	}
}

func itoaSmall(n int) string {
	if n == 0 {
		return "0"
	}
	digits := []byte{}
	for n > 0 {
		digits = append([]byte{byte('0' + n%10)}, digits...)
		n /= 10
	}
	return string(digits)
}

func TestTargetSourceCarriedToOverview(t *testing.T) {
	now := time.Date(2026, 9, 18, 12, 0, 0, 0, time.UTC)
	ts := now.Add(-1 * time.Hour).Format(time.RFC3339)
	local := []LocalSessionRow{
		{Tool: "claude-code", Directory: "/Users/x/beacon/.worktrees/ms-1-fork-ab", LastActive: ts},
	}
	named := []SessionRow{
		{ID: "sv-local", Agent: "claude-code", Cwd: "/Users/x/beacon/.worktrees/ms-1-fork-ab",
			Live: true, LastActive: ts, TargetSource: "fork"},
		{ID: "sv-remote", Agent: "claude-code", Cwd: "/Users/y/beacon",
			Who: "other@example.com", Live: true, LastActive: ts, TargetSource: "declared"},
	}
	view := assembleSessions(local, named, 24*time.Hour, now)
	byID := map[string]string{}
	for _, s := range view.Sessions {
		byID[s.SessionID] = s.TargetSource
	}
	if byID["sv-local"] != "fork" {
		t.Errorf("手元経路で target_source が落ちている: %q", byID["sv-local"])
	}
	if byID["sv-remote"] != "declared" {
		t.Errorf("別マシン経路で target_source が落ちている: %q", byID["sv-remote"])
	}
}

func TestIdentityJoinBySessionID(t *testing.T) {
	now := time.Date(2026, 9, 18, 12, 0, 0, 0, time.UTC)
	fresh := now.Add(-5 * time.Minute).Format(time.RFC3339)
	stale := now.Add(-8 * 24 * time.Hour).Format(time.RFC3339)
	pct := 16
	named := []SessionRow{
		{ID: "sv-current", Agent: "claude-code", Cwd: "/Users/x/p", ProjectID: "p",
			Live: true, LastActive: fresh, Target: "ms-173", TargetLabel: "運用室",
			ContextPct: &pct},
		{ID: "sv-ghost", Agent: "claude-code", Cwd: "/Users/x/p", ProjectID: "p",
			Live: true, LastActive: stale, Target: "ms-121"},
	}
	local := []LocalSessionRow{{
		Tool: "claude-code", Directory: "/Users/x/p", LastActive: fresh,
		Running: true, PID: 111, SessionID: "sv-current",
	}}
	view := assembleSessions(local, named, 24*time.Hour, now)

	var joined, ghost *SessionOverview
	for i := range view.Sessions {
		switch view.Sessions[i].SessionID {
		case "sv-current":
			joined = &view.Sessions[i]
		case "sv-ghost":
			ghost = &view.Sessions[i]
		}
	}
	if joined == nil {
		t.Fatal("identity 突合されたカードが出ていない")
	}
	if joined.Target == nil || joined.Target.ID != "ms-173" {
		t.Errorf("identity 突合の担当が誤り: %+v (幽霊の凍結値を拾った?)", joined.Target)
	}
	if joined.ContextPct == nil || *joined.ContextPct != 16 {
		t.Error("identity 突合の context%% が運ばれていない")
	}
	if joined.CollapsedPeers != 0 {
		t.Errorf("identity 突合は exact なのに CollapsedPeers=%d", joined.CollapsedPeers)
	}
	if ghost == nil {
		t.Fatal("live な幽霊名簿行が黙って消えた (開示されるべき)")
	}
	if ghost.Target != nil && ghost.Target.ID == "ms-173" {
		t.Error("幽霊行が identity 側の担当を継いだ")
	}
}

func TestFallbackPrefersFreshestNamedRow(t *testing.T) {
	now := time.Date(2026, 9, 18, 12, 0, 0, 0, time.UTC)
	fresh := now.Add(-5 * time.Minute).Format(time.RFC3339)
	stale := now.Add(-8 * 24 * time.Hour).Format(time.RFC3339)
	named := []SessionRow{
		{ID: "sv-new", Agent: "claude-code", Cwd: "/Users/x/p", ProjectID: "p",
			Live: true, LastActive: fresh},
		{ID: "sv-old", Agent: "claude-code", Cwd: "/Users/x/p", ProjectID: "p",
			Live: true, LastActive: stale},
	}
	local := []LocalSessionRow{{
		Tool: "claude-code", Directory: "/Users/x/p", LastActive: fresh, Running: true,
	}}
	view := assembleSessions(local, named, 24*time.Hour, now)
	for _, s := range view.Sessions {
		if s.Named && s.Directory == "/Users/x/p" && !s.Remote {
			if s.SessionID != "sv-new" {
				t.Errorf("fallback の主が最新でない: %q (入力順の偶然で選ばれた)", s.SessionID)
			}
			return
		}
	}
	t.Fatal("fallback 突合の主が出ていない")
}

func TestServerStateCarriedToOverview(t *testing.T) {
	now := time.Date(2026, 9, 18, 12, 0, 0, 0, time.UTC)
	fresh := now.Add(-5 * time.Minute).Format(time.RFC3339)
	named := []SessionRow{
		{ID: "sv-here", Agent: "claude-code", Cwd: "/Users/x/p", ProjectID: "p",
			Live: true, LastActive: fresh, State: "awaiting_human"},
		{ID: "sv-far", Agent: "claude-code", Cwd: "/other/q", ProjectID: "q",
			Live: true, LastActive: fresh, State: "awaiting_human"},
	}
	local := []LocalSessionRow{{
		Tool: "claude-code", Directory: "/Users/x/p", LastActive: fresh,
		Running: true, SessionID: "sv-here",
	}}
	view := assembleSessions(local, named, 24*time.Hour, now)
	got := map[string]string{}
	for _, s := range view.Sessions {
		got[s.SessionID] = s.ServerState
	}
	if got["sv-here"] != "awaiting_human" {
		t.Errorf("このマシンの行に server_state が運ばれていない: %q", got["sv-here"])
	}
	if got["sv-far"] != "awaiting_human" {
		t.Errorf("別マシンの行に server_state が運ばれていない: %q", got["sv-far"])
	}
}

func TestConfirmConditionReadsServerState(t *testing.T) {
	page, err := os.ReadFile("page.html")
	if err != nil {
		t.Fatalf("page.html が読めない: %v", err)
	}
	if !strings.Contains(string(page), `s.server_state === "awaiting_human"`) {
		t.Error("page.html の確認待ち判定が server_state (awaiting_human) を読んでいない — " +
			"待機内容が空の選択肢待ちが「待機中」に落ちる回帰 (e-6562)")
	}
}

func TestWorkConditionReadsCanonicalStateNotActivityKind(t *testing.T) {
	page, err := os.ReadFile("page.html")
	if err != nil {
		t.Fatalf("page.html が読めない: %v", err)
	}
	if !strings.Contains(string(page), `s.state === "busy" || s.server_state === "running"`) {
		t.Error("page.html の作業中判定が状態 (busy / server_state=running) を読んでいない — " +
			"判定源が状態以外に変わると待機中の行が作業中に化ける回帰 (2026-09-23 実測)")
	}
	if strings.Contains(string(page), `s.activity_kind === "work"`) {
		t.Error("page.html が activity_kind=work を状態判定に流用している — kind は wait 以外の " +
			"全行に付く文字列ラベルであり、状態の源にすると idle/unknown が作業中に化ける")
	}
}

func TestNamedTranscriptionIdenticalAcrossBothPaths(t *testing.T) {
	now := time.Date(2026, 9, 18, 12, 0, 0, 0, time.UTC)
	fresh := now.Add(-5 * time.Minute).Format(time.RFC3339)
	pct := 42
	n := SessionRow{
		ID: "sv-full", Who: "me@example.com", Machine: "mac-1",
		Agent: "claude-code", Cwd: "/Users/x/p", ProjectID: "proj-9",
		Target: "opp-4", TargetLabel: "商談X", TargetSource: "declared",
		ProjectFocus: "ms-1", Activity: "提案書ドラフト", ActivityKind: "work",
		Harness: "iterm2", Live: true, Healthy: true, LastActive: fresh,
		Branch: "main", HeadSubject: "feat: x", ContextPct: &pct,
		State: "awaiting_human",
	}

	local := []LocalSessionRow{{
		Tool: "claude-code", Directory: "/Users/x/p", LastActive: fresh,
		Running: true, SessionID: "sv-full",
	}}
	viaLocal := assembleSessions(local, []SessionRow{n}, 24*time.Hour, now)

	viaRemote := assembleSessions(nil, []SessionRow{n}, 24*time.Hour, now)

	pick := func(v SessionsView) *SessionOverview {
		for i := range v.Sessions {
			if v.Sessions[i].SessionID == "sv-full" {
				return &v.Sessions[i]
			}
		}
		return nil
	}
	a, b := pick(viaLocal), pick(viaRemote)
	if a == nil || b == nil {
		t.Fatalf("両パスに行が出ていない: local=%v remote=%v", a != nil, b != nil)
	}

	type namedFields struct {
		Named         bool
		SessionID     string
		TransportLive bool
		Machine       string
		Who           string
		Activity      string
		ActivityKind  string
		ServerState   string
		Harness       string
		ContextPct    int
		TargetSource  string
		TargetID      string
		TargetLabel   string
		TargetOrigin  string
		ProjectID     string
	}
	proj := func(o *SessionOverview) namedFields {
		f := namedFields{
			Named: o.Named, SessionID: o.SessionID,
			TransportLive: o.TransportLive, Machine: o.Machine, Who: o.Who,
			Activity: o.Activity, ActivityKind: o.ActivityKind,
			ServerState: o.ServerState, Harness: o.Harness,
			ContextPct: -1, TargetSource: o.TargetSource,
		}
		if o.ContextPct != nil {
			f.ContextPct = *o.ContextPct
		}
		if o.Target != nil {
			f.TargetID, f.TargetLabel, f.TargetOrigin =
				o.Target.ID, o.Target.Label, o.Target.Source
		}
		if o.Project != nil {
			f.ProjectID = o.Project.ProjectID
		}
		return f
	}
	if proj(a) != proj(b) {
		t.Errorf("両構築パスの名簿転写が食い違う:\n local  = %+v\n remote = %+v",
			proj(a), proj(b))
	}
}

func TestInterruptedStateCarriedToOverview(t *testing.T) {
	now := time.Date(2026, 9, 28, 12, 0, 0, 0, time.UTC)
	fresh := now.Add(-5 * time.Minute).Format(time.RFC3339)
	named := []SessionRow{
		{ID: "sv-here", Agent: "claude-code", Cwd: "/Users/x/p", ProjectID: "p",
			Live: false, LastActive: fresh, State: "interrupted"},
		{ID: "sv-far", Agent: "claude-code", Cwd: "/other/q", ProjectID: "q",
			Live: false, LastActive: fresh, State: "interrupted"},
	}
	local := []LocalSessionRow{{
		Tool: "claude-code", Directory: "/Users/x/p", LastActive: fresh,
		Running: false, SessionID: "sv-here",
	}}
	view := assembleSessions(local, named, 24*time.Hour, now)
	got := map[string]string{}
	for _, s := range view.Sessions {
		got[s.SessionID] = s.ServerState
	}
	if got["sv-here"] != "interrupted" {
		t.Errorf("このマシンの行に中断 (interrupted) が運ばれていない: %q — "+
			"中断を運用室で赤く出せなくなる (ms-177)", got["sv-here"])
	}
	if got["sv-far"] != "interrupted" {
		t.Errorf("別マシンの行に中断 (interrupted) が運ばれていない: %q — "+
			"別マシンで事故死したセッションが「終了」に埋もれる (ms-177)", got["sv-far"])
	}
}

func TestStopBucketSplitAndInterruptNotHiddenByDefault(t *testing.T) {
	raw, err := os.ReadFile("page.html")
	if err != nil {
		t.Fatalf("page.html が読めない: %v", err)
	}
	page := string(raw)

	if !strings.Contains(page, `s.server_state === "interrupted"`) {
		t.Error("page.html が中断を server_state=interrupted で判定していない — " +
			"中断が「終了」と同じ灰色に戻り、事故死が見分けられない (ms-177)")
	}

	if !strings.Contains(page, `interrupted: {label: "中断"`) {
		t.Error("page.html の状態語彙 (OPS_STATES) に中断が無い")
	}

	const wantHidden = `const HIDDEN_BY_DEFAULT_STATES = ["stop"];`
	if !strings.Contains(page, wantHidden) {
		t.Errorf("page.html の既定畳み対象が %s になっていない — "+
			"中断が畳まれると赤くしても誰も気づけず、ms-177 が無意味になる", wantHidden)
	}

	if !strings.Contains(page, `HIDDEN_BY_DEFAULT_STATES.includes(liveness(s).key)`) {
		t.Error("page.html の畳み判定が HIDDEN_BY_DEFAULT_STATES を経由していない — " +
			"定数が飾りになり、上の 1 行ガードが素通りする")
	}
}

func TestStateOriginCarriedToOverview(t *testing.T) {
	now := time.Date(2026, 10, 2, 12, 0, 0, 0, time.UTC)
	fresh := now.Add(-5 * time.Minute).Format(time.RFC3339)
	named := []SessionRow{
		{ID: "sv-stuck", Agent: "claude-code", Cwd: "/Users/x/p", ProjectID: "p",
			Live: true, LastActive: fresh, State: "unknown",
			StateOrigin: "stale-running"},
		{ID: "sv-quiet", Agent: "claude-code", Cwd: "/other/q", ProjectID: "q",
			Live: true, LastActive: fresh, State: "unknown",
			StateOrigin: "never-declared"},
	}
	local := []LocalSessionRow{{
		Tool: "claude-code", Directory: "/Users/x/p", LastActive: fresh,
		Running: true, SessionID: "sv-stuck",
	}}
	view := assembleSessions(local, named, 24*time.Hour, now)
	got := map[string]string{}
	for _, s := range view.Sessions {
		got[s.SessionID] = s.ServerStateOrigin
	}
	if got["sv-stuck"] != "stale-running" {
		t.Errorf("このマシンの行に state_origin が運ばれていない: %q — "+
			"止まった「作業中」が待機中と区別できなくなる", got["sv-stuck"])
	}
	if got["sv-quiet"] != "never-declared" {
		t.Errorf("別マシンの行に state_origin が運ばれていない: %q", got["sv-quiet"])
	}
}

func TestStuckRunningSurfacesInPage(t *testing.T) {
	page, err := os.ReadFile("page.html")
	if err != nil {
		t.Fatalf("page.html が読めない: %v", err)
	}
	if !strings.Contains(string(page),
		`s.server_state === "unknown" && s.server_state_origin === "stale-running"`) {
		t.Error("page.html が止まった「作業中」を由来で拾っていない — " +
			"stale-running の行が待機中に沈み、許可待ちで止まったセッションに " +
			"誰も気づけない (ms-173 独立レビュー AX-4)")
	}
	if !strings.Contains(string(page), `&& s.state !== "idle"`) {
		t.Error("page.html の stale-running 分岐が s.state を見ていない — " +
			"ローカルが idle と言っている行まで「確認待ち」で出てしまう " +
			"(推論が同じ行の直接の観測と矛盾してはならない、e-7262)")
	}
}

func TestToolWorkingReadsEachSourceInOrder(t *testing.T) {
	cases := []struct {
		name        string
		in          SessionOverview
		wantWorking bool
		wantSource  workingSource
	}{
		{"プロセス観測が動いていると言えばそれで決まる",
			SessionOverview{ToolRunning: true}, true, workingFromProcess},
		{"プロセス観測が黙っていてもサーバ正典が running なら動いている",
			SessionOverview{ServerState: "running"}, true, workingFromServerState},
		{"サーバ正典の awaiting_human は人を待っている = 動いていない",
			SessionOverview{ServerState: "awaiting_human"}, false, workingFromServerState},
		{"サーバ正典の blocked も動いていない",
			SessionOverview{ServerState: "blocked"}, false, workingFromServerState},
		{"サーバが idle と言えば、ローカルの busy 申告より優先される",
			SessionOverview{ServerState: "idle", State: "busy"}, false, workingFromServerState},
		{"台帳経路の実形 (ToolRunning 未設定 + status=busy) で動いていると読める",
			SessionOverview{State: "busy"}, true, workingFromToolState},
		{"サーバが黙っていてローカルも idle なら動いていない",
			SessionOverview{State: "idle"}, false, workingFromToolState},
		{"出自がひとつも無ければ動いていない",
			SessionOverview{}, false, workingUnspoken},

		{"人を待っている宣言は、粗いプロセス生存に勝つ",
			SessionOverview{ToolRunning: true, ServerState: "awaiting_human"},
			false, workingFromServerState},
		{"事故で止まった宣言は、粗いプロセス生存に勝つ",
			SessionOverview{ToolRunning: true, ServerState: "interrupted"},
			false, workingFromServerState},
		{"外部要因で停止の宣言も、粗いプロセス生存に勝つ",
			SessionOverview{ToolRunning: true, ServerState: "blocked"},
			false, workingFromServerState},
		{"終了の宣言は、ローカルに残った busy 申告に勝つ",
			SessionOverview{ServerState: "terminated", State: "busy"},
			false, workingFromServerState},
		{"何をしているか言えていない宣言は、ローカルの busy 申告に勝つ",
			SessionOverview{ServerState: "unknown", State: "busy"},
			false, workingFromServerState},
		{"ローカルの idle 申告は、粗いプロセス生存に勝つ",
			SessionOverview{ToolRunning: true, State: "idle"},
			false, workingFromToolState},

		{"順位付けしていないサーバ状態は、ローカル申告に流さず止める",
			SessionOverview{ServerState: "some_future_state", State: "busy"},
			false, workingFromUnrankedServerState},
	}
	for _, c := range cases {
		gotWorking, gotSource := toolWorking(c.in)
		if gotWorking != c.wantWorking || gotSource != c.wantSource {
			t.Errorf("%s: toolWorking = (%v, %q), want (%v, %q)",
				c.name, gotWorking, gotSource, c.wantWorking, c.wantSource)
		}
	}
}

func TestNeedsAttentionOnLedgerShapedRows(t *testing.T) {
	cases := []struct {
		name string
		in   SessionOverview
		want bool
	}{
		{"作業中 (サーバ running / 道具 busy) は要対応でない",
			SessionOverview{Running: true, ServerState: "running", State: "busy"}, false},
		{"サーバ running で道具が一瞬 idle でも要対応でない",
			SessionOverview{Running: true, ServerState: "running", State: "idle"}, false},
		{"両方 idle は要対応",
			SessionOverview{Running: true, ServerState: "idle", State: "idle"}, true},
		{"確認待ちは要対応",
			SessionOverview{Running: true, ServerState: "awaiting_human"}, true},
		{"別マシンの行は道具の状態が手元に無いので対象外",
			SessionOverview{TransportLive: true, ServerState: "idle", Remote: true}, false},
		{"生きていない行は要対応でない",
			SessionOverview{ServerState: "idle", State: "idle"}, false},
	}
	for _, c := range cases {
		if got := NeedsAttention(c.in); got != c.want {
			t.Errorf("%s: NeedsAttention = %v, want %v", c.name, got, c.want)
		}
	}
}

func TestAttentionIsStrictSubsetWhenWorkingRowsExist(t *testing.T) {
	p := &ProjectRef{ProjectID: "p1", Name: "P1"}
	rows := []SessionOverview{
		{Who: "me@example.com", Project: p, Running: true, ServerState: "running", State: "busy"},
		{Who: "me@example.com", Project: p, Running: true, ServerState: "running", State: "idle"},
		{Who: "me@example.com", Project: p, Running: true, ServerState: "idle", State: "idle"},
		{Who: "me@example.com", Project: p, Running: true, ServerState: "awaiting_human"},
	}
	all := FilterSessions(rows, SessionFilter{Scope: ScopeAll}, "me@example.com")
	att := FilterSessions(rows, SessionFilter{Scope: ScopeAttention}, "me@example.com")
	if len(all) != 4 {
		t.Fatalf("all = %d, want 4", len(all))
	}
	if len(att) == len(all) {
		t.Fatalf("要対応が全件と同じ (%d 件) = フィルタが退化している", len(att))
	}
	if len(att) != 2 {
		t.Errorf("要対応 = %d 件, want 2 (両方 idle と 確認待ち)", len(att))
	}
}

func TestRecognisedServerStatesMatchesRankingTable(t *testing.T) {
	got := recognisedServerStates()
	if len(got) != len(serverStateWorking) {
		t.Fatalf("読み出し口 %d 件 vs 順位表 %d 件 — ずれている",
			len(got), len(serverStateWorking))
	}
	for _, st := range got {
		if _, ok := serverStateWorking[st]; !ok {
			t.Errorf("読み出し口が順位表に無い状態を返した: %q", st)
		}
		if st != strings.ToLower(strings.TrimSpace(st)) {
			t.Errorf("順位表のキーが正規化されていない: %q (toolWorking は小文字化して引く)", st)
		}
	}
	working := 0
	for _, v := range serverStateWorking {
		if v {
			working++
		}
	}
	if working != 1 {
		t.Errorf("稼働と判定する状態が %d 件 — running だけのはず", working)
	}
}
