package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"
)

// Downloader 는 기존 태블릿 서버의 /dl 계약을 그대로 구현한다.
//
//	GET /dl?token=…&q=720&url=<encoded>
//	→ 200 + Content-Type: video/* + mp4 박스 + 10KB 초과 (실패는 JSON + 비-video)
type Downloader struct {
	cfg    Config
	f      *Fetcher
	sem    chan struct{}
	tool   string
	lim    *Limiter
	log    *log.Logger
	active int64
}

var reQuality = regexp.MustCompile(`^(360|480|720|1080|1440|2160|best)$`)

func NewDownloader(cfg Config, f *Fetcher, lim *Limiter, lg *log.Logger) *Downloader {
	tool := cfg.YTDLP
	if tool == "" {
		tool = toolLookup("yt-dlp")
	}
	n := cfg.DLConcurrency
	if n < 1 {
		n = 1
	}
	return &Downloader{cfg: cfg, f: f, sem: make(chan struct{}, n), tool: tool, lim: lim, log: lg}
}

func (d *Downloader) ToolPath() string { return d.tool }

// Active 는 진행 중인 다운로드 수(임시 폴더 정리 가드).
func (d *Downloader) Active() int64 { return atomic.LoadInt64(&d.active) }

func (d *Downloader) Handle(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		writeErr(w, 405, "method", "GET/HEAD 만 허용합니다")
		return
	}
	q := r.URL.Query()
	rawURL := strings.TrimSpace(q.Get("url"))
	if rawURL == "" {
		writeErr(w, 400, "no_url", "url 파라미터가 필요합니다")
		return
	}
	quality := strings.TrimSpace(q.Get("q"))
	if quality == "" {
		quality = d.cfg.DLQuality
	}
	if !reQuality.MatchString(quality) {
		writeErr(w, 400, "bad_quality", "q 는 360/480/720/1080/1440/2160/best 중 하나입니다")
		return
	}
	if d.tool == "" {
		writeErr(w, 503, "no_ytdlp", "yt-dlp 가 없습니다 — Termux 에서 pkg install yt-dlp (또는 YTDLP 경로 지정)")
		return
	}
	if !d.lim.Allow("dl:"+clientIP(r), 12, 4) {
		writeErr(w, 429, "rate_limited", "다운로드 요청이 너무 잦습니다")
		return
	}
	u, err := url.Parse(rawURL)
	if err != nil {
		writeErr(w, 400, "bad_url", "URL 형식 오류")
		return
	}
	if err := d.f.validate(u); err != nil {
		writeErr(w, 400, "blocked_url", err.Error())
		return
	}

	atomic.AddInt64(&d.active, 1)
	defer atomic.AddInt64(&d.active, -1)
	select {
	case d.sem <- struct{}{}:
		defer func() { <-d.sem }()
	default:
		writeErr(w, 503, "busy", "다른 다운로드가 진행 중입니다. 잠시 후 다시 시도해 주세요")
		return
	}
	if min := int64(d.cfg.DLMinFreeMB) << 20; min > 0 {
		if free := freeBytes(d.cfg.DLTempDir); free > 0 && free < min {
			writeErr(w, 507, "no_space", fmt.Sprintf("임시 공간이 부족합니다(남은 %s, 최소 %s 필요)", humanBytes(free), humanBytes(min)))
			return
		}
	}

	start := time.Now()
	out, err := d.download(r.Context(), rawURL, quality)
	if err != nil {
		status := 502
		if errors.Is(err, context.DeadlineExceeded) {
			status = 504
		}
		writeErr(w, status, "download_failed", err.Error())
		return
	}
	defer os.Remove(out)

	f, err := os.Open(out)
	if err != nil {
		writeErr(w, 500, "open_failed", err.Error())
		return
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil || st.Size() <= 10000 {
		writeErr(w, 502, "too_small", "내려받은 파일이 너무 작습니다")
		return
	}
	if !looksLikeMP4(out) {
		writeErr(w, 502, "not_mp4", "mp4 컨테이너가 아닙니다(원본 스트림 형식 문제)")
		return
	}
	name := fmt.Sprintf("tablet-%s.mp4", time.Now().In(KST).Format("20060102-150405"))
	w.Header().Set("Content-Type", "video/mp4")
	w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="%s"`, name))
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Tablet-Engine", "builtin")
	w.Header().Set("X-Tablet-Quality", quality)
	d.log.Printf("[dl] OK %s q=%s %s in %s", rawURL, quality, humanBytes(st.Size()), time.Since(start).Round(time.Millisecond))
	http.ServeContent(w, r, name, st.ModTime(), f)
}

func (d *Downloader) download(parent context.Context, rawURL, quality string) (string, error) {
	ctx, cancel := context.WithTimeout(parent, d.cfg.DLTimeout)
	defer cancel()

	out := filepath.Join(d.cfg.DLTempDir, fmt.Sprintf("dl-%d-%d.mp4", time.Now().UnixNano(), os.Getpid()))
	format := "bv*+ba/b"
	if quality != "best" {
		format = fmt.Sprintf("bv*[height<=%s]+ba/b[height<=%s]/b", quality, quality)
	}
	args := []string{
		"--no-playlist", "--no-warnings", "--no-progress", "--newline",
		"--restrict-filenames", "--no-part", "--merge-output-format", "mp4",
		"--socket-timeout", "20", "--retries", "3", "--fragment-retries", "3",
		"--max-filesize", strconv.FormatInt(d.cfg.DLMaxMB, 10) + "M",
		"-f", format, "-o", out, "--", rawURL,
	}
	cmd := exec.CommandContext(ctx, d.tool, args...)
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	tail := &tailBuffer{max: 8000}
	cmd.Stdout = tail
	cmd.Stderr = tail
	cmd.WaitDelay = 5 * time.Second

	if err := cmd.Start(); err != nil {
		return "", fmt.Errorf("yt-dlp 실행 실패: %w", err)
	}
	done := make(chan struct{})
	go func() {
		select {
		case <-ctx.Done():
			// ffmpeg 자식까지 함께 정리
			_ = syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL)
		case <-done:
		}
	}()
	err := cmd.Wait()
	close(done)
	if ctx.Err() == context.DeadlineExceeded {
		os.Remove(out)
		return "", fmt.Errorf("%w (제한 %s)", context.DeadlineExceeded, d.cfg.DLTimeout)
	}
	if err != nil {
		os.Remove(out)
		msg := strings.TrimSpace(tail.String())
		msg = lastLines(msg, 4)
		return "", fmt.Errorf("yt-dlp 실패: %v %s", err, msg)
	}
	if st, err := os.Stat(out); err != nil || st.Size() == 0 {
		os.Remove(out)
		return "", errors.New("yt-dlp 가 파일을 만들지 못했습니다")
	}
	return out, nil
}

func looksLikeMP4(path string) bool {
	f, err := os.Open(path)
	if err != nil {
		return false
	}
	defer f.Close()
	head := make([]byte, 16)
	n, _ := io.ReadFull(f, head)
	if n < 12 {
		return false
	}
	switch string(head[4:8]) {
	case "ftyp", "moov", "mdat", "free", "wide":
		return true
	}
	return false
}

func freeBytes(dir string) int64 {
	var st syscall.Statfs_t
	if err := syscall.Statfs(dir, &st); err != nil {
		return 0
	}
	return int64(st.Bavail) * int64(st.Bsize)
}

func humanBytes(n int64) string {
	switch {
	case n >= 1<<30:
		return fmt.Sprintf("%.1fGB", float64(n)/(1<<30))
	case n >= 1<<20:
		return fmt.Sprintf("%.0fMB", float64(n)/(1<<20))
	case n >= 1<<10:
		return fmt.Sprintf("%.0fKB", float64(n)/(1<<10))
	}
	return fmt.Sprintf("%dB", n)
}

type tailBuffer struct {
	mu  sync.Mutex
	buf []byte
	max int
}

func (t *tailBuffer) Write(p []byte) (int, error) {
	t.mu.Lock()
	defer t.mu.Unlock()
	t.buf = append(t.buf, p...)
	if len(t.buf) > t.max {
		t.buf = t.buf[len(t.buf)-t.max:]
	}
	return len(p), nil
}

func (t *tailBuffer) String() string {
	t.mu.Lock()
	defer t.mu.Unlock()
	return string(t.buf)
}

func lastLines(s string, n int) string {
	lines := strings.Split(strings.TrimSpace(s), "\n")
	if len(lines) > n {
		lines = lines[len(lines)-n:]
	}
	return strings.Join(lines, " | ")
}

func readLimited(r io.Reader, max int64) ([]byte, error) {
	b, err := io.ReadAll(io.LimitReader(r, max))
	return b, err
}
