package main

import (
	"fmt"
	"net/http"
	"os"
	"sync"
	"time"
)

const defaultIdleTimeout = 0

func idleTimeoutFor(requested time.Duration, wasRequested bool) time.Duration {
	if wasRequested {
		return requested
	}
	return defaultIdleTimeout
}

type idleTracker struct {
	mu   sync.Mutex
	last time.Time
}

func newIdleTracker(now time.Time) *idleTracker {
	return &idleTracker{last: now}
}

func (t *idleTracker) touch(now time.Time) {
	t.mu.Lock()
	t.last = now
	t.mu.Unlock()
}

func (t *idleTracker) idleFor(now time.Time) time.Duration {
	t.mu.Lock()
	defer t.mu.Unlock()
	return now.Sub(t.last)
}

func wrapWithIdleTracking(h http.Handler, t *idleTracker, now func() time.Time) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		t.touch(now())
		h.ServeHTTP(w, r)
	})
}

func shouldClose(idle, timeout time.Duration) bool {
	if timeout <= 0 {
		return false
	}
	return idle >= timeout
}

func watchIdle(t *idleTracker, timeout, check time.Duration, now func() time.Time,
	stop func(string)) {
	if timeout <= 0 {
		return
	}
	go func() {
		for {
			time.Sleep(check)
			if idle := t.idleFor(now()); shouldClose(idle, timeout) {
				stop(fmt.Sprintf(
					"%s のあいだ誰も見ていないので盤を畳みます "+
						"(開き直すには、この機械で beacon view を実行してください)",
					timeout))
				return
			}
		}
	}()
}

func idleAnnouncement(effective time.Duration, wasRequested bool) string {
	if effective > 0 {
		return fmt.Sprintf("  無操作での終了: %s 誰も見に来なければ畳みます", effective)
	}
	if wasRequested {
		return "  無操作での終了: しません (指定により)"
	}
	return "  無操作での終了: しません (既定)"
}

func exitIdle(reason string) {
	fmt.Fprintln(os.Stderr, reason)
	os.Exit(0)
}

func reportOrphanBoards(selfPID int) {
	running := boardProcessPIDs(selfPID)
	if len(running) == 0 {
		return
	}
	tracked := trackedBoardPIDs(os.TempDir(), liveBoardURL)
	var orphans []int
	others := 0
	for _, pid := range running {
		if _, ok := tracked[pid]; ok {
			others++
			continue
		}
		orphans = append(orphans, pid)
	}
	if others > 0 {
		fmt.Fprintf(os.Stderr,
			"ℹ 他のプロジェクトの盤が %d 件開いています (控えに載っているので"+
				"そのプロジェクトからは再利用されます)\n", others)
	}
	if len(orphans) == 0 {
		return
	}
	fmt.Fprintf(os.Stderr,
		"注意: どの控えにも載っていない beacon-view が %d 件あります: %v\n",
		len(orphans), orphans)
	fmt.Fprintln(os.Stderr,
		"  控えの仕組みが入る前に立った盤と思われます。要らなければ終了して"+
			"ください (例: kill "+pidList(orphans)+")")
}

func pidList(pids []int) string {
	out := ""
	for i, p := range pids {
		if i > 0 {
			out += " "
		}
		out += fmt.Sprint(p)
	}
	return out
}
