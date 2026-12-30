package main

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"

	_ "modernc.org/sqlite"
)

type Project struct {
	Name       string      `json:"name"`
	Objective  string      `json:"objective"`
	Summary    string      `json:"summary"`
	Profession string      `json:"profession"`
	Milestones []Milestone `json:"milestones"`

	Operations  []Operation  `json:"operations"`
	Releases    []Release    `json:"releases"`
	Deployments []Deployment `json:"deployments"`

	TargetClasses []TargetClass `json:"target_classes"`
}

type TargetClass struct {
	Kind  string `json:"kind"`
	Label string `json:"label"`
}

type Operation struct {
	ID       string `json:"id"`
	Title    string `json:"title"`
	Status   string `json:"status"`
	OpenedAt string `json:"opened_at"`
	Schedule struct {
		Frequency string `json:"frequency"`
	} `json:"schedule"`
}

type Release struct {
	ID          string `json:"id"`
	Semver      string `json:"semver"`
	Date        string `json:"date"`
	Description string `json:"description"`
}

type Deployment struct {
	ID          string `json:"id"`
	Date        string `json:"date"`
	Environment string `json:"environment"`
	Description string `json:"description"`
}

type Milestone struct {
	ID         string  `json:"id"`
	Label      string  `json:"label"`
	Title      string  `json:"title"`
	Name       string  `json:"name"`
	Status     string  `json:"status"`
	Progress   int     `json:"progress"`
	TargetDate *string `json:"target_date"`
	Priority   string  `json:"priority"`
	Entries    []Entry `json:"entries"`
}

type Entry struct {
	ID          string  `json:"id"`
	Type        string  `json:"type"`
	Status      string  `json:"status"`
	Description string  `json:"description"`
	Priority    string  `json:"priority"`
	CreatedAt   string  `json:"created_at"`
	Entries     []Entry `json:"entries"`
}

type LocalSource struct {
	BeaconDir string
	Kind      string
}

func OpenLocal(path string) (*LocalSource, error) {
	if path == "" {
		path = "."
	}
	abs, err := filepath.Abs(path)
	if err != nil {
		return nil, err
	}
	for dir := abs; ; {
		if hasProjectData(dir) {
			return &LocalSource{BeaconDir: dir}, nil
		}
		beacon := filepath.Join(dir, ".beacon")
		if st, err := os.Stat(beacon); err == nil && st.IsDir() && hasProjectData(beacon) {
			return &LocalSource{BeaconDir: beacon}, nil
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			break
		}
		dir = parent
	}
	return nil, fmt.Errorf("%s とその上のフォルダに Beacon のデータが見つかりません。\n"+
		"  Beacon プロジェクトの場所を指定してください:\n"+
		"    viewer --path <.beacon があるフォルダ>", abs)
}

func resolveOpenTarget(path string) (string, error) {
	if strings.TrimSpace(path) == "" {
		return "", fmt.Errorf("開く場所が指定されていません。実在するフォルダの絶対パスまたは相対パスを指定してください (例: /Users/you/myproject または ./myproject)")
	}
	abs, err := filepath.Abs(path)
	if err != nil {
		return "", fmt.Errorf("パス %q を絶対パスに解決できませんでした (%v)。正しいフォルダのパスを指定してください", path, err)
	}
	info, err := os.Stat(abs)
	if err != nil {
		return "", fmt.Errorf("%s が見つかりません。実在するフォルダを指定してください。", abs)
	}
	if !info.IsDir() {
		return "", fmt.Errorf("%s はフォルダではありません。Beacon プロジェクトのフォルダ (.beacon を含む場所) を指定してください。", abs)
	}
	return abs, nil
}

func hasProjectData(dir string) bool {
	for _, name := range []string{"project.db", "project.json"} {
		if _, err := os.Stat(filepath.Join(dir, name)); err == nil {
			return true
		}
	}
	return false
}

func (s *LocalSource) IsCloudLinked() bool {
	return s.CloudProjectID() != ""
}

func (s *LocalSource) CloudProjectID() string {
	raw, err := os.ReadFile(filepath.Join(s.BeaconDir, "cloud.json"))
	if err != nil {
		return ""
	}
	var cfg struct {
		ProjectID string `json:"project_id"`
	}
	if err := json.Unmarshal(raw, &cfg); err != nil {
		return ""
	}
	return cfg.ProjectID
}

func (s *LocalSource) Load() (*Project, error) {
	dbPath := filepath.Join(s.BeaconDir, "project.db")
	if _, err := os.Stat(dbPath); err == nil {
		p, err := loadFromSqlite(dbPath)
		if err == nil {
			s.Kind = "sqlite"
			return p, nil
		}
		jsonPath := filepath.Join(s.BeaconDir, "project.json")
		if _, statErr := os.Stat(jsonPath); statErr != nil {
			return nil, err
		}
	}
	p, err := loadFromJSON(filepath.Join(s.BeaconDir, "project.json"))
	if err != nil {
		return nil, err
	}
	s.Kind = "json"
	return p, nil
}

func loadFromJSON(path string) (*Project, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var p Project
	if err := json.Unmarshal(raw, &p); err != nil {
		return nil, fmt.Errorf("%s を読めません: %w", path, err)
	}
	return &p, nil
}

const (
	pkMeta      = "meta"
	pkMilestone = "milestone"
	pkEntry     = "entry"
)

func loadFromSqlite(dbPath string) (*Project, error) {
	dsn := fmt.Sprintf("file:%s?mode=ro", filepath.ToSlash(dbPath))
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, err
	}
	defer db.Close()

	rows, err := db.Query("SELECT pk, sk, data FROM kv")
	if err != nil {
		return nil, fmt.Errorf("%s を読めません: %w", dbPath, err)
	}
	defer rows.Close()

	var (
		metaRaw    []byte
		msRaw      = map[string][]byte{}
		msOrder    []string
		entriesRaw = map[string][][]byte{}
	)
	for rows.Next() {
		var pk, sk, data string
		if err := rows.Scan(&pk, &sk, &data); err != nil {
			return nil, err
		}
		switch pk {
		case pkMeta:
			metaRaw = []byte(data)
		case pkMilestone:
			if _, seen := msRaw[sk]; !seen {
				msOrder = append(msOrder, sk)
			}
			msRaw[sk] = []byte(data)
		case pkEntry:
			msID, _, found := strings.Cut(sk, "#")
			if !found || msID == "" {
				continue
			}
			entriesRaw[msID] = append(entriesRaw[msID], []byte(data))
		}
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}

	var p Project
	if len(metaRaw) > 0 {
		if err := json.Unmarshal(metaRaw, &p); err != nil {
			return nil, fmt.Errorf("プロジェクトの基本情報を読めません: %w", err)
		}
	}
	p.Milestones = nil

	sortMilestoneIDs(msOrder)
	for _, msID := range msOrder {
		var ms Milestone
		if err := json.Unmarshal(msRaw[msID], &ms); err != nil {
			continue
		}
		ms.Entries = nil
		for _, raw := range entriesRaw[msID] {
			var e Entry
			if err := json.Unmarshal(raw, &e); err != nil {
				continue
			}
			ms.Entries = append(ms.Entries, e)
		}
		sortEntries(ms.Entries)
		p.Milestones = append(p.Milestones, ms)
	}
	return &p, nil
}

var msIDPattern = regexp.MustCompile(`^ms-(\d+)$`)

func sortMilestoneIDs(ids []string) {
	sort.SliceStable(ids, func(i, j int) bool {
		gi, ni := msIDOrder(ids[i])
		gj, nj := msIDOrder(ids[j])
		if gi != gj {
			return gi < gj
		}
		if gi == 0 {
			return ni < nj
		}
		return ids[i] < ids[j]
	})
}

func msIDOrder(id string) (group, num int) {
	if m := msIDPattern.FindStringSubmatch(id); m != nil {
		n, err := strconv.Atoi(m[1])
		if err == nil {
			return 0, n
		}
	}
	return 1, 0
}

func sortEntries(entries []Entry) {
	sort.SliceStable(entries, func(i, j int) bool {
		ti, tj := entries[i].CreatedAt, entries[j].CreatedAt
		if ti == "" {
			ti = "￿"
		}
		if tj == "" {
			tj = "￿"
		}
		if ti != tj {
			return ti < tj
		}
		return entries[i].ID < entries[j].ID
	})
}
