package main

import (
	"os"
	"path/filepath"
	"regexp"
	"strings"
)

func gitBranch(dir string) string {
	gitPath := filepath.Join(dir, ".git")
	info, err := os.Stat(gitPath)
	if err != nil {
		return ""
	}
	headPath := filepath.Join(gitPath, "HEAD")
	if !info.IsDir() {
		raw, err := os.ReadFile(gitPath)
		if err != nil {
			return ""
		}
		line := strings.TrimSpace(string(raw))
		target := strings.TrimSpace(strings.TrimPrefix(line, "gitdir:"))
		if target == "" || target == line {
			return ""
		}
		headPath = filepath.Join(target, "HEAD")
	}
	raw, err := os.ReadFile(headPath)
	if err != nil {
		return ""
	}
	head := strings.TrimSpace(string(raw))
	const prefix = "ref: refs/heads/"
	if !strings.HasPrefix(head, prefix) {
		return ""
	}
	return strings.TrimPrefix(head, prefix)
}

var branchTargetPattern = regexp.MustCompile(`(?i)\b(ms-\d+)`)

func targetFromBranch(branch string) string {
	m := branchTargetPattern.FindStringSubmatch(branch)
	if m == nil {
		return ""
	}
	return strings.ToLower(m[1])
}
