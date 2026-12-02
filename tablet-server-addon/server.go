package main

import (
	"crypto/sha256"
	"crypto/subtle"
	"embed"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"math"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

//go:embed web/index.html
var uiFS embed.FS

type Server struct {
	cfg     Config
	log     *log.Logger
	started time.Time

	tokenHash [32]byte
	fetcher   *Fetcher
	store     *Store
	gallery   *Gallery
	dealer    *Dealer
	limiter   *Limiter
	dl        *Downloader
	exitFunc  func(int)
}

func NewServer(cfg Config) (*Server, error) {
	for _, d := range []string{cfg.DataDir, cfg.DLTempDir, filepath.Join(cfg.DataDir, "thumbs")} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			return nil, fmt.Errorf("폴더 생성 실패 %s: %w", d, err)
		}
	}
	if cfg.LegacyURL == "" && cfg.LegacyDLURL != "" {
		if u, err := url.Parse(cfg.LegacyDLURL); err == nil && u.Host != "" {
			cfg.LegacyURL = u.Scheme + "://" + u.Host
		}
	}
	s := &Server{
		cfg:       cfg,
		log:       log.New(os.Stdout, "", log.LstdFlags),
		started:   time.Now(),
		tokenHash: sha256.Sum256([]byte(cfg.Token)),
		fetcher:   NewFetcher(cfg),
		limiter:   NewLimiter(),
	}
	s.exitFunc = os.Exit
	s.store = NewStore(filepath.Join(cfg.DataDir, "deals.json"))
	if err := s.store.Load(); err != nil && !errors.Is(err, os.ErrNotExist) {
		s.log.Printf("[deals] 상태 파일 읽기 실패(새로 시작): %v", err)
	}
	g, err := NewGallery(cfg, s.log)
	if err != nil {
		return nil, err
	}
	s.gallery = g
	s.dl = NewDownloader(cfg, s.fetcher, s.limiter, s.log)
	s.dealer = NewDealer(cfg, s.store, s.fetcher, s.log)
	return s, nil
}

func (s *Server) Start() {
	s.dealer.Start()
}

func (s *Server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	start := time.Now()
	rec := &statusRecorder{ResponseWriter: w, status: 200}
	defer func() {
		// 토큰은 절대 로그에 남기지 않는다.
		s.log.Printf("%s %s %d %s %s", clientIP(r), r.Method, rec.status, r.URL.Path, time.Since(start).Round(time.Millisecond))
	}()

	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Referrer-Policy", "no-referrer")

	p := r.URL.Path
	if p == "/health" {
		s.handleHealth(rec, r)
		return
	}
	if p == "/favicon.ico" {
		rec.WriteHeader(http.StatusNoContent)
		return
	}
	if isAPIPath(p) {
		setCORS(rec)
	}
	if r.Method == http.MethodOptions && isAPIPath(p) {
		rec.WriteHeader(http.StatusNoContent)
		return
	}

	if !s.authorized(r) {
		if strings.HasPrefix(p, "/api/") || p == "/proxy" || p == "/dl" || p == "/media" || p == "/thumb" {
			writeErr(rec, 401, "unauthorized", "토큰이 필요합니다 (?token= 또는 X-Tablet-Token)")
			return
		}
		s.renderLogin(rec)
		return
	}

	if p == "/" {
		s.setSessionCookie(rec, r)
		page, err := uiFS.ReadFile("web/index.html")
		if err != nil {
			http.Error(rec, "UI 없음", 500)
			return
		}
		rec.Header().Set("Content-Type", "text/html; charset=utf-8")
		rec.Header().Set("Cache-Control", "no-store")
		rec.Write(page)
		return
	}

	switch p {
	case "/api/status":
		s.handleStatus(rec, r)
	case "/proxy":
		s.handleProxy(rec, r)
	case "/dl":
		s.handleDL(rec, r)
	case "/api/gallery":
		s.handleGallery(rec, r)
	case "/media":
		s.gallery.ServeMedia(rec, r)
	case "/thumb":
		s.gallery.ServeThumb(rec, r)
	case "/api/deals":
		s.handleDeals(rec, r)
	case "/api/deals/check":
		s.handleDealCheck(rec, r)
	case "/api/deals/watch":
		s.handleDealWatch(rec, r)
	case "/api/deals/unwatch":
		s.handleDealUnwatch(rec, r)
	case "/api/deals/price":
		s.handleDealPrice(rec, r)
	case "/api/deals/probe":
		s.handleDealProbe(rec, r)
	case "/admin/cleanup":
		s.handleCleanup(rec, r)
	case "/admin/restart":
		s.handleRestart(rec, r)
	default:
		if s.cfg.LegacyURL != "" {
			s.handleLegacy(rec, r)
			return
		}
		writeErr(rec, 404, "not_found", "없는 경로입니다")
	}
}

func (s *Server) authorized(r *http.Request) bool {
	tok := r.URL.Query().Get("token")
	if tok == "" {
		tok = r.Header.Get("X-Tablet-Token")
	}
	if tok == "" {
		if a := r.Header.Get("Authorization"); strings.HasPrefix(strings.ToLower(a), "bearer ") {
			tok = strings.TrimSpace(a[7:])
		}
	}
	if tok == "" {
		if c, err := r.Cookie("tt"); err == nil {
			tok = c.Value
		}
	}
	if tok == "" {
		return false
	}
	h := sha256.Sum256([]byte(tok))
	return subtle.ConstantTimeCompare(h[:], s.tokenHash[:]) == 1
}

func (s *Server) setSessionCookie(w http.ResponseWriter, r *http.Request) {
	if r.URL.Query().Get("token") == "" {
		return
	}
	secure := r.TLS != nil || strings.EqualFold(r.Header.Get("X-Forwarded-Proto"), "https")
	http.SetCookie(w, &http.Cookie{
		Name:     "tt",
		Value:    s.cfg.Token,
		Path:     "/",
		HttpOnly: true,
		SameSite: http.SameSiteLaxMode,
		Secure:   secure,
		MaxAge:   30 * 24 * 3600,
	})
}

func (s *Server) handleStatus(w http.ResponseWriter, r *http.Request) {
	g := s.gallery.Info()
	d := s.dealer.Snapshot(false)
	watchItems := 0
	var lastRun any
	if v, ok := d["items"].([]*DealItem); ok {
		watchItems = len(v)
	}
	lastRun = d["lastRun"]
	writeJSON(w, 200, map[string]any{
		"ok":            true,
		"version":       s.cfg.Version,
		"uptime_s":      int(time.Since(s.started).Seconds()),
		"now":           time.Now().In(KST).Format(time.RFC3339),
		"dl_engine":     s.cfg.DLMode,
		"legacy_dl":     s.cfg.LegacyDLURL,
		"ytdlp":         s.dl.ToolPath(),
		"ffmpeg":        s.gallery.FFmpegPath(),
		"gallery_dirs":  g.Dirs,
		"gallery_files": g.Total,
		"proxy_allow":   s.cfg.ProxyAllow,
		"proxy_private": s.cfg.ProxyAllowPrivate,
		"coupang_api":   s.dealer.HasOfficialAPI(),
		"watch_items":   watchItems,
		"last_run":      lastRun,
		"data_dir":      s.cfg.DataDir,
	})
}

func (s *Server) handleDL(w http.ResponseWriter, r *http.Request) {
	engine := strings.ToLower(strings.TrimSpace(r.URL.Query().Get("engine")))
	if engine == "" {
		engine = s.cfg.DLMode
	}
	switch {
	case engine == "legacy" && s.cfg.LegacyURL != "":
		s.handleLegacy(w, r)
	case engine == "legacy":
		writeErr(w, 503, "no_legacy", "LEGACY_DL_URL/LEGACY_URL 이 설정되지 않았습니다")
	default:
		s.dl.Handle(w, r)
	}
}

// handleLegacy 는 애드온이 소유하지 않은 경로(/radar, 기존 API 등)를 기존 서버로 넘긴다.
// → 터널만 애드온(8081)으로 돌려도 기존 기능이 그대로 살아 있다.
func (s *Server) handleLegacy(w http.ResponseWriter, r *http.Request) {
	if s.cfg.LegacyURL == "" {
		writeErr(w, 404, "not_found", "없는 경로입니다")
		return
	}
	target, err := url.Parse(s.cfg.LegacyURL)
	if err != nil || target.Host == "" {
		writeErr(w, 500, "bad_legacy", "LEGACY_URL 형식 오류")
		return
	}
	proxy := httputil.NewSingleHostReverseProxy(target)
	proxy.ErrorHandler = func(rw http.ResponseWriter, req *http.Request, e error) {
		writeErr(rw, 502, "legacy_failed", "기존 태블릿 서버 응답 없음: "+e.Error())
	}
	proxy.ServeHTTP(w, r)
}

// handleHealth 는 pickle-meeting-room 📱 태블릿 카드가 읽는 필드를 맞춰 준다.
func (s *Server) handleHealth(w http.ResponseWriter, r *http.Request) {
	b := readBattery()
	freeMB, totalGB := int64(0), float64(0)
	paths := []string{}
	for _, root := range s.gallery.roots {
		paths = append(paths, root.Path)
	}
	paths = append(paths, s.cfg.DataDir, homeDir())
	if st := readStorage(paths...); st != nil {
		freeMB, totalGB = st.FreeMB, st.TotalGB
	}
	features := []string{"dl", "proxy", "deals", "gallery", "admin"}
	if s.cfg.LegacyURL != "" {
		features = append(features, "legacy", "radar")
	}
	up := time.Since(s.started)
	out := map[string]any{
		"ok":            true,
		"name":          "tablet-server-addon",
		"version":       s.cfg.Version,
		"features":      features,
		"uptime_sec":    int(up.Seconds()),
		"uptime_text":   uptimeText(up),
		"tmp_mb":        dirSizeMB(s.cfg.DLTempDir),
		"gallery_files": s.gallery.CachedCount(),
		"tunnel_url":    s.tunnelURL(),
		"dl":            s.cfg.DLMode,
		"now":           time.Now().In(KST).Format(time.RFC3339),
	}
	if b != nil {
		out["battery"] = b
	}
	if totalGB > 0 {
		out["free_mb"] = freeMB
		out["total_gb"] = math.Round(totalGB*10) / 10
	}
	writeJSON(w, 200, out)
}

func (s *Server) handleCleanup(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, 405, "method", "POST 만 허용합니다")
		return
	}
	if n := s.dl.Active(); n > 0 {
		writeErr(w, 409, "busy", "다운로드가 진행 중입니다. 끝난 뒤 다시 시도해 주세요")
		return
	}
	removed, freed := 0, int64(0)
	entries, err := os.ReadDir(s.cfg.DLTempDir)
	if err != nil {
		writeErr(w, 500, "read_failed", err.Error())
		return
	}
	for _, e := range entries {
		if e.IsDir() {
			continue
		}
		p := filepath.Join(s.cfg.DLTempDir, e.Name())
		if info, err := e.Info(); err == nil {
			freed += info.Size()
		}
		if err := os.Remove(p); err == nil {
			removed++
		}
	}
	s.log.Printf("[admin] cleanup removed=%d freed=%d", removed, freed)
	writeJSON(w, 200, map[string]any{"ok": true, "removed": removed, "freed_mb": freed >> 20, "dir": s.cfg.DLTempDir})
}

func (s *Server) handleRestart(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, 405, "method", "POST 만 허용합니다")
		return
	}
	writeJSON(w, 200, map[string]any{"ok": true, "restarting": true, "note": "프로세스를 재시작합니다(run.sh 가 다시 띄웁니다)."})
	go func() {
		time.Sleep(400 * time.Millisecond)
		_ = s.store.Flush()
		if s.exitFunc != nil {
			s.exitFunc(42)
			return
		}
		os.Exit(42)
	}()
}

func (s *Server) handleGallery(w http.ResponseWriter, r *http.Request) {
	res, err := s.gallery.List(r.URL.Query())
	if err != nil {
		writeErr(w, 400, "gallery_error", err.Error())
		return
	}
	writeJSON(w, 200, res)
}

func isAPIPath(p string) bool {
	switch p {
	case "/proxy", "/dl", "/media", "/thumb":
		return true
	}
	return strings.HasPrefix(p, "/api/")
}

func clientIP(r *http.Request) string {
	if v := r.Header.Get("CF-Connecting-IP"); v != "" {
		return v
	}
	if v := r.Header.Get("X-Forwarded-For"); v != "" {
		return strings.TrimSpace(strings.Split(v, ",")[0])
	}
	host, _, err := net.SplitHostPort(r.RemoteAddr)
	if err != nil {
		return r.RemoteAddr
	}
	return host
}

type statusRecorder struct {
	http.ResponseWriter
	status int
}

func (r *statusRecorder) WriteHeader(code int) {
	r.status = code
	r.ResponseWriter.WriteHeader(code)
}

func (r *statusRecorder) Flush() {
	if f, ok := r.ResponseWriter.(http.Flusher); ok {
		f.Flush()
	}
}

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(code)
	enc := json.NewEncoder(w)
	enc.SetEscapeHTML(false)
	_ = enc.Encode(v)
}

func writeErr(w http.ResponseWriter, code int, key, msg string) {
	writeJSON(w, code, map[string]any{"ok": false, "error": key, "message": msg})
}

// ── 레이트 리밋(토큰 버킷, IP 기준) ─────────────────────────────
type bucket struct {
	tokens float64
	last   time.Time
}

type Limiter struct {
	mu      sync.Mutex
	buckets map[string]*bucket
}

func NewLimiter() *Limiter { return &Limiter{buckets: map[string]*bucket{}} }

func (l *Limiter) Allow(key string, perMinute, burst float64) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	now := time.Now()
	b, ok := l.buckets[key]
	if !ok {
		b = &bucket{tokens: burst, last: now}
		l.buckets[key] = b
		if len(l.buckets) > 2000 {
			for k, v := range l.buckets {
				if now.Sub(v.last) > 30*time.Minute {
					delete(l.buckets, k)
				}
			}
		}
	}
	elapsed := now.Sub(b.last).Minutes()
	b.last = now
	b.tokens += elapsed * perMinute
	if b.tokens > burst {
		b.tokens = burst
	}
	if b.tokens < 1 {
		return false
	}
	b.tokens--
	return true
}

// ── 로그인(토큰 입력) 페이지 ────────────────────────────────────
func (s *Server) renderLogin(w http.ResponseWriter) {
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	io.WriteString(w, loginHTML)
}

const loginHTML = `<!doctype html>
<html lang="ko"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>태블릿 서버 · 잠금</title>
<style>
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;min-height:100dvh;display:grid;place-items:center;background:#0b0e14;color:#e8eef8;
font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Noto Sans KR",sans-serif;padding:24px}
.card{width:min(420px,100%);background:#141a24;border:1px solid #243044;border-radius:18px;padding:24px}
h1{margin:0 0 6px;font-size:20px}
p{margin:0 0 18px;color:#8fa0b8;font-size:14px}
input{width:100%;padding:14px 16px;border-radius:12px;border:1px solid #2b3850;background:#0e131c;color:#e8eef8;font-size:16px}
button{width:100%;margin-top:12px;padding:14px;border:0;border-radius:12px;background:#3b82f6;color:#fff;font-size:16px;font-weight:700}
</style></head>
<body><form class="card" method="get" action="/">
<h1>📱 태블릿 서버</h1>
<p>토큰(TABLET_DL_TOKEN)을 넣으면 이 기기에 30일 동안 기억합니다.</p>
<input name="token" type="password" placeholder="토큰" autocomplete="current-password" autofocus>
<button type="submit">들어가기</button>
</form></body></html>`
