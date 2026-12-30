package main

import (
	"encoding/json"
	"testing"
	"time"
)

func TestRosterSessionDTOUnmarshalsContextPct(t *testing.T) {
	cases := []struct {
		name    string
		body    string
		wantNil bool
		wantVal int
	}{
		{"申告あり 57%", `{"session_id":"s1","context_pct":57}`, false, 57},
		{"0% は正当な値 (使いたて) — nil に化けない", `{"session_id":"s1","context_pct":0}`, false, 0},
		{"未申告はキー欠損 = nil", `{"session_id":"s1"}`, true, 0},
		{"明示 null も nil", `{"session_id":"s1","context_pct":null}`, true, 0},
	}
	for _, c := range cases {
		var dto rosterSessionDTO
		if err := json.Unmarshal([]byte(c.body), &dto); err != nil {
			t.Fatalf("%s: unmarshal 失敗: %v", c.name, err)
		}
		if c.wantNil {
			if dto.ContextPct != nil {
				t.Errorf("%s: nil を期待したが %d", c.name, *dto.ContextPct)
			}
			continue
		}
		if dto.ContextPct == nil {
			t.Fatalf("%s: non-nil を期待したが nil (JSON 名 context_pct → field の対応が壊れている)", c.name)
		}
		if *dto.ContextPct != c.wantVal {
			t.Errorf("%s: got %d, want %d", c.name, *dto.ContextPct, c.wantVal)
		}
	}
}

func TestRosterSessionDTOUnmarshalsActivityKind(t *testing.T) {
	cases := []struct {
		name string
		body string
		want string
	}{
		{"wait", `{"session_id":"s1","activity_kind":"wait"}`, "wait"},
		{"work", `{"session_id":"s1","activity_kind":"work"}`, "work"},
		{"未申告はキー欠損 = 空", `{"session_id":"s1"}`, ""},
	}
	for _, c := range cases {
		var dto rosterSessionDTO
		if err := json.Unmarshal([]byte(c.body), &dto); err != nil {
			t.Fatalf("%s: unmarshal 失敗: %v", c.name, err)
		}
		if dto.ActivityKind != c.want {
			t.Errorf("%s: got %q, want %q (JSON 名 activity_kind → field の対応が壊れている)",
				c.name, dto.ActivityKind, c.want)
		}
	}
}

func TestClampPct(t *testing.T) {
	ptr := func(v int) *int { return &v }
	cases := []struct {
		name string
		in   *int
		want *int
	}{
		{"nil はそのまま", nil, nil},
		{"範囲内はそのまま", ptr(57), ptr(57)},
		{"下限 0 はそのまま", ptr(0), ptr(0)},
		{"上限 100 はそのまま", ptr(100), ptr(100)},
		{"負値は 0 に", ptr(-5), ptr(0)},
		{"100 超は 100 に", ptr(150), ptr(100)},
	}
	for _, c := range cases {
		got := clampPct(c.in)
		if (got == nil) != (c.want == nil) {
			t.Errorf("%s: nil 一致せず got=%v want=%v", c.name, got, c.want)
			continue
		}
		if got != nil && *got != *c.want {
			t.Errorf("%s: got %d, want %d", c.name, *got, *c.want)
		}
	}
}

func TestCredentialsExpiry(t *testing.T) {
	now := time.Date(2026, 9, 9, 12, 0, 0, 0, time.UTC)
	cases := []struct {
		name   string
		expiry int64
		want   bool
	}{
		{"まだ余裕がある", now.Add(time.Hour).Unix(), false},
		{"すでに切れている", now.Add(-time.Hour).Unix(), true},
		{"あと 10 秒で切れる (使う前に切れた扱いにする)",
			now.Add(10 * time.Second).Unix(), true},
		{"期限の記載が無い (使ってみて判断する)", 0, false},
	}
	for _, c := range cases {
		got := (&Credentials{TokenExpiry: c.expiry}).Expired(now)
		if got != c.want {
			t.Errorf("%s: Expired = %v, want %v", c.name, got, c.want)
		}
	}
}

func TestCredentialsPathMatchesBeacon(t *testing.T) {
	p := CredentialsPath()
	if p == "" {
		t.Skip("保存先を決められない環境")
	}
	for _, part := range []string{".beacon", "profiles", "default", "credentials.json"} {
		if !contains(p, part) {
			t.Errorf("保存先に %q が含まれていない: %s", part, p)
		}
	}
}

func contains(s, sub string) bool {
	return len(s) >= len(sub) && (func() bool {
		for i := 0; i+len(sub) <= len(s); i++ {
			if s[i:i+len(sub)] == sub {
				return true
			}
		}
		return false
	})()
}
