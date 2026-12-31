package main

import (
	"context"
	"errors"
	"testing"
	"time"
)

func countingRunner(env map[int]string, calls *int) probeRunner {
	return func(_ context.Context, name string, args ...string) ([]byte, error) {
		*calls++
		pid := 0
		if len(args) > 0 {
			_, _ = fmtSscan(args[len(args)-1], &pid)
		}
		v, ok := env[pid]
		if !ok {
			return nil, errors.New("no such process")
		}
		if len(args) > 0 && args[0] == "-o" && len(args) > 1 && args[1] == "lstart=" {
			return []byte("Mon Nov  3 09:00:00 2026\n"), nil
		}
		return []byte("/bin/claude TERM_PROGRAM=" + v + "\n"), nil
	}
}

func fmtSscan(s string, out *int) (int, error) {
	n := 0
	for _, r := range s {
		if r < '0' || r > '9' {
			return 0, errors.New("not a number")
		}
		n = n*10 + int(r-'0')
	}
	*out = n
	return 1, nil
}

func TestProbeCacheAsksOnceWithinTTL(t *testing.T) {
	calls := 0
	run := countingRunner(map[int]string{10: "iTerm.app"}, &calls)
	now := time.Now()
	c := newHarnessProbeCache(func() time.Time { return now })

	for i := 0; i < 5; i++ {
		h, res := c.resolve(run, 10, "")
		if h != "terminal:iTerm.app" || res != probeOK {
			t.Fatalf("%d 回目で答えが変わった: %q %v", i+1, h, res)
		}
	}
	if calls > 6 {
		t.Errorf("ps を %d 回叩いた (寿命の内は導出 1 回のはず)", calls)
	}
}

func TestProbeCacheRefreshesAfterTTL(t *testing.T) {
	calls := 0
	run := countingRunner(map[int]string{10: "iTerm.app"}, &calls)
	now := time.Now()
	c := newHarnessProbeCache(func() time.Time { return now })

	c.resolve(run, 10, "")
	now = now.Add(harnessProbeTTL + time.Second)
	c.resolve(run, 10, "")
	if calls != 4 {
		t.Errorf("ps を %d 回叩いた (寿命を越えたら訊き直すはず = 導出 2 回)", calls)
	}
}

func TestProbeCacheRemembersFailuresToo(t *testing.T) {
	calls := 0
	run := countingRunner(map[int]string{}, &calls)
	now := time.Now()
	c := newHarnessProbeCache(func() time.Time { return now })

	for i := 0; i < 4; i++ {
		h, res := c.resolve(run, 77, "terminal")
		if res != probeUnreadable {
			t.Fatalf("%d 回目: 読めなかったはず (%v)", i+1, res)
		}
		if h != "terminal" {
			t.Fatalf("%d 回目: 名乗りのまま返すはず (%q)", i+1, h)
		}
	}
	if calls > 8 {
		t.Errorf("ps を %d 回叩いた (失敗も寿命の内は覚えるはず)", calls)
	}
}

func TestProbeCacheSkipsRowsThatDeclaredATerminal(t *testing.T) {
	calls := 0
	run := countingRunner(map[int]string{10: "iTerm.app"}, &calls)
	c := newHarnessProbeCache(nil)
	h, res := c.resolve(run, 10, "iterm2")
	if h != "iterm2" || res != probeOK {
		t.Errorf("名乗りを上書きした: %q %v", h, res)
	}
	if calls != 0 {
		t.Errorf("ps を %d 回叩いた (訊く必要が無い行のはず)", calls)
	}
}

func TestResolveHarnessesCachedKeepsTheSameSelection(t *testing.T) {
	calls := 0
	run := countingRunner(map[int]string{10: "iTerm.app", 20: "iTerm.app"}, &calls)
	c := newHarnessProbeCache(nil)
	rows := []SessionOverview{
		{PID: 10, Harness: ""},
		{PID: 10, Harness: ""},
		{PID: 30, Harness: "iterm2"},
		{PID: 40, Harness: "", Remote: true},
		{PID: 0, Harness: ""},
	}
	resolveHarnessesCached(run, c, rows)
	if rows[0].Harness != "terminal:iTerm.app" || rows[1].Harness != "terminal:iTerm.app" {
		t.Errorf("同じ pid の 2 行が埋まっていない: %q / %q", rows[0].Harness, rows[1].Harness)
	}
	if rows[3].Harness != "" || rows[4].Harness != "" {
		t.Errorf("別マシン / pid 無しを埋めた: %q / %q", rows[3].Harness, rows[4].Harness)
	}
	if calls > 4 {
		t.Errorf("ps を %d 回叩いた (同じ pid の導出は 1 回のはず)", calls)
	}
}

func TestProbeBoundsItselfWhateverRunnerIsPassed(t *testing.T) {
	if psProbeTimeout > 5*time.Second {
		t.Fatalf("上限が長すぎる (%v) — 5 秒ごとの一覧取得を塞ぐ", psProbeTimeout)
	}
	never := func(ctx context.Context, _ string, _ ...string) ([]byte, error) {
		<-ctx.Done()
		return nil, ctx.Err()
	}
	start := time.Now()
	v, res := termProgramForPIDWith(never, 123)
	elapsed := time.Since(start)

	if res != probeUnreadable || v != "" {
		t.Errorf("打ち切りが「読めなかった」に落ちていない: %q %v", v, res)
	}
	if elapsed < psProbeTimeout/2 {
		t.Errorf("%v で返った — 上限を待たずに失敗している (上限 %v)", elapsed, psProbeTimeout)
	}
	if elapsed > psProbeTimeout*3 {
		t.Errorf("%v 待った (上限 %v で諦めるはず)", elapsed, psProbeTimeout)
	}
}

func TestProbeCacheSweepsExpiredEntries(t *testing.T) {
	calls := 0
	run := countingRunner(map[int]string{10: "iTerm.app", 20: "iTerm.app"}, &calls)
	now := time.Now()
	c := newHarnessProbeCache(func() time.Time { return now })

	c.resolve(run, 10, "")
	if len(c.m) != 1 {
		t.Fatalf("1 件入っていない: %d", len(c.m))
	}
	now = now.Add(harnessProbeTTL + time.Second)
	c.resolve(run, 20, "")
	if len(c.m) != 1 {
		t.Errorf("期限切れが残っている (%d 件)。掃除が効いていない", len(c.m))
	}
	found := false
	for k := range c.m {
		if k.pid == 20 {
			found = true
		}
	}
	if !found {
		t.Error("いま訊いた pid が入っていない")
	}
}

func TestProbeCacheDistinguishesReusedPIDs(t *testing.T) {
	started := "Mon Nov  3 09:00:00 2026"
	term := "iTerm.app"
	run := func(_ context.Context, name string, args ...string) ([]byte, error) {
		if len(args) > 1 && args[1] == "lstart=" {
			return []byte(started + "\n"), nil
		}
		return []byte("/bin/claude TERM_PROGRAM=" + term + "\n"), nil
	}
	now := time.Now()
	c := newHarnessProbeCache(func() time.Time { return now })

	h, _ := c.resolve(run, 10, "")
	if h != "terminal:iTerm.app" {
		t.Fatalf("1 回目: %q", h)
	}

	started = "Mon Nov  3 09:00:30 2026"
	term = "Apple_Terminal"
	h, _ = c.resolve(run, 10, "")
	if h != "terminal:Apple_Terminal" {
		t.Errorf("pid 再利用後に古い答えを引いた: %q "+
			"(開始時刻を鍵に混ぜていないと、別プロセスの端末を狙う)", h)
	}
}

func TestProbeCacheFallsBackWhenStartTimeIsUnreadable(t *testing.T) {
	probes := 0
	run := func(_ context.Context, name string, args ...string) ([]byte, error) {
		if len(args) > 1 && args[1] == "lstart=" {
			return nil, errors.New("cannot read start time")
		}
		probes++
		return []byte("/bin/claude TERM_PROGRAM=iTerm.app\n"), nil
	}
	c := newHarnessProbeCache(nil)
	for i := 0; i < 3; i++ {
		if h, _ := c.resolve(run, 10, ""); h != "terminal:iTerm.app" {
			t.Fatalf("%d 回目: %q", i+1, h)
		}
	}
	if probes != 1 {
		t.Errorf("環境の問い合わせが %d 回 (開始時刻が読めなくてもキャッシュは効くはず)", probes)
	}
}
