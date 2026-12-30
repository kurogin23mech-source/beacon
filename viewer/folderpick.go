package main

import (
	"errors"
	"os/exec"
	"runtime"
	"strings"
)

var errNoPicker = errors.New("この環境にはフォルダ選択ダイアログがありません")

func PickFolder(start string) (string, error) {
	switch runtime.GOOS {
	case "windows":
		return pickFolderWindows(start)
	case "darwin":
		return pickFolderMac(start)
	default:
		return pickFolderLinux(start)
	}
}

func pickFolderWindows(start string) (string, error) {
	script := `
Add-Type -AssemblyName System.Windows.Forms
$d = New-Object System.Windows.Forms.FolderBrowserDialog
$d.Description = "Beacon プロジェクトのフォルダを選んでください"
$d.ShowNewFolderButton = $false
if ($env:BEACON_PICK_START) { $d.SelectedPath = $env:BEACON_PICK_START }
if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
  [Console]::Out.Write($d.SelectedPath)
}`
	cmd := exec.Command("powershell", "-NoProfile", "-STA", "-Command", script)
	cmd.Env = append(cmd.Environ(), "BEACON_PICK_START="+start)
	out, err := cmd.Output()
	if err != nil {
		return "", err
	}
	return strings.TrimSpace(string(out)), nil
}

func pickFolderMac(start string) (string, error) {
	script := `POSIX path of (choose folder with prompt "Beacon プロジェクトのフォルダを選んでください")`
	out, err := exec.Command("osascript", "-e", script).Output()
	if err != nil {
		return "", nil
	}
	return strings.TrimSpace(string(out)), nil
}

func pickFolderLinux(start string) (string, error) {
	if _, err := exec.LookPath("zenity"); err != nil {
		return "", errNoPicker
	}
	args := []string{"--file-selection", "--directory",
		"--title=Beacon プロジェクトのフォルダを選んでください"}
	if start != "" {
		args = append(args, "--filename="+start+"/")
	}
	out, err := exec.Command("zenity", args...).Output()
	if err != nil {
		return "", nil
	}
	return strings.TrimSpace(string(out)), nil
}
