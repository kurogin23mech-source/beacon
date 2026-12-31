package main

import (
	"os/exec"
	"runtime"
	"strings"
	"testing"
	"time"
)

func TestOpenWithReapsTheChild(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("`true` に相当する害のない道具が無い環境")
	}
	cmd := exec.Command("true")
	reaped := openWith(cmd)
	select {
	case <-reaped:
	case <-time.After(5 * time.Second):
		t.Fatal("子を回収していない (Wait が呼ばれていない)")
	}
	if cmd.ProcessState == nil {
		t.Fatal("ProcessState が無い = Wait を通っていない")
	}
}

func TestOpenWithSurvivesACommandThatCannotStart(t *testing.T) {
	cmd := exec.Command("/no/such/binary-xyz")
	select {
	case <-openWith(cmd):
	case <-time.After(5 * time.Second):
		t.Fatal("起こせない道具で固まった")
	}
}

func TestBrowserCommandPerOS(t *testing.T) {
	cases := map[string]string{
		"darwin":  "open",
		"windows": "rundll32",
		"linux":   "xdg-open",
	}
	for goos, want := range cases {
		cmd := browserCommand(goos, "http://127.0.0.1:1/")
		if !strings.Contains(cmd.Path, want) && cmd.Args[0] != want {
			t.Errorf("%s で %q を使っていない: %v", goos, want, cmd.Args)
		}
		if cmd.Args[len(cmd.Args)-1] != "http://127.0.0.1:1/" {
			t.Errorf("%s で住所を渡していない: %v", goos, cmd.Args)
		}
	}
}
