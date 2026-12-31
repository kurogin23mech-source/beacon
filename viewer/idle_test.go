package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestShouldCloseOnlyPastTheThreshold(t *testing.T) {
	cases := []struct {
		name    string
		idle    time.Duration
		timeout time.Duration
		want    bool
	}{
		{"閾値より手前では畳まない", 9 * time.Minute, 10 * time.Minute, false},
		{"ちょうど閾値で畳む", 10 * time.Minute, 10 * time.Minute, true},
		{"閾値を超えたら畳む", 11 * time.Minute, 10 * time.Minute, true},
		{"0 は畳まない", 100 * time.Hour, 0, false},
		{"負でも畳まない", 100 * time.Hour, -1, false},
	}
	for _, c := range cases {
		if got := shouldClose(c.idle, c.timeout); got != c.want {
			t.Errorf("%s: shouldClose(%v, %v) = %v, want %v",
				c.name, c.idle, c.timeout, got, c.want)
		}
	}
}

func TestTouchResetsTheIdleClock(t *testing.T) {
	base := time.Unix(1000, 0)
	tr := newIdleTracker(base)
	if got := tr.idleFor(base.Add(30 * time.Second)); got != 30*time.Second {
		t.Fatalf("経過時間が合わない: %v", got)
	}
	tr.touch(base.Add(30 * time.Second))
	if got := tr.idleFor(base.Add(31 * time.Second)); got != time.Second {
		t.Fatalf("問い合わせで時計が戻っていない: %v", got)
	}
}

func TestEveryRequestCountsAsBeingWatched(t *testing.T) {
	base := time.Unix(1000, 0)
	now := base
	tr := newIdleTracker(base)
	inner := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	})
	h := wrapWithIdleTracking(inner, tr, func() time.Time { return now })

	for _, path := range []string{"/", "/api/board", "/api/state", "/nope"} {
		now = now.Add(time.Minute)
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, httptest.NewRequest("GET", path, nil))
		if got := tr.idleFor(now); got != 0 {
			t.Fatalf("%s を数えていない (経過 %v)", path, got)
		}
	}
}

func TestWatchIdleDoesNothingWhenDisabled(t *testing.T) {
	tr := newIdleTracker(time.Unix(0, 0))
	called := make(chan string, 1)
	watchIdle(tr, 0, time.Millisecond, func() time.Time { return time.Unix(1<<30, 0) },
		func(reason string) { called <- reason })
	select {
	case reason := <-called:
		t.Fatalf("畳まない設定なのに畳もうとした: %s", reason)
	case <-time.After(50 * time.Millisecond):
	}
}

func TestWatchIdleClosesWithAReason(t *testing.T) {
	tr := newIdleTracker(time.Unix(0, 0))
	got := make(chan string, 1)
	watchIdle(tr, time.Minute, time.Millisecond,
		func() time.Time { return time.Unix(3600, 0) },
		func(reason string) { got <- reason })
	select {
	case reason := <-got:
		if reason == "" {
			t.Fatal("理由が空")
		}
		if !strings.Contains(reason, "beacon view") {
			t.Fatalf("また見る方法が書かれていない: %s", reason)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("閾値を超えても畳まなかった")
	}
}

func TestNoBoardSelfClosesByDefault(t *testing.T) {
	if got := idleTimeoutFor(0, false); got != 0 {
		t.Errorf("既定が畳む側になっている: %v "+
			"(畳むのは --idle-timeout を明示したときだけ)", got)
	}
	if defaultIdleTimeout != 0 {
		t.Errorf("既定の定数が 0 でない: %v", defaultIdleTimeout)
	}
}

func TestAnExplicitTimeoutIsRespected(t *testing.T) {
	if got := idleTimeoutFor(90*time.Second, true); got != 90*time.Second {
		t.Errorf("指定値が尊重されていない: %v", got)
	}
	if got := idleTimeoutFor(0, true); got != 0 {
		t.Errorf("0 の明示が尊重されていない: %v", got)
	}
}

func TestTheCloseMessageDoesNotAskARemoteViewerToRunACommand(t *testing.T) {
	got := make(chan string, 1)
	tr := newIdleTracker(time.Unix(0, 0))
	watchIdle(tr, time.Minute, time.Millisecond,
		func() time.Time { return time.Unix(3600, 0) },
		func(reason string) { got <- reason })
	select {
	case reason := <-got:
		if !strings.Contains(reason, "この機械で") {
			t.Fatalf("どこで実行するのかが書かれていない: %s", reason)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("畳まなかった")
	}
}

func TestIdleAnnouncementAlwaysSaysSomething(t *testing.T) {
	cases := []struct {
		name      string
		effective time.Duration
		requested bool
		want      string
	}{
		{"30 分を明示", 30 * time.Minute, true,
			"  無操作での終了: 30m0s 誰も見に来なければ畳みます"},
		{"既定 (畳まない)", 0, false, "  無操作での終了: しません (既定)"},
		{"0 を明示", 0, true, "  無操作での終了: しません (指定により)"},
		{"負を明示", -5 * time.Minute, true,
			"  無操作での終了: しません (指定により)"},
		{"指定された値", 2 * time.Hour, true,
			"  無操作での終了: 2h0m0s 誰も見に来なければ畳みます"},
	}
	for _, c := range cases {
		got := idleAnnouncement(c.effective, c.requested)
		if got == "" {
			t.Errorf("%s: 何も名乗らなかった", c.name)
			continue
		}
		if got != c.want {
			t.Errorf("%s: %q, want %q", c.name, got, c.want)
		}
		if !strings.Contains(got, "無操作での終了") {
			t.Errorf("%s: 見出しが無い: %q", c.name, got)
		}
	}
}
