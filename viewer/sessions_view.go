package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"
)

type ProjectRef struct {
	Name      string `json:"name"`
	Dir       string `json:"dir"`
	ProjectID string `json:"project_id"`
}

type Attribution struct {
	ID     string `json:"id"`
	Label  string `json:"label"`
	Source string `json:"source"`
}

type SessionOverview struct {
	Tool              string       `json:"tool"`
	Name              string       `json:"name"`
	State             string       `json:"state"`
	Title             string       `json:"title"`
	Directory         string       `json:"directory"`
	Branch            string       `json:"branch"`
	LastActive        string       `json:"last_active"`
	Running           bool         `json:"running"`
	ToolRunning       bool         `json:"tool_running"`
	TransportLive     bool         `json:"transport_live"`
	Project           *ProjectRef  `json:"project,omitempty"`
	Target            *Attribution `json:"target,omitempty"`
	Task              *Attribution `json:"task,omitempty"`
	TargetSource      string       `json:"target_source,omitempty"`
	Activity          string       `json:"activity,omitempty"`
	ActivityKind      string       `json:"activity_kind,omitempty"`
	ServerState       string       `json:"server_state,omitempty"`
	ServerStateOrigin string       `json:"server_state_origin,omitempty"`
	Named             bool         `json:"named"`
	SessionID         string       `json:"session_id,omitempty"`
	PID               int          `json:"pid,omitempty"`
	Harness           string       `json:"harness,omitempty"`
	Jumpable          bool         `json:"jumpable"`
	Kind              string       `json:"kind,omitempty"`
	HarnessProbe      string       `json:"-"`
	JumpBlocked       string       `json:"jump_blocked,omitempty"`
	Machine           string       `json:"machine,omitempty"`
	Who               string       `json:"who,omitempty"`
	Remote            bool         `json:"remote"`
	CollapsedPeers    int          `json:"collapsed_peers,omitempty"`
	ContextPct        *int         `json:"context_pct,omitempty"`
}

type SessionsView struct {
	Sessions     []SessionOverview `json:"sessions"`
	NoProject    int               `json:"no_project"`
	Scope        string            `json:"scope"`
	Total        int               `json:"total"`
	Shown        int               `json:"shown"`
	RosterStatus string            `json:"roster_status"`
}

const (
	RosterOK          = "ok"
	RosterUnavailable = "unavailable"
	RosterNA          = "n/a"
)

func AllSessions(since time.Duration, now time.Time,
	named []SessionRow) SessionsView {

	rows := []LocalSessionRow{}
	home, err := os.UserHomeDir()
	if err != nil {
		return SessionsView{Sessions: []SessionOverview{}}
	}
	rows = append(rows, claudeSessions(home)...)
	rows = append(rows, opencodeSessions(home)...)
	rows = append(rows, codexSessions(home)...)
	rows = resolveBeaconSIDs(rows)
	return assembleSessions(rows, named, since, now)
}

type keptRow struct {
	row     LocalSessionRow
	named   SessionRow
	isNamed bool
	viaSID  bool
}

func parseActive(s string) (time.Time, bool) {
	t, err := time.Parse(time.RFC3339, s)
	return t, err == nil
}

func laterActive(a, b string) bool {
	ta, oka := parseActive(a)
	tb, okb := parseActive(b)
	if oka && okb {
		return ta.After(tb)
	}
	if oka != okb {
		return oka
	}
	return a > b
}

func indexNamedBySID(named []SessionRow) map[string]SessionRow {
	bySID := map[string]SessionRow{}
	for _, n := range named {
		if n.ID != "" {
			bySID[n.ID] = n
		}
	}
	return bySID
}

func indexNamedByDir(named []SessionRow, consumedSID map[string]bool) (map[string]SessionRow, map[string]int) {
	byDir := map[string]SessionRow{}
	counts := map[string]int{}
	for _, n := range named {
		if n.Cwd == "" || consumedSID[n.ID] {
			continue
		}
		key := namedKey(n.Cwd, n.Agent)
		if prev, ok := byDir[key]; !ok || laterActive(n.LastActive, prev.LastActive) {
			byDir[key] = n
		}
		counts[key]++
	}
	return byDir, counts
}

func selectKept(rows []LocalSessionRow, namedBySID map[string]SessionRow,
	namedByDir map[string]SessionRow, cutoff time.Time) []keptRow {

	claimed := map[string]bool{}
	claimedSID := map[string]bool{}
	kept := []keptRow{}
	for _, r := range rows {
		if r.Directory == "" {
			continue
		}
		if r.SessionID != "" {
			if n, ok := namedBySID[r.SessionID]; ok && !claimedSID[r.SessionID] {
				claimedSID[r.SessionID] = true
				kept = append(kept, keptRow{row: r, named: n, isNamed: true, viaSID: true})
				continue
			}
		}
		key := namedKey(r.Directory, r.Tool)
		n, inRoster := namedByDir[key]
		isClaimer := inRoster && !claimed[key]
		if isClaimer {
			claimed[key] = true
		} else if t, ok := parseActive(r.LastActive); ok && t.Before(cutoff) {
			continue
		}
		kept = append(kept, keptRow{row: r, named: n, isNamed: isClaimer})
	}
	return kept
}

func assembleSessions(rows []LocalSessionRow, named []SessionRow,
	since time.Duration, now time.Time) SessionsView {

	namedBySID := indexNamedBySID(named)
	consumedSID := map[string]bool{}
	for _, r := range rows {
		if r.SessionID == "" {
			continue
		}
		if _, ok := namedBySID[r.SessionID]; ok {
			consumedSID[r.SessionID] = true
		}
	}
	namedByDir, namedCounts := indexNamedByDir(named, consumedSID)

	sort.SliceStable(rows, func(i, j int) bool {
		return laterActive(rows[i].LastActive, rows[j].LastActive)
	})
	kept := selectKept(rows, namedBySID, namedByDir, now.Add(-since))

	lookup := newProjectLookup()
	seenNamed := map[string]bool{}
	seenNamedSID := map[string]bool{}
	out := SessionsView{Sessions: []SessionOverview{}}
	for _, kr := range kept {
		r := kr.row
		o := SessionOverview{
			Tool: r.Tool, Name: r.Name, State: r.State, Title: r.Title,
			Directory: r.Directory, LastActive: r.LastActive,
			Running: r.Running, ToolRunning: r.ToolRunning,
			Branch: gitBranch(r.Directory),
			PID:    r.PID,
			Kind:   r.Kind,
		}

		proj := lookup.forDir(r.Directory)
		o.Project = proj
		if proj == nil {
			out.NoProject++
		}

		subject := gitHeadSubject(r.Directory)

		n := kr.named
		if kr.isNamed {
			if kr.viaSID {
				seenNamedSID[n.ID] = true
			} else {
				seenNamed[namedKey(r.Directory, r.Tool)] = true
			}
			applyNamed(&o, n)
			if !kr.viaSID {
				if extra := namedCounts[namedKey(r.Directory, r.Tool)] - 1; extra > 0 {
					o.CollapsedPeers = extra
				}
			}
		}

		if o.Target == nil {
			if id := targetFromBranch(o.Branch); id != "" {
				o.Target = &Attribution{ID: id, Source: "branch"}
			} else if id := targetFromBranch(subject); id != "" {
				o.Target = &Attribution{ID: id, Source: "commit"}
			}
		}

		if id := taskFromSubject(subject); id != "" {
			o.Task = &Attribution{ID: id, Source: "commit"}
		}

		lookup.decorate(proj, &o)
		out.Sessions = append(out.Sessions, o)
	}

	for _, n := range named {
		if seenNamedSID[n.ID] || seenNamed[namedKey(n.Cwd, n.Agent)] {
			continue
		}
		o := SessionOverview{
			Tool:       n.Agent,
			Name:       n.Who,
			Directory:  n.Cwd,
			Branch:     n.Branch,
			LastActive: n.LastActive,
			Remote:     true,
		}
		applyNamed(&o, n)
		out.Sessions = append(out.Sessions, o)
	}

	sort.SliceStable(out.Sessions, func(i, j int) bool {
		return laterActive(out.Sessions[i].LastActive, out.Sessions[j].LastActive)
	})
	return out
}

func applyNamed(o *SessionOverview, n SessionRow) {
	o.Named = true
	o.SessionID = n.ID
	o.TransportLive = n.Live
	o.Machine = n.Machine
	o.Who = n.Who
	o.Activity = n.Activity
	o.ActivityKind = n.ActivityKind
	o.ServerState = n.State
	o.ServerStateOrigin = n.StateOrigin
	o.Harness = n.Harness
	o.ContextPct = n.ContextPct
	o.TargetSource = n.TargetSource
	if n.Target != "" {
		o.Target = &Attribution{
			ID: n.Target, Label: n.TargetLabel, Source: "beacon"}
	}
	if n.ProjectID != "" {
		if o.Project == nil {
			o.Project = &ProjectRef{ProjectID: n.ProjectID}
		} else if o.Project.ProjectID == "" {
			o.Project.ProjectID = n.ProjectID
		}
	}
}

func alive(s SessionOverview) bool {
	return s.Running || s.TransportLive
}

func namedKey(dir, tool string) string {
	return normalisePath(dir) + "	" + strings.ToLower(strings.TrimSpace(tool))
}

func normalisePath(p string) string {
	return strings.ToLower(strings.TrimRight(strings.ReplaceAll(p, "\\", "/"), "/"))
}

var taskPattern = regexp.MustCompile(`(?i)\b(e-\d+)`)

func taskFromSubject(subject string) string {
	m := taskPattern.FindStringSubmatch(subject)
	if m == nil {
		return ""
	}
	return strings.ToLower(m[1])
}

func gitHeadSubject(dir string) string {
	if _, err := exec.LookPath("git"); err != nil {
		return ""
	}
	cmd := exec.Command("git", "-C", dir, "log", "-1", "--pretty=%s")
	out, err := cmd.Output()
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(out))
}

type projectLookup struct {
	mu    sync.Mutex
	refs  map[string]*ProjectRef
	datas map[string]*Project
}

func newProjectLookup() *projectLookup {
	return &projectLookup{
		refs:  map[string]*ProjectRef{},
		datas: map[string]*Project{},
	}
}

func (l *projectLookup) forDir(dir string) *ProjectRef {
	src, err := OpenLocal(dir)
	if err != nil {
		return nil
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	if ref, ok := l.refs[src.BeaconDir]; ok {
		return ref
	}
	ref := &ProjectRef{
		Dir:       filepath.Dir(src.BeaconDir),
		ProjectID: src.CloudProjectID(),
	}
	data, err := src.Load()
	if err == nil && data != nil {
		ref.Name = data.Name
		l.datas[src.BeaconDir] = data
	}
	if ref.Name == "" {
		ref.Name = filepath.Base(ref.Dir)
	}
	l.refs[src.BeaconDir] = ref
	return ref
}

func (l *projectLookup) decorate(ref *ProjectRef, o *SessionOverview) {
	if ref == nil {
		return
	}
	l.mu.Lock()
	data := l.datas[filepath.Join(ref.Dir, ".beacon")]
	l.mu.Unlock()
	if data == nil {
		return
	}
	for _, ms := range data.Milestones {
		if o.Target != nil && o.Target.Label == "" && ms.ID == o.Target.ID {
			o.Target.Label = targetLabel(ms)
		}
		if o.Task != nil && o.Task.Label == "" {
			if label := findEntryLabel(ms.Entries, o.Task.ID); label != "" {
				o.Task.Label = label
			}
		}
	}
}

const (
	ScopeSelf      = "self"
	ScopeAttention = "attention"
	ScopeAll       = "all"
)

func KnownScope(scope string) bool {
	switch scope {
	case ScopeSelf, ScopeAttention, ScopeAll:
		return true
	}
	return false
}

type SessionFilter struct {
	Scope string `json:"scope"`
}

type workingSource string

const (
	workingFromProcess             workingSource = "process"
	workingFromServerState         workingSource = "server_state"
	workingFromUnrankedServerState workingSource = "server_state_unranked"
	workingFromToolState           workingSource = "tool_state"
	workingUnspoken                workingSource = ""
)

var serverStateWorking = map[string]bool{
	"running":        true,
	"idle":           false,
	"awaiting_human": false,
	"blocked":        false,
	"terminated":     false,
	"unknown":        false,
	"interrupted":    false,
}

func recognisedServerStates() []string {
	out := make([]string, 0, len(serverStateWorking))
	for k := range serverStateWorking {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

func toolWorking(s SessionOverview) (bool, workingSource) {
	if st := strings.ToLower(strings.TrimSpace(s.ServerState)); st != "" {
		if working, ranked := serverStateWorking[st]; ranked {
			return working, workingFromServerState
		}
		return false, workingFromUnrankedServerState
	}
	if st := strings.ToLower(strings.TrimSpace(s.State)); st != "" {
		return st == "busy", workingFromToolState
	}
	if s.ToolRunning {
		return true, workingFromProcess
	}
	return false, workingUnspoken
}

func NeedsAttention(s SessionOverview) bool {
	if !alive(s) || s.Remote {
		return false
	}
	working, _ := toolWorking(s)
	return !working
}

func isSelf(s SessionOverview, selfEmail string) bool {
	if strings.TrimSpace(s.Who) == "" {
		return true
	}
	if strings.TrimSpace(selfEmail) == "" {
		return !s.Remote
	}
	return strings.EqualFold(strings.TrimSpace(s.Who), strings.TrimSpace(selfEmail))
}

func FilterSessions(sessions []SessionOverview, f SessionFilter,
	selfEmail string) []SessionOverview {

	out := make([]SessionOverview, 0, len(sessions))
	for _, s := range sessions {
		switch f.Scope {
		case ScopeAttention:
			if !NeedsAttention(s) {
				continue
			}
		case ScopeAll:
		default:
			if !isSelf(s, selfEmail) {
				continue
			}
		}
		out = append(out, s)
	}
	return out
}

func findEntryLabel(entries []Entry, id string) string {
	for _, e := range entries {
		if strings.EqualFold(e.ID, id) {
			return e.Description
		}
		if label := findEntryLabel(e.Entries, id); label != "" {
			return label
		}
	}
	return ""
}
