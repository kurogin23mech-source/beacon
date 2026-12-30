package main

const SchemaVersion = 1

const (
	SourceLocal = "local"
	SourceCloud = "cloud"
)

const recentLimit = 10

const (
	statusDone      = "done"
	statusCancelled = "cancelled"
)

var countedTypes = map[string]bool{
	"task": true, "commit": true, "pr": true, "save": true,
}

var prDoneStatuses = map[string]bool{
	"done": true, "cancelled": true,
	"approved": true, "merged": true, "closed": true,
}

type Board struct {
	SchemaVersion int            `json:"schema_version"`
	Project       BoardProject   `json:"project"`
	Progress      Counts         `json:"progress"`
	Targets       []TargetRow    `json:"targets"`
	Operations    []OperationRow `json:"operations"`
	Releases      []ReleaseRow   `json:"releases"`
	Deployments   []DeployRow    `json:"deployments"`
	Deliverables  []any          `json:"deliverables"`
	Documents     []DocumentRow  `json:"documents"`
	Sessions      []SessionRow   `json:"sessions"`
	Runs          []any          `json:"runs"`
	Source        Source         `json:"source"`
	Unsupported   *Unsupported   `json:"unsupported,omitempty"`

	LocalSessions []LocalSessionRow `json:"local_sessions,omitempty"`
}

type BoardProject struct {
	Name       string `json:"name"`
	Objective  string `json:"objective"`
	Summary    string `json:"summary"`
	Profession string `json:"profession"`
}

type Counts struct {
	Total int `json:"total"`
	Done  int `json:"done"`
	Open  int `json:"open"`
}

type WorkItems struct {
	Total int `json:"total"`
	Done  int `json:"done"`
	Open  int `json:"open"`
}

type TargetRow struct {
	ID        string         `json:"id"`
	Label     string         `json:"label"`
	Status    string         `json:"status"`
	Kind      string         `json:"kind"`
	WorkItems WorkItems      `json:"work_items"`
	IsDone    bool           `json:"is_done"`
	IsOpen    bool           `json:"is_open"`
	Detail    map[string]any `json:"detail"`
}

type OperationRow struct {
	ID        string `json:"id"`
	Title     string `json:"title"`
	Status    string `json:"status"`
	Frequency string `json:"frequency"`
	OpenedAt  string `json:"opened_at"`
}

type ReleaseRow struct {
	ID          string `json:"id"`
	Version     string `json:"version"`
	Date        string `json:"date"`
	Description string `json:"description"`
}

type DeployRow struct {
	ID          string `json:"id"`
	Date        string `json:"date"`
	Environment string `json:"environment"`
	Description string `json:"description"`
}

type DocumentRow struct {
	ID        string `json:"id"`
	Title     string `json:"title"`
	Scope     string `json:"scope"`
	UpdatedAt string `json:"updated_at"`
	Target    string `json:"target"`
}

type SessionRow struct {
	ID           string `json:"id"`
	Who          string `json:"who"`
	Machine      string `json:"machine"`
	Agent        string `json:"agent"`
	Cwd          string `json:"cwd"`
	ProjectID    string `json:"project_id"`
	Target       string `json:"target"`
	TargetLabel  string `json:"target_label"`
	TargetSource string `json:"target_source"`
	ProjectFocus string `json:"project_focus"`
	Activity     string `json:"activity"`
	ActivityKind string `json:"activity_kind,omitempty"`
	Harness      string `json:"harness"`
	State        string `json:"state,omitempty"`
	StateOrigin  string `json:"state_origin,omitempty"`
	Live         bool   `json:"live"`
	Healthy      bool   `json:"healthy"`
	LastActive   string `json:"last_active"`
	Branch       string `json:"branch"`
	HeadSubject  string `json:"head_subject"`
	ContextPct   *int   `json:"context_pct,omitempty"`
}

type Source struct {
	Kind      string `json:"kind"`
	ProjectID string `json:"project_id"`
}

type Unsupported struct {
	TargetClassCount int      `json:"target_class_count"`
	TargetClassNames []string `json:"target_class_names"`
	Reason           string   `json:"reason"`
}

func targetLabel(ms Milestone) string {
	if ms.Label != "" {
		return ms.Label
	}
	if ms.Title != "" {
		return ms.Title
	}
	return ms.Name
}

func countTaskStatus(entries []Entry) (total, done int) {
	for _, e := range entries {
		if countedTypes[e.Type] {
			total++
			if e.Type == "pr" {
				if prDoneStatuses[e.Status] {
					done++
				}
			} else if e.Status == statusDone || e.Status == statusCancelled {
				done++
			}
		}
		t, d := countTaskStatus(e.Entries)
		total += t
		done += d
	}
	return total, done
}

func projectTargets(p *Project) []TargetRow {
	rows := make([]TargetRow, 0, len(p.Milestones))
	for _, ms := range p.Milestones {
		if ms.Status == statusCancelled {
			continue
		}
		total, done := countTaskStatus(ms.Entries)
		status := ms.Status
		if status == "" {
			status = "todo"
		}
		open := total - done
		if open < 0 {
			open = 0
		}
		rows = append(rows, TargetRow{
			ID:        ms.ID,
			Label:     targetLabel(ms),
			Status:    status,
			Kind:      "milestone",
			WorkItems: WorkItems{Total: total, Done: done, Open: open},
			IsDone:    status == statusDone,
			IsOpen:    status != statusDone && status != statusCancelled,
			Detail: map[string]any{
				"progress":    ms.Progress,
				"target_date": derefOrNil(ms.TargetDate),
				"priority":    ms.Priority,
			},
		})
	}
	return rows
}

func unsupportedClasses(p *Project) *Unsupported {
	if len(p.TargetClasses) == 0 {
		return nil
	}
	names := make([]string, 0, len(p.TargetClasses))
	for _, tc := range p.TargetClasses {
		if tc.Label != "" {
			names = append(names, tc.Label)
		} else if tc.Kind != "" {
			names = append(names, tc.Kind)
		}
	}
	sortStrings(names)
	return &Unsupported{
		TargetClassCount: len(names),
		TargetClassNames: names,
		Reason: "このビューワーは組み込みの対象クラスのみ表示します。" +
			"記述子で定義された対象クラスは一覧に含まれていません。",
	}
}

func devDeliverables() []any {
	return []any{
		map[string]any{
			"target_class": "milestone",
			"kind":         "feature-map",
			"label":        "機能",
			"projector":    "changelog",
			"ref":          "",
		},
	}
}

func BuildBoard(p *Project, source, projectID string,
	documents []DocumentRow, sessions []SessionRow) *Board {

	rows := projectTargets(p)
	counts := Counts{Total: len(rows)}
	for _, r := range rows {
		if r.IsDone {
			counts.Done++
		}
		if r.IsOpen {
			counts.Open++
		}
	}

	profession := p.Profession
	if profession == "" {
		profession = "dev"
	}

	if documents == nil {
		documents = []DocumentRow{}
	}
	if sessions == nil {
		sessions = []SessionRow{}
	}

	return &Board{
		SchemaVersion: SchemaVersion,
		Project: BoardProject{
			Name:       p.Name,
			Objective:  p.Objective,
			Summary:    p.Summary,
			Profession: profession,
		},
		Progress:     counts,
		Targets:      rows,
		Operations:   operationRows(p.Operations),
		Releases:     releaseRows(p.Releases),
		Deployments:  deployRows(p.Deployments),
		Deliverables: deliverablesFor(profession),
		Documents:    documents,
		Sessions:     sessions,
		Runs:         []any{},
		Source:       Source{Kind: source, ProjectID: projectID},
		Unsupported:  unsupportedClasses(p),
	}
}

func operationRows(ops []Operation) []OperationRow {
	rows := make([]OperationRow, 0, len(ops))
	for _, o := range ops {
		rows = append(rows, OperationRow{
			ID: o.ID, Title: o.Title, Status: o.Status,
			Frequency: o.Schedule.Frequency, OpenedAt: o.OpenedAt,
		})
	}
	return rows
}

func tail[T any](xs []T, n int) []T {
	if len(xs) > n {
		return xs[len(xs)-n:]
	}
	return xs
}

func releaseRows(rels []Release) []ReleaseRow {
	rels = tail(rels, recentLimit)
	rows := make([]ReleaseRow, 0, len(rels))
	for _, r := range rels {
		rows = append(rows, ReleaseRow{
			ID: r.ID, Version: r.Semver, Date: r.Date, Description: r.Description,
		})
	}
	return rows
}

func deployRows(deps []Deployment) []DeployRow {
	deps = tail(deps, recentLimit)
	rows := make([]DeployRow, 0, len(deps))
	for _, d := range deps {
		rows = append(rows, DeployRow{
			ID: d.ID, Date: d.Date, Environment: d.Environment,
			Description: d.Description,
		})
	}
	return rows
}

func deliverablesFor(profession string) []any {
	if profession == "dev" {
		return devDeliverables()
	}
	return []any{}
}

func derefOrNil(v *string) any {
	if v == nil {
		return nil
	}
	return *v
}

func sortStrings(s []string) {
	for i := 1; i < len(s); i++ {
		for j := i; j > 0 && s[j] < s[j-1]; j-- {
			s[j], s[j-1] = s[j-1], s[j]
		}
	}
}
