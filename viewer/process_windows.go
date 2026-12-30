//go:build windows

package main

import (
	"os/exec"
	"strconv"
	"strings"
	"sync"
	"time"
)

func processRunning(name string) bool {
	names := runningProcessNames()
	return names[strings.ToLower(name)]
}

var (
	procMu     sync.Mutex
	procCache  map[string]bool
	procCached time.Time
)

func runningProcessNames() map[string]bool {
	procMu.Lock()
	defer procMu.Unlock()
	if procCache != nil && time.Since(procCached) < 5*time.Second {
		return procCache
	}
	out := map[string]bool{}
	raw, err := exec.Command("tasklist", "/fo", "csv", "/nh").Output()
	if err == nil {
		for _, line := range strings.Split(string(raw), "\n") {
			line = strings.TrimSpace(line)
			if !strings.HasPrefix(line, `"`) {
				continue
			}
			name := strings.Trim(strings.SplitN(line, `","`, 2)[0], `"`)
			name = strings.TrimSuffix(strings.ToLower(name), ".exe")
			out[name] = true
		}
	}
	procCache = out
	procCached = time.Now()
	return out
}

func processAlive(pid int) bool {
	if pid <= 0 {
		return false
	}
	alivePidsMu.Lock()
	defer alivePidsMu.Unlock()
	if alivePids == nil || time.Since(alivePidsAt) >= 5*time.Second {
		alivePids = map[int]bool{}
		raw, err := exec.Command("tasklist", "/fo", "csv", "/nh").Output()
		if err == nil {
			for _, line := range strings.Split(string(raw), "\n") {
				parts := strings.Split(strings.TrimSpace(line), `","`)
				if len(parts) < 2 {
					continue
				}
				if n, err := strconv.Atoi(strings.Trim(parts[1], `"`)); err == nil {
					alivePids[n] = true
				}
			}
		}
		alivePidsAt = time.Now()
	}
	return alivePids[pid]
}

var (
	alivePidsMu sync.Mutex
	alivePids   map[int]bool
	alivePidsAt time.Time
)

func boardProcessPIDs(selfPID int) []int {
	raw, err := exec.Command("tasklist", "/fo", "csv", "/nh").Output()
	if err != nil {
		return nil
	}
	var b strings.Builder
	for _, line := range strings.Split(raw2s(raw), "\n") {
		cols := splitCSV2(strings.TrimSpace(line))
		if len(cols) < 2 {
			continue
		}
		b.WriteString(cols[1] + " " + cols[0] + "\n")
	}
	return parseBoardPIDs(b.String(), selfPID)
}

func raw2s(raw []byte) string { return string(raw) }

func splitCSV2(line string) []string {
	var out []string
	for _, part := range strings.Split(line, `","`) {
		out = append(out, strings.Trim(part, `"`))
		if len(out) == 2 {
			break
		}
	}
	return out
}
