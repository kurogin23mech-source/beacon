package main

import (
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"time"
)

//go:embed page.html
var pageHTML []byte

const defaultPort = 7377

const loopbackHost = "127.0.0.1"

func isLoopback(host string) bool {
	switch host {
	case "127.0.0.1", "::1", "localhost":
		return true
	}
	return false
}

type Server struct {
	src      *LocalSource
	cloud    *CloudSource
	login    *LoginStart
	ln       net.Listener
	URL      string
	Host     string
	startDir string
	expose   bool

	probes     *harnessProbeCache
	probesOnce sync.Once

	reuseKey string
}

func (s *Server) ReuseKey() string { return s.reuseKey }

func (s *Server) jumpAvailable() bool {
	return jumpSupported(runtime.GOOS, s.Host, s.expose)
}

func (s *Server) hasSource() bool { return s.src != nil || s.cloud != nil }

func (s *Server) beaconDir() string {
	if s.src == nil {
		return ""
	}
	return s.src.BeaconDir
}

func (s *Server) probeCache() *harnessProbeCache {
	s.probesOnce.Do(func() {
		s.probes = newHarnessProbeCache(nil)
	})
	return s.probes
}

func NewServer(src *LocalSource, host string, port int, expose bool,
	reuseKey string) (*Server, error) {
	if host == "" {
		host = loopbackHost
	}
	if !isLoopback(host) && !expose {
		return nil, fmt.Errorf(
			"%s に開くと、その口に届く全員が盤を読めます (このビューワーは認証を持ちません)。"+
				"意図した設置なら --expose を付けてください。"+
				"社外に出す場合は認証を持つ前段の後ろに置いてください", host)
	}
	ln, err := listen(host, port)
	if err != nil {
		return nil, err
	}
	cwd, _ := os.Getwd()
	s := &Server{src: src, ln: ln, Host: host, startDir: cwd, expose: expose,
		reuseKey: reuseKey}
	s.URL = fmt.Sprintf("http://%s/", ln.Addr().String())
	if isLoopback(host) {
		_, portStr, _ := net.SplitHostPort(ln.Addr().String())
		s.URL = fmt.Sprintf("http://%s:%s/", host, portStr)
	}
	return s, nil
}

func listen(host string, port int) (net.Listener, error) {
	if port > 0 {
		ln, err := net.Listen("tcp", fmt.Sprintf("%s:%d", host, port))
		if err == nil {
			return ln, nil
		}
	}
	return net.Listen("tcp", net.JoinHostPort(host, "0"))
}

func (s *Server) Port() int {
	return s.ln.Addr().(*net.TCPAddr).Port
}

func (s *Server) handler() http.Handler {
	mux := http.NewServeMux()

	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/" && r.URL.Path != "/index.html" {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Write(pageHTML)
	})

	mux.HandleFunc("/api/state", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, map[string]any{
			"has_project":      s.src != nil,
			"path":             s.beaconDir(),
			"cwd":              s.startDir,
			"reuse_key":        s.reuseKey,
			"cloud_available":  true,
			"cloud_signed_in":  cloudEmail(),
			"picker_available": isLoopback(s.Host),
		})
	})

	mux.HandleFunc("/api/pick-folder", func(w http.ResponseWriter, r *http.Request) {
		if !isLoopback(s.Host) {
			w.WriteHeader(http.StatusForbidden)
			json.NewEncoder(w).Encode(map[string]string{
				"error": "この盤はサーバで動いているため、ダイアログはお使いの機械に出せません",
			})
			return
		}
		path, err := PickFolder(s.beaconDir())
		if err != nil {
			writeJSONError(w, err)
			return
		}
		writeJSON(w, map[string]string{"path": path})
	})

	mux.HandleFunc("/api/open", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			http.Error(w, "POST してください", http.StatusMethodNotAllowed)
			return
		}
		var body struct {
			Path string `json:"path"`
		}
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			writeJSONError(w, err)
			return
		}
		absPath, err := resolveOpenTarget(body.Path)
		if err != nil {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.WriteHeader(http.StatusBadRequest)
			json.NewEncoder(w).Encode(map[string]string{"error": err.Error()})
			return
		}
		src, err := OpenLocal(absPath)
		if err != nil {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.WriteHeader(http.StatusBadRequest)
			json.NewEncoder(w).Encode(map[string]string{"error": err.Error()})
			return
		}
		if _, err := src.Load(); err != nil {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.WriteHeader(http.StatusBadRequest)
			json.NewEncoder(w).Encode(map[string]string{"error": err.Error()})
			return
		}
		s.src = src
		s.cloud = nil
		writeJSON(w, map[string]any{"ok": true, "path": src.BeaconDir})
	})

	mux.HandleFunc("/api/cloud/login-start", func(w http.ResponseWriter, r *http.Request) {
		start, err := StartLogin(DefaultAPI)
		if err != nil {
			writeJSONError(w, err)
			return
		}
		s.login = start
		if isLoopback(s.Host) {
			OpenBrowser(start.URL)
		}
		writeJSON(w, start)
	})

	mux.HandleFunc("/api/cloud/login-poll", func(w http.ResponseWriter, r *http.Request) {
		if s.login == nil {
			writeJSONError(w, errors.New("ログインが始まっていません"))
			return
		}
		creds, err := PollLogin(DefaultAPI, s.login.Code)
		if err != nil {
			writeJSONError(w, err)
			return
		}
		if creds == nil {
			writeJSON(w, map[string]string{"status": "pending"})
			return
		}
		if err := SaveCredentials(creds); err != nil {
			writeJSONError(w, err)
			return
		}
		s.login = nil
		writeJSON(w, map[string]string{"status": "approved", "email": creds.Email})
	})

	mux.HandleFunc("/api/cloud/projects", func(w http.ResponseWriter, r *http.Request) {
		creds := LoadCredentials()
		if creds == nil || creds.Expired(time.Now()) {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.WriteHeader(http.StatusUnauthorized)
			json.NewEncoder(w).Encode(map[string]string{
				"error": "ログインしていません",
			})
			return
		}
		c := &CloudSource{API: DefaultAPI, Token: creds.Token}
		list, err := c.ListProjects()
		if err != nil {
			writeJSONError(w, err)
			return
		}
		writeJSON(w, list)
	})

	mux.HandleFunc("/api/cloud/open", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			http.Error(w, "POST してください", http.StatusMethodNotAllowed)
			return
		}
		var body struct {
			ProjectID string `json:"project_id"`
		}
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			writeJSONError(w, err)
			return
		}
		creds := LoadCredentials()
		if creds == nil || creds.Expired(time.Now()) {
			writeJSONError(w, errors.New("ログインしていません"))
			return
		}
		c := &CloudSource{
			API: DefaultAPI, Token: creds.Token, ProjectID: body.ProjectID}
		if _, err := c.Load(); err != nil {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.WriteHeader(http.StatusBadRequest)
			json.NewEncoder(w).Encode(map[string]string{"error": err.Error()})
			return
		}
		s.cloud = c
		s.src = nil
		writeJSON(w, map[string]any{"ok": true, "project_id": body.ProjectID})
	})

	mux.HandleFunc("/api/send", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			http.Error(w, "POST してください", http.StatusMethodNotAllowed)
			return
		}
		if !isLoopback(s.Host) {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.WriteHeader(http.StatusForbidden)
			json.NewEncoder(w).Encode(map[string]string{
				"error": "外に開いている盤からは送れません (この受け口は認証を持たないため)",
			})
			return
		}
		var body struct {
			SessionID string `json:"session_id"`
			ProjectID string `json:"project_id"`
			Text      string `json:"text"`
		}
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			writeJSONError(w, err)
			return
		}
		creds := LoadCredentials()
		if creds == nil || creds.Expired(time.Now()) {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.WriteHeader(http.StatusUnauthorized)
			json.NewEncoder(w).Encode(map[string]string{
				"error": "ログインしていません",
			})
			return
		}
		pid := body.ProjectID
		if pid == "" && s.cloud != nil {
			pid = s.cloud.ProjectID
		}
		if pid == "" && s.src != nil {
			pid = s.src.CloudProjectID()
		}
		if pid == "" {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.WriteHeader(http.StatusBadRequest)
			json.NewEncoder(w).Encode(map[string]string{
				"error": "どのプロジェクト宛か分かりません",
			})
			return
		}
		c := &CloudSource{API: DefaultAPI, Token: creds.Token, ProjectID: pid}

		sender := resolveSender()

		res, err := c.SendPrompt(body.SessionID, body.Text, sender)
		if err != nil {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.WriteHeader(http.StatusBadRequest)
			json.NewEncoder(w).Encode(map[string]string{"error": err.Error()})
			return
		}
		writeJSON(w, c.waitForReceipt(res.EventID))
	})

	mux.HandleFunc("/api/jump", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			writeJSONErrorCode(w, http.StatusMethodNotAllowed, "POST してください")
			return
		}
		if !s.jumpAvailable() {
			writeJSONErrorCode(w, http.StatusForbidden,
				"端末へ飛ぶのは自分の機械の中 (loopback) でのみ有効です "+
					"(外部公開中は無効)")
			return
		}
		var body struct {
			PID     int    `json:"pid"`
			Harness string `json:"harness"`
		}
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			writeJSONErrorCode(w, http.StatusBadRequest, err.Error())
			return
		}
		if err := jumpToTerminal(body.PID, body.Harness); err != nil {
			var jf *jumpFailure
			if errors.As(err, &jf) {
				writeJSONErrorCode(w, jf.Status, jf.Msg)
			} else {
				writeJSONErrorCode(w, http.StatusInternalServerError, err.Error())
			}
			return
		}
		writeJSON(w, map[string]bool{"ok": true})
	})

	mux.HandleFunc("/api/sessions", func(w http.ResponseWriter, r *http.Request) {
		var named []SessionRow
		rosterStatus := RosterNA
		if s.cloud != nil {
			rows, err := s.cloud.SessionsAllProjects()
			if err != nil {
				rosterStatus = RosterUnavailable
			} else {
				named, rosterStatus = rows, RosterOK
			}
		} else if s.src != nil {
			named, rosterStatus = s.rosterForLocal(ScopeAllProjects)
		}
		scope := r.URL.Query().Get("scope")
		if scope == "" {
			scope = ScopeSelf
		}
		if !KnownScope(scope) {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.WriteHeader(http.StatusBadRequest)
			json.NewEncoder(w).Encode(map[string]any{
				"error": fmt.Sprintf("不明な表示範囲 %q です。使える値: %s / %s / %s",
					scope, ScopeSelf, ScopeAttention, ScopeAll),
				"allowed": []string{ScopeSelf, ScopeAttention, ScopeAll},
			})
			return
		}

		view := AllSessions(24*time.Hour, time.Now(), named)
		total := len(view.Sessions)
		view.Sessions = FilterSessions(view.Sessions, SessionFilter{Scope: scope}, cloudEmail())
		view.Scope = scope
		view.Total = total
		view.Shown = len(view.Sessions)
		view.RosterStatus = rosterStatus
		resolveHarnessesCached(execProbeRunner, s.probeCache(), view.Sessions)
		applyJumpVerdicts(view.Sessions,
			jumpEnvBlocked(runtime.GOOS, s.Host, s.expose))
		writeJSON(w, view)
	})

	mux.HandleFunc("/api/board", func(w http.ResponseWriter, r *http.Request) {
		if !s.hasSource() {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.WriteHeader(http.StatusNotFound)
			json.NewEncoder(w).Encode(map[string]string{
				"error": "まだプロジェクトが選ばれていません",
			})
			return
		}
		board, err := s.buildBoard()
		if err != nil {
			writeJSONError(w, err)
			return
		}
		writeJSON(w, board)
	})

	mux.HandleFunc("/api/target/", func(w http.ResponseWriter, r *http.Request) {
		id := strings.TrimPrefix(r.URL.Path, "/api/target/")
		if id == "" || !s.hasSource() {
			http.NotFound(w, r)
			return
		}
		p, err := s.loadProject()
		if err != nil {
			writeJSONError(w, err)
			return
		}
		detail := BuildTargetDetail(p, id)
		if detail == nil {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.WriteHeader(http.StatusNotFound)
			json.NewEncoder(w).Encode(map[string]string{
				"error": fmt.Sprintf("%s という対象は見つかりません", id),
			})
			return
		}
		writeJSON(w, detail)
	})

	return mux
}

func (s *Server) loadProject() (*Project, error) {
	if s.cloud != nil {
		return s.cloud.Load()
	}
	return s.src.Load()
}

func (s *Server) buildBoard() (*Board, error) {
	p, err := s.loadProject()
	if err != nil {
		return nil, err
	}
	var board *Board
	if s.cloud != nil {
		sessions, _ := s.cloud.SessionsForCurrentProject()
		docs, _ := s.cloud.Documents()
		board = BuildBoard(p, SourceCloud, s.cloud.ProjectID, docs, sessions)
	} else {
		roster, _ := s.rosterForLocal(ScopeCurrentProject)
		board = BuildBoard(p, SourceLocal, "", localDocuments(s.src.BeaconDir),
			roster)
	}

	if root := s.localRoot(); root != "" {
		board.LocalSessions = LocalSessions(root, 24*time.Hour, time.Now())
	}
	return board, nil
}

func (s *Server) rosterForLocal(scope RosterScope) ([]SessionRow, string) {
	pid := s.src.CloudProjectID()
	if pid == "" {
		return nil, RosterNA
	}
	creds := LoadCredentials()
	if creds == nil || creds.Expired(time.Now()) {
		return nil, RosterUnavailable
	}
	src := &CloudSource{API: DefaultAPI, Token: creds.Token, ProjectID: pid}
	var rows []SessionRow
	var err error
	if scope == ScopeAllProjects {
		rows, err = src.SessionsAllProjects()
	} else {
		rows, err = src.SessionsForCurrentProject()
	}
	if err != nil {
		return nil, RosterUnavailable
	}
	return rows, RosterOK
}

func (s *Server) localRoot() string {
	if s.src != nil {
		return filepath.Dir(s.src.BeaconDir)
	}
	return s.startDir
}

func cloudEmail() string {
	if c := LoadCredentials(); c != nil && !c.Expired(time.Now()) {
		return c.Email
	}
	return ""
}

func writeJSON(w http.ResponseWriter, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	enc := json.NewEncoder(w)
	enc.SetEscapeHTML(false)
	enc.Encode(v)
}

func writeJSONError(w http.ResponseWriter, err error) {
	writeJSONErrorCode(w, http.StatusInternalServerError, err.Error())
}

func writeJSONErrorCode(w http.ResponseWriter, status int, msg string) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	enc := json.NewEncoder(w)
	enc.SetEscapeHTML(false)
	enc.Encode(map[string]string{"error": msg})
}

func (s *Server) Serve() error {
	return http.Serve(s.ln, s.handler())
}

func (s *Server) ServeWithIdleTimeout(timeout time.Duration) error {
	if timeout <= 0 {
		return s.Serve()
	}
	tracker := newIdleTracker(time.Now())
	check := timeout / 10
	if check < 5*time.Second {
		check = 5 * time.Second
	}
	watchIdle(tracker, timeout, check, time.Now, exitIdle)
	return http.Serve(s.ln, wrapWithIdleTracking(s.handler(), tracker, time.Now))
}

func (s *Server) Close() error { return s.ln.Close() }

func OpenBrowser(url string) {
	openWith(browserCommand(runtime.GOOS, url))
}

func browserCommand(goos, url string) *exec.Cmd {
	switch goos {
	case "windows":
		return exec.Command("rundll32", "url.dll,FileProtocolHandler", url)
	case "darwin":
		return exec.Command("open", url)
	default:
		return exec.Command("xdg-open", url)
	}
}

func openWith(cmd *exec.Cmd) <-chan struct{} {
	reaped := make(chan struct{})
	if err := cmd.Start(); err != nil {
		close(reaped)
		return reaped
	}
	go func() {
		_ = cmd.Wait()
		close(reaped)
	}()
	return reaped
}
