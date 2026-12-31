package main

import (
	"bufio"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"
)

var viewerVersion = "dev"

func main() {
	path := flag.String("path", ".", "Beacon のフォルダ (.beacon、またはそれを含む場所)")
	port := flag.Int("port", defaultPort, "待ち受ける口")
	host := flag.String("host", loopbackHost, "待ち受け先 (既定は自分の機械の中だけ)")
	expose := flag.Bool("expose", false, "自分の機械の外に開くことを承知して指定する")
	noOpen := flag.Bool("no-open", false, "ブラウザを自動で開かない")
	asJSON := flag.Bool("json", false, "画面を出さず、盤の中身をそのまま出力する")
	noReuse := flag.Bool("no-reuse", false,
		"既に動いている同じプロジェクトの盤を使わず、必ず新しく立てる")
	idleTimeout := flag.Duration("idle-timeout", defaultIdleTimeout,
		"この時間だけ誰も見に来なければ盤を畳む (既定 0 = 畳まない)")
	showVersion := flag.Bool("version", false, "版を出して終わる (beacon 側の委譲前の版握手用)")
	flag.Parse()

	if *showVersion {
		fmt.Printf("beacon-view %s\n", viewerVersion)
		return
	}

	rest := flag.Args()
	for _, a := range rest {
		if strings.HasPrefix(a, "-") {
			fail(fmt.Errorf(
				"フラグ %q が場所の指定より後ろにあります。"+
					"引数解釈は最初の場所でフラグの読み取りを止めるため、"+
					"このままでは %q は黙って無視されます。"+
					"フラグは場所より前に置いてください (例: beacon-view --json <場所>)。",
				a, a))
		}
	}
	if len(rest) > 1 {
		fail(fmt.Errorf(
			"場所は 1 つだけ指定してください (受け取った: %v)。", rest))
	}

	if len(rest) == 1 {
		pathSetByFlag := false
		flag.Visit(func(f *flag.Flag) {
			if f.Name == "path" {
				pathSetByFlag = true
			}
		})
		if pathSetByFlag {
			fail(fmt.Errorf(
				"場所は --path か位置引数のどちらか一方で指定してください " +
					"(両方渡されました)。"))
		}
		path = &rest[0]
	}

	var src *LocalSource
	var openErr error
	if absPath, err := resolveOpenTarget(*path); err != nil {
		openErr = err
	} else {
		src, openErr = OpenLocal(absPath)
	}

	if *asJSON {
		if openErr != nil {
			fail(openErr)
		}
		p, err := src.Load()
		if err != nil {
			fail(err)
		}
		board := BuildBoard(p, SourceLocal, "", nil, nil)
		board.LocalSessions = LocalSessions(
			filepath.Dir(src.BeaconDir), 24*time.Hour, time.Now())
		enc := json.NewEncoder(os.Stdout)
		enc.SetEscapeHTML(false)
		if err := enc.Encode(board); err != nil {
			fail(err)
		}
		return
	}

	var loaded *Project
	if openErr != nil {
		src = nil
	} else {
		var err error
		loaded, err = src.Load()
		if err != nil {
			fail(err)
		}
	}

	reuseKey := *path
	if src != nil {
		reuseKey = filepath.Dir(src.BeaconDir)
	}
	pf := portfilePath(reuseKey)
	decision := decideReuse(*noReuse, flagWasSet(flag.Visit, "port"),
		reuseKey, pf, readPortfile, liveBoardURL)
	if decision.URL != "" {
		fmt.Printf("盤を開きました: %s\n", decision.URL)
		fmt.Println("  (既に動いている盤を使いました。新しくは立てていません)")
		reportOrphanBoards(os.Getpid())
		if !*noOpen {
			OpenBrowser(decision.URL)
		}
		return
	}

	srv, err := NewServer(src, *host, *port, *expose, reuseKey)
	if err != nil {
		fail(err)
	}

	okToWrite, keepReason := shouldWritePortfile(
		readPortfile(pf), reuseKey, os.Getpid(), liveBoardURL)
	if !okToWrite {
		fmt.Fprintf(os.Stderr, "注意: %s\n", keepReason)
	} else if err := writePortfile(pf, boardRecord{
		Port: srv.Port(), PID: os.Getpid(), Host: srv.Host,
		Path: reuseKey, StartedAt: time.Now().Format(time.RFC3339),
	}); err != nil {
		fmt.Fprintf(os.Stderr,
			"注意: 盤の控えを置けませんでした (%v)。次回も新しい盤が立ちます\n", err)
	}

	fmt.Printf("盤を開きました: %s\n", srv.URL)
	if src != nil {
		fmt.Printf("  読んだ先: %s (%s)\n", src.BeaconDir, src.Kind)
		fmt.Printf("  対象 %d 件\n",
			len(BuildBoard(loaded, SourceLocal, "", nil, nil).Targets))
	} else {
		fmt.Println("  この場所に Beacon のデータが無いので、画面から場所を選んでください。")
	}
	if !isLoopback(srv.Host) {
		fmt.Println("  [警告] この盤は自分の機械の外にも開いています。" +
			"認証は無いので、この口に届く全員が読めます。")
	}
	fmt.Println("  終了: Ctrl+C")
	reportOrphanBoards(os.Getpid())

	if !*noOpen && isLoopback(srv.Host) {
		OpenBrowser(srv.URL)
	}

	idleRequested := flagWasSet(flag.Visit, "idle-timeout")
	effectiveIdle := idleTimeoutFor(*idleTimeout, idleRequested)
	fmt.Println(idleAnnouncement(effectiveIdle, idleRequested))
	if err := srv.ServeWithIdleTimeout(effectiveIdle); err != nil {
		fail(err)
	}
	waitIfWindowWillClose()
}

func fail(err error) {
	fmt.Fprintln(os.Stderr, "Error:", err)
	waitIfWindowWillClose()
	os.Exit(1)
}

func waitIfWindowWillClose() {
	if !ownsConsole() {
		return
	}
	fmt.Println()
	fmt.Println("Enter キーを押すと閉じます。")
	bufio.NewReader(os.Stdin).ReadString('\n')
}
