package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
)

func TestPortfilePathDiffersPerProject(t *testing.T) {
	a := portfilePath("/tmp/project-a")
	b := portfilePath("/tmp/project-b")
	if a == b {
		t.Fatalf("別のプロジェクトで同じ控えを使っている: %s", a)
	}
}

func TestPortfilePathIsStableAcrossSpellings(t *testing.T) {
	dir := t.TempDir()
	sub := filepath.Join(dir, "sub")
	if err := os.MkdirAll(sub, 0o755); err != nil {
		t.Fatalf("用意できない: %v", err)
	}
	plain := portfilePath(dir)
	for _, spelling := range []string{
		dir + string(filepath.Separator),
		filepath.Join(dir, "."),
		filepath.Join(sub, ".."),
	} {
		if got := portfilePath(spelling); got != plain {
			t.Errorf("同じ場所で控えが分かれた:\n  素=%s\n  %q=%s",
				plain, spelling, got)
		}
	}
}

func TestReadPortfileRejectsGarbage(t *testing.T) {
	dir := t.TempDir()
	if got := readPortfile(filepath.Join(dir, "nope.json")); got != nil {
		t.Fatalf("無い控えを読んでしまった: %+v", got)
	}
	broken := filepath.Join(dir, "broken.json")
	_ = os.WriteFile(broken, []byte("{not json"), 0o600)
	if got := readPortfile(broken); got != nil {
		t.Fatalf("壊れた控えを読んでしまった: %+v", got)
	}
	empty := filepath.Join(dir, "empty.json")
	_ = os.WriteFile(empty, []byte(`{"pid":1}`), 0o600)
	if got := readPortfile(empty); got != nil {
		t.Fatalf("口の無い控えを使えると判断した: %+v", got)
	}
}

func TestWriteThenReadPortfileRoundTrips(t *testing.T) {
	path := filepath.Join(t.TempDir(), "rec.json")
	want := boardRecord{Port: 7377, PID: os.Getpid(), Host: "127.0.0.1",
		Path: "/tmp/x", StartedAt: "2026-11-02T00:00:00Z"}
	if err := writePortfile(path, want); err != nil {
		t.Fatalf("置けなかった: %v", err)
	}
	got := readPortfile(path)
	if got == nil || got.Port != want.Port || got.Path != want.Path {
		t.Fatalf("読み戻せていない: %+v", got)
	}
}

func _boardServer(t *testing.T, servedPath string) (*httptest.Server, int, string) {
	return _boardServerWith(t, map[string]any{"path": servedPath})
}

func _boardServerWith(t *testing.T, state map[string]any) (*httptest.Server, int, string) {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(
		func(w http.ResponseWriter, r *http.Request) {
			if r.URL.Path != "/api/state" {
				http.NotFound(w, r)
				return
			}
			_ = json.NewEncoder(w).Encode(state)
		}))
	t.Cleanup(srv.Close)
	parts := strings.Split(strings.TrimPrefix(srv.URL, "http://"), ":")
	port, err := strconv.Atoi(parts[len(parts)-1])
	if err != nil {
		t.Fatalf("口を読めない: %s", srv.URL)
	}
	return srv, port, parts[0]
}

func TestLiveBoardURLAcceptsTheSameProject(t *testing.T) {
	dir := t.TempDir()
	_, port, host := _boardServer(t, filepath.Join(dir, ".beacon"))
	rec := &boardRecord{Port: port, PID: os.Getpid(), Host: host, Path: dir}
	if got := liveBoardURL(rec, dir); got == "" {
		t.Fatal("同じプロジェクトの生きた盤を使えないと判断した")
	}
}

func TestLiveBoardURLRejectsAnotherProject(t *testing.T) {
	other := t.TempDir()
	want := t.TempDir()
	_, port, host := _boardServer(t, filepath.Join(other, ".beacon"))
	rec := &boardRecord{Port: port, PID: os.Getpid(), Host: host, Path: want}
	if got := liveBoardURL(rec, want); got != "" {
		t.Fatalf("別プロジェクトの盤を自分の盤と見間違えた: %s", got)
	}
}

func TestLiveBoardURLRejectsADeadPID(t *testing.T) {
	_, port, host := _boardServer(t, "/whatever/.beacon")
	rec := &boardRecord{Port: port, PID: 1 << 30, Host: host, Path: "/whatever"}
	if got := liveBoardURL(rec, "/whatever"); got != "" {
		t.Fatalf("死んだ番号の控えを使うと判断した: %s", got)
	}
}

func TestLiveBoardURLRejectsASilentPort(t *testing.T) {
	rec := &boardRecord{Port: 1, PID: os.Getpid(), Host: "127.0.0.1", Path: "/x"}
	if got := liveBoardURL(rec, "/x"); got != "" {
		t.Fatalf("応えない口を使うと判断した: %s", got)
	}
}

func TestLiveBoardURLWithoutARecord(t *testing.T) {
	if got := liveBoardURL(nil, "/x"); got != "" {
		t.Fatalf("控えが無いのに使えると判断した: %s", got)
	}
}

func TestSameBoardPathMatchesBeaconDirAndItsParent(t *testing.T) {
	dir := t.TempDir()
	beacon := filepath.Join(dir, ".beacon")
	if !sameBoardPath(beacon, dir) {
		t.Fatal(".beacon とその親を別物と判断した")
	}
	if !sameBoardPath(dir, beacon) {
		t.Fatal("逆向きで別物と判断した")
	}
}

func TestSameBoardPathTreatsEmptyAsUnknown(t *testing.T) {
	if sameBoardPath("", "") {
		t.Fatal("どちらも不明なのに一致と判断した")
	}
	if sameBoardPath("/x", "") || sameBoardPath("", "/x") {
		t.Fatal("片方が不明なのに一致と判断した")
	}
}

func TestParseBoardPIDsExcludesSelf(t *testing.T) {
	ps := "100 /usr/bin/beacon-view-darwin-arm64\n" +
		"200 beacon-view\n" +
		"300 beacon-view.exe\n" +
		"400 some-other-process\n"
	got := parseBoardPIDs(ps, 200)
	want := []int{100, 300}
	if fmt.Sprint(got) != fmt.Sprint(want) {
		t.Fatalf("居残りの数え方が合わない: got=%v want=%v", got, want)
	}
}

func TestParseBoardPIDsIgnoresJunkLines(t *testing.T) {
	ps := "\n  PID COMM\nnotanumber beacon-view\n500 beacon-view\n"
	got := parseBoardPIDs(ps, 0)
	if fmt.Sprint(got) != fmt.Sprint([]int{500}) {
		t.Fatalf("見出しや壊れた行を数えた: %v", got)
	}
}

func TestResolvePathAgreesForExistingAndMissingSiblings(t *testing.T) {
	dir := t.TempDir()
	missing := filepath.Join(dir, "not-created-yet")
	if got, want := filepath.Dir(resolvePath(missing)), resolvePath(dir); got != want {
		t.Fatalf("実在する親と、実在しない子の親が食い違う:\n  子の親=%s\n  親=%s",
			got, want)
	}
}

func TestSameBoardPathMatchesWhenBeaconDirIsMissing(t *testing.T) {
	dir := t.TempDir()
	beacon := filepath.Join(dir, ".beacon")
	if !sameBoardPath(beacon, dir) {
		t.Fatal(".beacon が未作成だと親と別物と判断した")
	}
}

func TestResolvePathLeavesAWhollyMissingTreeAbsolute(t *testing.T) {
	got := resolvePath(filepath.Join(string(filepath.Separator),
		"no-such-root-xyz", "a", "b"))
	if !filepath.IsAbs(got) {
		t.Fatalf("絶対の道になっていない: %s", got)
	}
}

func _noRec(string) *boardRecord { return nil }

func TestDecideReuseHonoursNoReuse(t *testing.T) {
	called := false
	live := func(*boardRecord, string) string { called = true; return "http://x/" }
	got := decideReuse(true, false, "/p", "/pf", _noRec, live)
	if got.URL != "" {
		t.Fatalf("--no-reuse を無視して再利用した: %+v", got)
	}
	if called {
		t.Fatal("--no-reuse なのに盤を探しに行った (無駄な問い合わせ)")
	}
	if got.Reason == "" {
		t.Fatal("なぜ使わないのかを言っていない")
	}
}

func TestDecideReuseHonoursAnExplicitPort(t *testing.T) {
	live := func(*boardRecord, string) string { return "http://x/" }
	got := decideReuse(false, true, "/p", "/pf", _noRec, live)
	if got.URL != "" {
		t.Fatalf("--port 明示を無視して再利用した: %+v", got)
	}
	if !strings.Contains(got.Reason, "--port") {
		t.Fatalf("理由が --port を指していない: %s", got.Reason)
	}
}

func TestDecideReuseUsesALiveBoard(t *testing.T) {
	live := func(*boardRecord, string) string { return "http://127.0.0.1:7377/" }
	got := decideReuse(false, false, "/p", "/pf", _noRec, live)
	if got.URL != "http://127.0.0.1:7377/" {
		t.Fatalf("生きた盤を使わなかった: %+v", got)
	}
	if got.Reason != "" {
		t.Fatalf("使うのに理由が付いている: %s", got.Reason)
	}
}

func TestDecideReuseFallsThroughWhenNoBoardIsUsable(t *testing.T) {
	live := func(*boardRecord, string) string { return "" }
	got := decideReuse(false, false, "/p", "/pf", _noRec, live)
	if got.URL != "" {
		t.Fatalf("使えない盤を使うと判断した: %+v", got)
	}
	if got.Reason == "" {
		t.Fatal("なぜ使わないのかを言っていない")
	}
}

func TestDecideReusePassesTheProjectKeyThrough(t *testing.T) {
	var sawKey, sawPortfile string
	rec := func(p string) *boardRecord { sawPortfile = p; return &boardRecord{Port: 1} }
	live := func(_ *boardRecord, key string) string { sawKey = key; return "" }
	decideReuse(false, false, "/project", "/tmp/note.json", rec, live)
	if sawKey != "/project" {
		t.Fatalf("プロジェクトの道が渡っていない: %q", sawKey)
	}
	if sawPortfile != "/tmp/note.json" {
		t.Fatalf("控えの場所が渡っていない: %q", sawPortfile)
	}
}

func TestFlagWasSetSeesAnExplicitDefaultValue(t *testing.T) {
	fs := flag.NewFlagSet("t", flag.ContinueOnError)
	port := fs.Int("port", defaultPort, "")
	if err := fs.Parse([]string{"-port", strconv.Itoa(defaultPort)}); err != nil {
		t.Fatalf("parse できない: %v", err)
	}
	if *port != defaultPort {
		t.Fatalf("前提が崩れた: %d", *port)
	}
	if !flagWasSet(fs.Visit, "port") {
		t.Fatal("既定値と同じ値を明示したのに『渡されていない』と判断した")
	}
}

func TestFlagWasSetIsFalseWhenOmitted(t *testing.T) {
	fs := flag.NewFlagSet("t", flag.ContinueOnError)
	fs.Int("port", defaultPort, "")
	if err := fs.Parse([]string{}); err != nil {
		t.Fatalf("parse できない: %v", err)
	}
	if flagWasSet(fs.Visit, "port") {
		t.Fatal("渡していないのに『渡された』と判断した")
	}
}

func TestShouldNotClobberALiveBoardsRecord(t *testing.T) {
	existing := &boardRecord{Port: 19001, PID: 4242, Path: "/p"}
	live := func(*boardRecord, string) string { return "http://127.0.0.1:19001/" }
	ok, reason := shouldWritePortfile(existing, "/p", 9999, live)
	if ok {
		t.Fatal("生きた盤の控えを上書きすると判断した")
	}
	if reason == "" {
		t.Fatal("なぜ触らないのかを言っていない")
	}
	if !strings.Contains(reason, "4242") {
		t.Fatalf("どの盤が席を取っているか言っていない: %s", reason)
	}
}

func TestShouldWriteOverADeadRecord(t *testing.T) {
	existing := &boardRecord{Port: 19001, PID: 4242, Path: "/p"}
	dead := func(*boardRecord, string) string { return "" }
	if ok, _ := shouldWritePortfile(existing, "/p", 9999, dead); !ok {
		t.Fatal("死んだ控えを書き換えられないと判断した (席が空かない)")
	}
}

func TestShouldWriteOverOwnRecord(t *testing.T) {
	existing := &boardRecord{Port: 19001, PID: 777, Path: "/p"}
	live := func(*boardRecord, string) string { return "http://127.0.0.1:19001/" }
	if ok, _ := shouldWritePortfile(existing, "/p", 777, live); !ok {
		t.Fatal("自分の控えを更新できないと判断した")
	}
}

func TestShouldWriteWhenThereIsNoRecord(t *testing.T) {
	live := func(*boardRecord, string) string { return "http://x/" }
	if ok, _ := shouldWritePortfile(nil, "/p", 1, live); !ok {
		t.Fatal("控えが無いのに書けないと判断した")
	}
}

func TestTrackedBoardPIDsCollectsLiveRecordsOnly(t *testing.T) {
	dir := t.TempDir()
	write := func(name string, rec boardRecord) {
		if err := writePortfile(filepath.Join(dir, name), rec); err != nil {
			t.Fatalf("置けない: %v", err)
		}
	}
	write("beacon-view-aaa.json", boardRecord{Port: 1, PID: 101, Path: "/a"})
	write("beacon-view-bbb.json", boardRecord{Port: 2, PID: 202, Path: "/b"})
	write("unrelated.json", boardRecord{Port: 3, PID: 303, Path: "/c"})
	live := func(rec *boardRecord, _ string) string {
		if rec.PID == 101 {
			return "http://x/"
		}
		return ""
	}
	got := trackedBoardPIDs(dir, live)
	if _, ok := got[101]; !ok {
		t.Fatalf("生きた控えを拾えていない: %v", got)
	}
	if _, ok := got[202]; ok {
		t.Fatalf("死んだ控えを拾った: %v", got)
	}
	if _, ok := got[303]; ok {
		t.Fatalf("beacon-view- 以外の名前まで読んだ: %v", got)
	}
}

func TestTrackedBoardPIDsSurvivesAMissingDirectory(t *testing.T) {
	got := trackedBoardPIDs(filepath.Join(t.TempDir(), "nope"),
		func(*boardRecord, string) string { return "http://x/" })
	if len(got) != 0 {
		t.Fatalf("無いディレクトリで何か返した: %v", got)
	}
}

func TestLiveBoardURLUsesTheSeatNotTheDataSource(t *testing.T) {
	dir := t.TempDir()
	_, port, host := _boardServerWith(t, map[string]any{
		"path": "", "reuse_key": dir,
	})
	rec := &boardRecord{Port: port, PID: os.Getpid(), Host: host, Path: dir}
	if got := liveBoardURL(rec, dir); got == "" {
		t.Fatal("取得元を切り替えた盤を『別の席』と判断した")
	}
}

func TestLiveBoardURLStillRejectsAnotherSeat(t *testing.T) {
	mine := t.TempDir()
	other := t.TempDir()
	_, port, host := _boardServerWith(t, map[string]any{
		"path": "", "reuse_key": other,
	})
	rec := &boardRecord{Port: port, PID: os.Getpid(), Host: host, Path: mine}
	if got := liveBoardURL(rec, mine); got != "" {
		t.Fatalf("別の席の盤を自分の席と見間違えた: %s", got)
	}
}

func TestLiveBoardURLFallsBackToPathForOlderBoards(t *testing.T) {
	dir := t.TempDir()
	_, port, host := _boardServerWith(t, map[string]any{
		"path": filepath.Join(dir, ".beacon"),
	})
	rec := &boardRecord{Port: port, PID: os.Getpid(), Host: host, Path: dir}
	if got := liveBoardURL(rec, dir); got == "" {
		t.Fatal("席を名乗らない古い盤を再利用できないと判断した")
	}
}

func TestSeatIsReportedOverHTTPByTheRealServer(t *testing.T) {
	dir := t.TempDir()
	srv, err := NewServer(nil, loopbackHost, 0, false, dir)
	if err != nil {
		t.Fatalf("盤を立てられない: %v", err)
	}
	t.Cleanup(func() { _ = srv.Close() })

	ts := httptest.NewServer(srv.handler())
	t.Cleanup(ts.Close)
	resp, err := http.Get(ts.URL + "/api/state")
	if err != nil {
		t.Fatalf("/api/state を叩けない: %v", err)
	}
	defer resp.Body.Close()
	var state struct {
		ReuseKey string `json:"reuse_key"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&state); err != nil {
		t.Fatalf("応答を読めない: %v", err)
	}
	if state.ReuseKey != dir {
		t.Fatalf("席を名乗っていない: got %q want %q", state.ReuseKey, dir)
	}
}

func TestSeatCannotBeChangedAfterTheBoardIsUp(t *testing.T) {
	dir := t.TempDir()
	srv, err := NewServer(nil, loopbackHost, 0, false, dir)
	if err != nil {
		t.Fatalf("盤を立てられない: %v", err)
	}
	t.Cleanup(func() { _ = srv.Close() })
	if srv.ReuseKey() != dir {
		t.Fatalf("席が構築時の値と違う: %q", srv.ReuseKey())
	}
	srv.src = nil
	if srv.ReuseKey() != dir {
		t.Fatalf("取得元を外したら席が動いた: %q", srv.ReuseKey())
	}
}

func TestLiveBoardURLRefusesWhenTheSeatAndTheServedPathDisagree(t *testing.T) {
	projA := t.TempDir()
	projB := t.TempDir()
	_, port, host := _boardServerWith(t, map[string]any{
		"reuse_key": projA,
		"path":      filepath.Join(projB, ".beacon"),
	})
	rec := &boardRecord{Port: port, PID: os.Getpid(), Host: host, Path: projA}
	if got := liveBoardURL(rec, projA); got != "" {
		t.Fatalf("別プロジェクトを配っている盤を渡した: %s", got)
	}
}

func TestLiveBoardURLAcceptsWhenBothAgree(t *testing.T) {
	dir := t.TempDir()
	_, port, host := _boardServerWith(t, map[string]any{
		"reuse_key": dir,
		"path":      filepath.Join(dir, ".beacon"),
	})
	rec := &boardRecord{Port: port, PID: os.Getpid(), Host: host, Path: dir}
	if got := liveBoardURL(rec, dir); got == "" {
		t.Fatal("席と道が一致している盤を使わなかった")
	}
}

func TestLiveBoardURLRefusesABoardThatNamesNeither(t *testing.T) {
	dir := t.TempDir()
	_, port, host := _boardServerWith(t, map[string]any{})
	rec := &boardRecord{Port: port, PID: os.Getpid(), Host: host, Path: dir}
	if got := liveBoardURL(rec, dir); got != "" {
		t.Fatalf("何も名乗らない盤を使うと判断した: %s", got)
	}
}
