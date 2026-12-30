package main

import (
	"crypto/sha1"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

type boardRecord struct {
	Port      int    `json:"port"`
	PID       int    `json:"pid"`
	Host      string `json:"host"`
	Path      string `json:"path"`
	StartedAt string `json:"started_at"`
}

func resolvePath(p string) string {
	if p == "" {
		return ""
	}
	if abs, err := filepath.Abs(p); err == nil {
		p = abs
	}
	p = filepath.Clean(p)
	rest := ""
	cur := p
	for {
		if real, err := filepath.EvalSymlinks(cur); err == nil {
			return filepath.Clean(filepath.Join(real, rest))
		}
		parent := filepath.Dir(cur)
		if parent == cur {
			return p
		}
		rest = filepath.Join(filepath.Base(cur), rest)
		cur = parent
	}
}

func portfilePath(projectPath string) string {
	resolved := resolvePath(projectPath)
	sum := sha1.Sum([]byte(resolved))
	key := hex.EncodeToString(sum[:])[:12]
	return filepath.Join(os.TempDir(), "beacon-view-"+key+".json")
}

func readPortfile(path string) *boardRecord {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil
	}
	var rec boardRecord
	if err := json.Unmarshal(raw, &rec); err != nil {
		return nil
	}
	if rec.Port <= 0 {
		return nil
	}
	return &rec
}

func writePortfile(path string, rec boardRecord) error {
	raw, err := json.MarshalIndent(rec, "", " ")
	if err != nil {
		return err
	}
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, raw, 0o600); err != nil {
		return err
	}
	return os.Rename(tmp, path)
}

var probeTimeout = 1500 * time.Millisecond

func liveBoardURL(rec *boardRecord, wantPath string) string {
	if rec == nil {
		return ""
	}
	if rec.PID > 0 && !processAlive(rec.PID) {
		return ""
	}
	host := rec.Host
	if host == "" {
		host = loopbackHost
	}
	addr := net.JoinHostPort(host, strconv.Itoa(rec.Port))
	client := &http.Client{Timeout: probeTimeout}
	resp, err := client.Get("http://" + addr + "/api/state")
	if err != nil {
		return ""
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return ""
	}
	var state struct {
		Path     string `json:"path"`
		CWD      string `json:"cwd"`
		ReuseKey string `json:"reuse_key"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&state); err != nil {
		return ""
	}
	if state.ReuseKey != "" && !sameBoardPath(state.ReuseKey, wantPath) {
		return ""
	}
	if state.Path != "" && !sameBoardPath(state.Path, wantPath) {
		return ""
	}
	if state.ReuseKey == "" && state.Path == "" {
		return ""
	}
	return fmt.Sprintf("http://%s:%d/", host, rec.Port)
}

func sameBoardPath(got, want string) bool {
	if got == "" || want == "" {
		return false
	}
	g, w := resolvePath(got), resolvePath(want)
	if g == w {
		return true
	}
	if filepath.Base(g) == ".beacon" && filepath.Dir(g) == w {
		return true
	}
	if filepath.Base(w) == ".beacon" && filepath.Dir(w) == g {
		return true
	}
	return false
}

func parseBoardPIDs(psOutput string, selfPID int) []int {
	var out []int
	for _, line := range strings.Split(psOutput, "\n") {
		fields := strings.Fields(strings.TrimSpace(line))
		if len(fields) < 2 {
			continue
		}
		pid, err := strconv.Atoi(fields[0])
		if err != nil || pid == selfPID {
			continue
		}
		name := fields[len(fields)-1]
		if i := strings.LastIndexAny(name, `/\`); i >= 0 {
			name = name[i+1:]
		}
		if strings.HasPrefix(strings.ToLower(name), "beacon-view") {
			out = append(out, pid)
		}
	}
	return out
}

type reuseDecision struct {
	URL    string
	Reason string
}

func decideReuse(noReuse, portExplicit bool, reuseKey, portfile string,
	readRec func(string) *boardRecord, liveURL func(*boardRecord, string) string,
) reuseDecision {
	if noReuse {
		return reuseDecision{Reason: "--no-reuse が指定されました"}
	}
	if portExplicit {
		return reuseDecision{Reason: "--port が指定されました (そこに立てる意思表示)"}
	}
	url := liveURL(readRec(portfile), reuseKey)
	if url == "" {
		return reuseDecision{Reason: "使える盤が見つかりませんでした"}
	}
	return reuseDecision{URL: url}
}

func flagWasSet(visit func(func(*flag.Flag)), name string) bool {
	found := false
	visit(func(f *flag.Flag) {
		if f.Name == name {
			found = true
		}
	})
	return found
}

func shouldWritePortfile(existing *boardRecord, reuseKey string, selfPID int,
	liveURL func(*boardRecord, string) string) (bool, string) {
	if existing == nil {
		return true, ""
	}
	if existing.PID == selfPID {
		return true, ""
	}
	if liveURL(existing, reuseKey) == "" {
		return true, ""
	}
	return false, fmt.Sprintf(
		"このプロジェクトの盤は既に %d 番が配っているので、控えはそのままにします "+
			"(上書きすると、その盤が再利用から見えなくなります)", existing.PID)
}

func trackedBoardPIDs(dir string, liveURL func(*boardRecord, string) string) map[int]string {
	out := map[int]string{}
	entries, err := os.ReadDir(dir)
	if err != nil {
		return out
	}
	for _, e := range entries {
		name := e.Name()
		if !strings.HasPrefix(name, "beacon-view-") || !strings.HasSuffix(name, ".json") {
			continue
		}
		rec := readPortfile(filepath.Join(dir, name))
		if rec == nil || rec.PID <= 0 {
			continue
		}
		if liveURL(rec, rec.Path) != "" {
			out[rec.PID] = rec.Path
		}
	}
	return out
}
