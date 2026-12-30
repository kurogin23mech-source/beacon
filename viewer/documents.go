package main

import (
	"os"
	"path/filepath"
	"sort"
	"strings"
)

func localDocuments(beaconDir string) []DocumentRow {
	rows := []DocumentRow{}
	dir := filepath.Join(beaconDir, "documents")
	entries, err := os.ReadDir(dir)
	if err != nil {
		return rows
	}
	for _, e := range entries {
		if e.IsDir() || !strings.HasSuffix(e.Name(), ".md") {
			continue
		}
		row := DocumentRow{ID: strings.TrimSuffix(e.Name(), ".md")}
		raw, err := os.ReadFile(filepath.Join(dir, e.Name()))
		if err == nil {
			applyFrontMatter(&row, string(raw))
		}
		if info, err := e.Info(); err == nil && row.UpdatedAt == "" {
			row.UpdatedAt = info.ModTime().UTC().Format("2006-01-02T15:04:05Z")
		}
		if row.Title == "" {
			row.Title = row.ID
		}
		rows = append(rows, row)
	}
	sort.SliceStable(rows, func(i, j int) bool {
		return rows[i].UpdatedAt > rows[j].UpdatedAt
	})
	return rows
}

func applyFrontMatter(row *DocumentRow, text string) {
	if !strings.HasPrefix(text, "---") {
		return
	}
	rest := strings.TrimPrefix(text, "---")
	end := strings.Index(rest, "\n---")
	if end < 0 {
		return
	}
	for _, line := range strings.Split(rest[:end], "\n") {
		key, value, found := strings.Cut(line, ":")
		if !found {
			continue
		}
		key = strings.TrimSpace(key)
		value = strings.Trim(strings.TrimSpace(value), `"'`)
		switch key {
		case "title":
			row.Title = value
		case "scope":
			row.Scope = value
		case "updated_at":
			row.UpdatedAt = value
		case "target", "milestone":
			if row.Target == "" {
				row.Target = value
			}
		}
	}
}
