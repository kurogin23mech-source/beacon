//go:build !windows

package main

import (
	"os"
	"os/exec"
	"strings"
	"sync"
	"syscall"
	"time"
)

func processRunning(name string) bool {
	procMu.Lock()
	defer procMu.Unlock()
	if procCache == nil || time.Since(procCached) >= 5*time.Second {
		procCache = map[string]bool{}
		raw, err := exec.Command("ps", "-A", "-o", "comm=").Output()
		if err == nil {
			for _, line := range strings.Split(string(raw), "\n") {
				base := strings.ToLower(strings.TrimSpace(line))
				if i := strings.LastIndex(base, "/"); i >= 0 {
					base = base[i+1:]
				}
				if base != "" {
					procCache[base] = true
				}
			}
		}
		procCached = time.Now()
	}
	return procCache[strings.ToLower(name)]
}

var (
	procMu     sync.Mutex
	procCache  map[string]bool
	procCached time.Time
)

func processAlive(pid int) bool {
	if pid <= 0 {
		return false
	}
	p, err := os.FindProcess(pid)
	if err != nil {
		return false
	}
	return p.Signal(syscall.Signal(0)) == nil
}

func boardProcessPIDs(selfPID int) []int {
	raw, err := exec.Command("ps", "-A", "-o", "pid=,comm=").Output()
	if err != nil {
		return nil
	}
	return parseBoardPIDs(string(raw), selfPID)
}
