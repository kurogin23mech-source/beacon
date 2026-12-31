package main

import (
	"os"
	"regexp"
	"strings"
	"testing"
)

const servingPrefix = "盤を開きました: "

func TestServingLinePrefixIsStable(t *testing.T) {
	src, err := os.ReadFile("main.go")
	if err != nil {
		t.Fatalf("read main.go: %v", err)
	}
	if !strings.Contains(string(src), `fmt.Printf("`+servingPrefix+`%s\n"`) {
		t.Fatalf("main.go serving line drifted from the launcher's anchor %q; "+
			"keep it in sync with scripts/open-board.py._URL_RE",
			servingPrefix)
	}
	anchor := regexp.MustCompile(`盤を開きました:\s*(https?://\S+)`)
	line := servingPrefix + "http://127.0.0.1:8080/"
	m := anchor.FindStringSubmatch(line)
	if m == nil || m[1] != "http://127.0.0.1:8080/" {
		t.Fatalf("serving line %q not matched by launcher anchor", line)
	}
}
