package main

import (
	"context"
	"strconv"
	"strings"
	"sync"
	"time"
)

const harnessProbeTTL = 30 * time.Second

type harnessProbeKey struct {
	pid     int
	started string
}

type harnessProbeEntry struct {
	harness string
	result  probeResult
	at      time.Time
}

type harnessProbeCache struct {
	mu  sync.Mutex
	m   map[harnessProbeKey]harnessProbeEntry
	now func() time.Time
}

func newHarnessProbeCache(now func() time.Time) *harnessProbeCache {
	if now == nil {
		now = time.Now
	}
	return &harnessProbeCache{m: map[harnessProbeKey]harnessProbeEntry{}, now: now}
}

func processStartedWith(run probeRunner, pid int) string {
	if pid <= 0 {
		return ""
	}
	ctx, cancel := context.WithTimeout(context.Background(), psProbeTimeout)
	defer cancel()
	out, err := run(ctx, "ps", "-o", "lstart=", "-p", strconv.Itoa(pid))
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(out))
}

func (c *harnessProbeCache) resolve(run probeRunner, pid int, declared string) (string, probeResult) {
	if !unknownHarness(declared) {
		return declared, probeOK
	}
	if c == nil {
		return resolveHarnessWith(run, pid, declared)
	}
	now := c.now()
	key := harnessProbeKey{pid: pid, started: processStartedWith(run, pid)}
	c.mu.Lock()
	if e, ok := c.m[key]; ok && now.Sub(e.at) < harnessProbeTTL {
		c.mu.Unlock()
		if e.result == probeOK {
			return e.harness, probeOK
		}
		return declared, e.result
	}
	c.mu.Unlock()

	h, res := resolveHarnessWith(run, pid, declared)

	c.mu.Lock()
	c.m[key] = harnessProbeEntry{harness: h, result: res, at: now}
	for k, e := range c.m {
		if now.Sub(e.at) >= harnessProbeTTL {
			delete(c.m, k)
		}
	}
	c.mu.Unlock()
	return h, res
}

func resolveHarnessesCached(run probeRunner, c *harnessProbeCache, sessions []SessionOverview) {
	for i := range sessions {
		if sessions[i].Remote || sessions[i].PID <= 0 {
			continue
		}
		h, res := c.resolve(run, sessions[i].PID, sessions[i].Harness)
		sessions[i].Harness = h
		sessions[i].HarnessProbe = res.rowMark()
	}
}
