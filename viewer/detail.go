package main

import "sort"

type WorkItemRow struct {
	ID          string        `json:"id"`
	Type        string        `json:"type"`
	Status      string        `json:"status"`
	Description string        `json:"description"`
	Priority    string        `json:"priority"`
	IsDone      bool          `json:"is_done"`
	Children    []WorkItemRow `json:"children"`
}

type TargetDetail struct {
	ID     string        `json:"id"`
	Label  string        `json:"label"`
	Items  []WorkItemRow `json:"items"`
	Counts WorkItems     `json:"counts"`
}

func isDoneEntry(e Entry) bool {
	if e.Type == "pr" {
		return prDoneStatuses[e.Status]
	}
	return e.Status == statusDone || e.Status == statusCancelled
}

func workItemRows(entries []Entry) []WorkItemRow {
	rows := make([]WorkItemRow, 0, len(entries))
	for _, e := range entries {
		rows = append(rows, WorkItemRow{
			ID:          e.ID,
			Type:        e.Type,
			Status:      e.Status,
			Description: e.Description,
			Priority:    e.Priority,
			IsDone:      isDoneEntry(e),
			Children:    workItemRows(e.Entries),
		})
	}
	return rows
}

func BuildTargetDetail(p *Project, id string) *TargetDetail {
	for _, ms := range p.Milestones {
		if ms.ID != id {
			continue
		}
		total, done := countTaskStatus(ms.Entries)
		open := total - done
		if open < 0 {
			open = 0
		}
		items := workItemRows(ms.Entries)
		sort.SliceStable(items, func(i, j int) bool {
			return !items[i].IsDone && items[j].IsDone
		})
		return &TargetDetail{
			ID:     ms.ID,
			Label:  targetLabel(ms),
			Items:  items,
			Counts: WorkItems{Total: total, Done: done, Open: open},
		}
	}
	return nil
}
