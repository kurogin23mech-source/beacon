package main

import (
	"bufio"
	"encoding/json"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"testing"
	"time"
)

var _servingLine = regexp.MustCompile(`盤を開きました: (https?://\S+)`)

func _buildBinary(t *testing.T) string {
	t.Helper()
	out := filepath.Join(t.TempDir(), "beacon-view-test")
	cmd := exec.Command("go", "build", "-o", out, ".")
	cmd.Env = append(os.Environ(), "CGO_ENABLED=0")
	if raw, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("建てられない: %v\n%s", err, raw)
	}
	return out
}

func _project(t *testing.T) string {
	t.Helper()
	dir := t.TempDir()
	beacon := filepath.Join(dir, ".beacon")
	if err := os.MkdirAll(beacon, 0o755); err != nil {
		t.Fatalf("用意できない: %v", err)
	}
	body := `{"schema_version":1,"name":"e2e","milestones":[]}`
	if err := os.WriteFile(filepath.Join(beacon, "project.json"),
		[]byte(body), 0o644); err != nil {
		t.Fatalf("用意できない: %v", err)
	}
	return dir
}

type boardProc struct {
	URL string

	mu   sync.Mutex
	seen strings.Builder
}

func (b *boardProc) output() string {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.seen.String()
}

func (b *boardProc) waitFor(t *testing.T, substr string) {
	t.Helper()
	deadline := time.Now().Add(15 * time.Second)
	for time.Now().Before(deadline) {
		if strings.Contains(b.output(), substr) {
			return
		}
		time.Sleep(50 * time.Millisecond)
	}
	t.Fatalf("出力に %q が現れなかった。見えた出力:\n%s", substr, b.output())
}

func (b *boardProc) refuteAfterStartup(t *testing.T, anchor, substr string) {
	t.Helper()
	b.waitFor(t, anchor)
	if strings.Contains(b.output(), substr) {
		t.Fatalf("出力に %q があってはいけない。見えた出力:\n%s",
			substr, b.output())
	}
}

func _startBoard(t *testing.T, bin string, args ...string) *boardProc {
	t.Helper()
	cmd := exec.Command(bin, args...)
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatalf("出力を読めない: %v", err)
	}
	cmd.Stderr = os.Stderr
	if err := cmd.Start(); err != nil {
		t.Fatalf("起こせない: %v", err)
	}
	t.Cleanup(func() {
		_ = cmd.Process.Kill()
		_ = cmd.Wait()
	})

	b := &boardProc{}
	urlCh := make(chan string, 1)
	go func() {
		r := bufio.NewReader(stdout)
		for {
			line, err := r.ReadString('\n')
			if line != "" {
				b.mu.Lock()
				b.seen.WriteString(line)
				b.mu.Unlock()
				if m := _servingLine.FindStringSubmatch(line); m != nil {
					select {
					case urlCh <- m[1]:
					default:
					}
				}
			}
			if err != nil {
				return
			}
		}
	}()

	select {
	case url := <-urlCh:
		b.URL = url
		return b
	case <-time.After(20 * time.Second):
		t.Fatalf("盤が住所を名乗らなかった。出力:\n%s", b.output())
		return nil
	}
}

func TestBoardAnnouncesItsSeatEndToEnd(t *testing.T) {
	bin := _buildBinary(t)
	proj := _project(t)
	board := _startBoard(t, bin, "--path", proj, "--no-open",
		"--no-reuse", "--idle-timeout", "0")

	resp, err := http.Get(strings.TrimSuffix(board.URL, "/") + "/api/state")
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
	if state.ReuseKey == "" {
		t.Fatal("盤が席を名乗っていない (main の配線が切れている)")
	}
	if !sameBoardPath(state.ReuseKey, proj) {
		t.Fatalf("席が渡したプロジェクトと違う: got %q want %q",
			state.ReuseKey, proj)
	}
}

func TestLocalBoardAnnouncesThatItWillNotClose(t *testing.T) {
	bin := _buildBinary(t)
	proj := _project(t)
	board := _startBoard(t, bin, "--path", proj, "--no-open", "--no-reuse")
	board.waitFor(t, "無操作での終了: しません")
}

func TestExposedBoardAnnouncesThatItWillNotClose(t *testing.T) {
	bin := _buildBinary(t)
	proj := _project(t)
	board := _startBoard(t, bin, "--path", proj, "--no-open", "--no-reuse",
		"--host", "127.0.0.1", "--expose")
	board.waitFor(t, "無操作での終了: しません (既定)")
}
