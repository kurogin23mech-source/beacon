package main

import (
	"encoding/json"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestAPIJumpErrorsAreJSON(t *testing.T) {
	assertJSONError := func(t *testing.T, rec *httptest.ResponseRecorder, wantStatus int) {
		t.Helper()
		if rec.Code != wantStatus {
			t.Errorf("status = %d, want %d", rec.Code, wantStatus)
		}
		if ct := rec.Header().Get("Content-Type"); !strings.HasPrefix(ct, "application/json") {
			t.Errorf("Content-Type = %q, want application/json (text/plain 混在の再発)", ct)
		}
		var body struct {
			Error string `json:"error"`
		}
		if err := json.Unmarshal(rec.Body.Bytes(), &body); err != nil || body.Error == "" {
			t.Errorf("応答が {error} JSON でない: %q (err=%v)", rec.Body.String(), err)
		}
	}

	s := &Server{Host: "127.0.0.1"}
	rec := httptest.NewRecorder()
	s.handler().ServeHTTP(rec, httptest.NewRequest("GET", "/api/jump", nil))
	assertJSONError(t, rec, 405)

	exposed := &Server{Host: "0.0.0.0", expose: true}
	rec = httptest.NewRecorder()
	exposed.handler().ServeHTTP(rec,
		httptest.NewRequest("POST", "/api/jump", strings.NewReader(`{"pid":1}`)))
	assertJSONError(t, rec, 403)
}
