package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
)

const DefaultAPI = "https://beacon-ai.dev"

type Credentials struct {
	Email       string `json:"email"`
	Token       string `json:"token"`
	TokenExpiry int64  `json:"token_expiry"`
	TokenType   string `json:"token_type"`
	WebAuth     bool   `json:"web_auth"`
}

func (c *Credentials) Expired(now time.Time) bool {
	if c.TokenExpiry == 0 {
		return false
	}
	return now.Add(60*time.Second).Unix() > c.TokenExpiry
}

func CredentialsPath() string {
	home, err := os.UserHomeDir()
	if err != nil {
		return ""
	}
	return filepath.Join(home, ".beacon", "profiles", "default", "credentials.json")
}

func LoadCredentials() *Credentials {
	path := CredentialsPath()
	if path == "" {
		return nil
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil
	}
	var c Credentials
	if err := json.Unmarshal(raw, &c); err != nil || c.Token == "" {
		return nil
	}
	return &c
}

func SaveCredentials(c *Credentials) error {
	path := CredentialsPath()
	if path == "" {
		return errors.New("保存先を決められませんでした")
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return err
	}
	raw, err := json.MarshalIndent(c, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(path, raw, 0o600)
}

type LoginStart struct {
	Code      string `json:"code"`
	URL       string `json:"url"`
	ExpiresIn int    `json:"expires_in"`
}

func StartLogin(api string) (*LoginStart, error) {
	resp, err := http.Post(strings.TrimRight(api, "/")+"/api/auth/cli-start",
		"application/json", nil)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("ログインを始められませんでした (応答 %d)", resp.StatusCode)
	}
	var out LoginStart
	if err := json.NewDecoder(resp.Body).Decode(&out); err != nil {
		return nil, err
	}
	return &out, nil
}

func PollLogin(api, code string) (*Credentials, error) {
	url := fmt.Sprintf("%s/api/auth/cli-poll?code=%s",
		strings.TrimRight(api, "/"), code)
	resp, err := http.Get(url)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()

	switch resp.StatusCode {
	case http.StatusOK:
	case http.StatusNotFound:
		return nil, errors.New("合図の符号が見つかりません。もう一度やり直してください")
	case http.StatusGone:
		return nil, errors.New("合図の符号の有効期限が切れました。もう一度やり直してください")
	default:
		return nil, fmt.Errorf("確認できませんでした (応答 %d)", resp.StatusCode)
	}

	var body struct {
		Status      string `json:"status"`
		Email       string `json:"email"`
		IDToken     string `json:"id_token"`
		TokenExpiry int64  `json:"token_expiry"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&body); err != nil {
		return nil, err
	}
	if body.Status != "approved" {
		return nil, nil
	}
	return &Credentials{
		Email:       body.Email,
		Token:       body.IDToken,
		TokenExpiry: body.TokenExpiry,
		TokenType:   "beacon_cli",
		WebAuth:     true,
	}, nil
}

type CloudSource struct {
	API       string
	Token     string
	ProjectID string
}

func (c *CloudSource) get(path string, out any) error {
	req, err := http.NewRequest("GET", strings.TrimRight(c.API, "/")+path, nil)
	if err != nil {
		return err
	}
	req.Header.Set("Authorization", "Bearer "+c.Token)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusUnauthorized {
		return errUnauthorized
	}
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("%s を読めませんでした (応答 %d)", path, resp.StatusCode)
	}
	return json.NewDecoder(resp.Body).Decode(out)
}

var errUnauthorized = errors.New("認証が通りませんでした。ログインし直してください")

type CloudProject struct {
	ID   string `json:"id"`
	Name string `json:"name"`
	Role string `json:"role"`
}

func (c *CloudSource) ListProjects() ([]CloudProject, error) {
	var out []CloudProject
	if err := c.get("/api/me/projects", &out); err != nil {
		return nil, err
	}
	return out, nil
}

func (c *CloudSource) Load() (*Project, error) {
	var p Project
	if err := c.get("/api/projects/"+c.ProjectID, &p); err != nil {
		return nil, err
	}
	return &p, nil
}

type RosterScope int

const (
	ScopeCurrentProject RosterScope = iota
	ScopeAllProjects
)

func (c *CloudSource) SessionsForCurrentProject() ([]SessionRow, error) {
	return c.sessions(ScopeCurrentProject)
}

func (c *CloudSource) SessionsAllProjects() ([]SessionRow, error) {
	return c.sessions(ScopeAllProjects)
}

type rosterSessionDTO struct {
	SessionID   string `json:"session_id"`
	Cwd         string `json:"cwd"`
	ProjectID   string `json:"project_id"`
	Live        bool   `json:"live"`
	LastActive  string `json:"last_active"`
	State       string `json:"state"`
	StateOrigin string `json:"state_origin"`
	Actor       struct {
		Email   string `json:"email"`
		Machine string `json:"machine"`
	} `json:"actor"`
	Agent struct {
		Kind string `json:"kind"`
	} `json:"agent"`
	Git struct {
		Branch      string `json:"branch"`
		HeadSubject string `json:"head_subject"`
	} `json:"git"`
	Focus struct {
		Milestone struct {
			ID    string `json:"id"`
			Title string `json:"title"`
		} `json:"milestone"`
	} `json:"focus"`
	WorkingTarget *struct {
		Target struct {
			ID    string `json:"id"`
			Label string `json:"label"`
		} `json:"target"`
		Source string `json:"source"`
	} `json:"working_target"`
	PollHealth struct {
		Healthy bool `json:"healthy"`
	} `json:"poll_health"`
	Activity     string `json:"activity"`
	ActivityKind string `json:"activity_kind"`
	ContextPct   *int   `json:"context_pct,omitempty"`
	Runtime      struct {
		Harness struct {
			Kind string `json:"kind"`
		} `json:"harness"`
	} `json:"runtime"`
}

func clampPct(p *int) *int {
	if p == nil {
		return nil
	}
	v := *p
	if v < 0 {
		v = 0
	} else if v > 100 {
		v = 100
	}
	return &v
}

func (c *CloudSource) sessions(scope RosterScope) ([]SessionRow, error) {
	var raw []rosterSessionDTO
	if err := c.get("/api/me/sessions?live=true", &raw); err != nil {
		return nil, err
	}
	rows := []SessionRow{}
	for _, s := range raw {
		if scope == ScopeCurrentProject && c.ProjectID != "" && s.ProjectID != c.ProjectID {
			continue
		}
		if !s.Live {
			continue
		}
		row := SessionRow{
			ID:          s.SessionID,
			Who:         s.Actor.Email,
			Machine:     s.Actor.Machine,
			Agent:       s.Agent.Kind,
			Cwd:         s.Cwd,
			ProjectID:   s.ProjectID,
			Live:        s.Live,
			Healthy:     s.PollHealth.Healthy,
			LastActive:  s.LastActive,
			Branch:      s.Git.Branch,
			HeadSubject: s.Git.HeadSubject,
			State:       s.State,
			StateOrigin: s.StateOrigin,
		}

		if wt := s.WorkingTarget; wt != nil && wt.Target.ID != "" {
			row.Target = wt.Target.ID
			row.TargetLabel = wt.Target.Label
			row.TargetSource = wt.Source
		}
		row.ProjectFocus = s.Focus.Milestone.ID
		row.Activity = s.Activity
		row.ActivityKind = s.ActivityKind
		row.ContextPct = clampPct(s.ContextPct)
		row.Harness = s.Runtime.Harness.Kind
		rows = append(rows, row)
	}
	return rows, nil
}

func (c *CloudSource) Documents() ([]DocumentRow, error) {
	var raw []struct {
		DocID     string `json:"doc_id"`
		ID        string `json:"id"`
		Title     string `json:"title"`
		Scope     string `json:"scope"`
		UpdatedAt string `json:"updated_at"`
		Milestone string `json:"milestone"`
		Target    string `json:"target"`
	}
	if err := c.get("/api/projects/"+c.ProjectID+"/documents", &raw); err != nil {
		return nil, err
	}
	rows := []DocumentRow{}
	for _, d := range raw {
		id := d.DocID
		if id == "" {
			id = d.ID
		}
		target := d.Target
		if target == "" {
			target = d.Milestone
		}
		rows = append(rows, DocumentRow{
			ID: id, Title: d.Title, Scope: d.Scope,
			UpdatedAt: d.UpdatedAt, Target: target,
		})
	}
	return rows, nil
}
