package main

import (
	"bufio"
	"database/sql"
	"encoding/json"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
)

type LocalSessionRow struct {
	Tool        string `json:"tool"`
	Directory   string `json:"directory"`
	Title       string `json:"title"`
	LastActive  string `json:"last_active"`
	Running     bool   `json:"running"`
	ToolRunning bool   `json:"tool_running"`
	Name        string `json:"name"`
	State       string `json:"state"`
	Branch      string `json:"branch"`
	Target      string `json:"target_guess"`
	PID         int    `json:"pid,omitempty"`
	Kind        string `json:"kind,omitempty"`
	SessionID   string `json:"session_id,omitempty"`
}

func LocalSessions(root string, since time.Duration, now time.Time) []LocalSessionRow {
	rows := []LocalSessionRow{}
	home, err := os.UserHomeDir()
	if err != nil {
		return rows
	}
	rows = append(rows, claudeSessions(home)...)
	rows = append(rows, opencodeSessions(home)...)
	rows = append(rows, codexSessions(home)...)

	kept := filterAndSort(rows, root, since, now)
	for i := range kept {
		kept[i].Branch = gitBranch(kept[i].Directory)
		kept[i].Target = targetFromBranch(kept[i].Branch)
	}
	return kept
}

func resolveBeaconSIDs(rows []LocalSessionRow) []LocalSessionRow {
	claims := map[string]map[int]string{}
	for i, r := range rows {
		if r.PID <= 0 || r.Directory == "" {
			continue
		}
		byPid, ok := claims[r.Directory]
		if !ok {
			byPid = readBridgeClaims(r.Directory)
			claims[r.Directory] = byPid
		}
		if sid := byPid[r.PID]; sid != "" {
			rows[i].SessionID = sid
		}
	}
	return rows
}

func readBridgeClaims(dir string) map[int]string {
	out := map[int]string{}
	entries, err := os.ReadDir(filepath.Join(dir, ".beacon", "bridges"))
	if err != nil {
		return out
	}
	for _, e := range entries {
		name := e.Name()
		if e.IsDir() || !strings.HasSuffix(name, ".json") ||
			strings.HasSuffix(name, ".delivery.json") {
			continue
		}
		raw, err := os.ReadFile(filepath.Join(dir, ".beacon", "bridges", name))
		if err != nil {
			continue
		}
		var claim struct {
			SessionID string `json:"session_id"`
			ParentPID int    `json:"parent_pid"`
		}
		if err := json.Unmarshal(raw, &claim); err != nil {
			continue
		}
		if claim.SessionID != "" && claim.ParentPID > 0 {
			out[claim.ParentPID] = claim.SessionID
		}
	}
	return out
}

func filterAndSort(rows []LocalSessionRow, root string,
	since time.Duration, now time.Time) []LocalSessionRow {

	cutoff := now.Add(-since)
	kept := []LocalSessionRow{}
	for _, r := range rows {
		if !underRoot(r.Directory, root) {
			continue
		}
		if t, err := time.Parse(time.RFC3339, r.LastActive); err == nil {
			if t.Before(cutoff) {
				continue
			}
		}
		kept = append(kept, r)
	}
	sort.SliceStable(kept, func(i, j int) bool {
		return kept[i].LastActive > kept[j].LastActive
	})
	return kept
}

func underRoot(dir, root string) bool {
	if dir == "" || root == "" {
		return false
	}
	norm := func(s string) string {
		s = strings.ReplaceAll(s, "\\", "/")
		s = strings.TrimRight(s, "/")
		return strings.ToLower(s)
	}
	d, r := norm(dir), norm(root)
	return d == r || strings.HasPrefix(d, r+"/")
}

func claudeSessions(home string) []LocalSessionRow {
	if rows := claudeFromRegistry(home); len(rows) > 0 {
		return rows
	}
	return claudeFromTranscripts(home)
}

func claudeFromRegistry(home string) []LocalSessionRow {
	dir := filepath.Join(home, ".claude", "sessions")
	entries, err := os.ReadDir(dir)
	if err != nil {
		return nil
	}
	var rows []LocalSessionRow
	for _, e := range entries {
		if e.IsDir() || !strings.HasSuffix(e.Name(), ".json") {
			continue
		}
		raw, err := os.ReadFile(filepath.Join(dir, e.Name()))
		if err != nil {
			continue
		}
		var rec struct {
			SessionID string `json:"sessionId"`
			Name      string `json:"name"`
			Cwd       string `json:"cwd"`
			Status    string `json:"status"`
			Kind      string `json:"kind"`
			PID       int    `json:"pid"`
			UpdatedAt any    `json:"updatedAt"`
		}
		if err := json.Unmarshal(raw, &rec); err != nil || rec.Cwd == "" {
			continue
		}
		rows = append(rows, LocalSessionRow{
			Tool:       "claude-code",
			Directory:  rec.Cwd,
			Name:       rec.Name,
			State:      rec.Status,
			LastActive: msToTime(rec.UpdatedAt),
			Running:    processAlive(rec.PID),
			PID:        rec.PID,
			Kind:       rec.Kind,
		})
	}
	return rows
}

func msToTime(v any) string {
	var ms int64
	switch t := v.(type) {
	case float64:
		ms = int64(t)
	case string:
		n, err := strconv.ParseInt(t, 10, 64)
		if err != nil {
			return ""
		}
		ms = n
	default:
		return ""
	}
	if ms <= 0 {
		return ""
	}
	return time.UnixMilli(ms).UTC().Format(time.RFC3339)
}

func claudeFromTranscripts(home string) []LocalSessionRow {
	base := filepath.Join(home, ".claude", "projects")
	entries, err := os.ReadDir(base)
	if err != nil {
		return nil
	}
	running := processRunning("claude")
	var rows []LocalSessionRow
	for _, e := range entries {
		if !e.IsDir() {
			continue
		}
		dir := decodeClaudeDir(e.Name())
		files, err := os.ReadDir(filepath.Join(base, e.Name()))
		if err != nil {
			continue
		}
		for _, f := range files {
			if f.IsDir() || !strings.HasSuffix(f.Name(), ".jsonl") {
				continue
			}
			info, err := f.Info()
			if err != nil {
				continue
			}
			rows = append(rows, LocalSessionRow{
				Tool:        "claude-code",
				Directory:   dir,
				LastActive:  info.ModTime().UTC().Format(time.RFC3339),
				ToolRunning: running,
			})
		}
	}
	return rows
}

func decodeClaudeDir(name string) string {
	s := strings.ReplaceAll(name, "--", ":/")
	s = strings.ReplaceAll(s, "-", "/")
	return s
}

func opencodeSessions(home string) []LocalSessionRow {
	db := filepath.Join(home, ".local", "share", "opencode", "opencode.db")
	if _, err := os.Stat(db); err != nil {
		return nil
	}
	conn, err := sql.Open("sqlite",
		"file:"+filepath.ToSlash(db)+"?mode=ro")
	if err != nil {
		return nil
	}
	defer conn.Close()

	rows, err := conn.Query(
		"SELECT directory, title, time_updated FROM session")
	if err != nil {
		return nil
	}
	defer rows.Close()

	running := processRunning("opencode")
	var out []LocalSessionRow
	for rows.Next() {
		var dir, title sql.NullString
		var updated sql.NullInt64
		if err := rows.Scan(&dir, &title, &updated); err != nil {
			continue
		}
		last := ""
		if updated.Valid && updated.Int64 > 0 {
			last = time.UnixMilli(updated.Int64).UTC().Format(time.RFC3339)
		}
		out = append(out, LocalSessionRow{
			Tool:        "opencode",
			Directory:   dir.String,
			Title:       title.String,
			LastActive:  last,
			ToolRunning: running,
		})
	}
	return out
}

func codexSessions(home string) []LocalSessionRow {
	base := filepath.Join(home, ".codex", "sessions")
	if _, err := os.Stat(base); err != nil {
		return nil
	}
	running := processRunning("codex")
	var out []LocalSessionRow
	var files []string
	filepath.WalkDir(base, func(path string, d os.DirEntry, err error) error {
		if err != nil || d.IsDir() || !strings.HasSuffix(path, ".jsonl") {
			return nil
		}
		files = append(files, path)
		return nil
	})
	sort.Sort(sort.Reverse(sort.StringSlice(files)))
	if len(files) > 200 {
		files = files[:200]
	}
	for _, path := range files {
		dir := codexSessionDir(path)
		if dir == "" {
			continue
		}
		info, err := os.Stat(path)
		if err != nil {
			continue
		}
		out = append(out, LocalSessionRow{
			Tool:        "codex",
			Directory:   dir,
			LastActive:  info.ModTime().UTC().Format(time.RFC3339),
			ToolRunning: running,
		})
	}
	return out
}

func codexSessionDir(path string) string {
	f, err := os.Open(path)
	if err != nil {
		return ""
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 0, 64*1024), 4*1024*1024)
	if !sc.Scan() {
		return ""
	}
	var head struct {
		Payload struct {
			Cwd string `json:"cwd"`
		} `json:"payload"`
	}
	if err := json.Unmarshal(sc.Bytes(), &head); err != nil {
		return ""
	}
	return head.Payload.Cwd
}
