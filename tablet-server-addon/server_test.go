package main

import (
	"encoding/json"
	"io"
	"log"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

const testToken = "test-token-1234"

func testLogger() *log.Logger { return log.New(io.Discard, "", 0) }

func testConfig(t *testing.T) Config {
	t.Helper()
	dir := t.TempDir()
	gdir := filepath.Join(dir, "gallery")
	if err := os.MkdirAll(gdir, 0o755); err != nil {
		t.Fatal(err)
	}
	return Config{
		Listen:        ":0",
		Token:         testToken,
		DataDir:       filepath.Join(dir, "data"),
		GalleryDirs:   []string{gdir},
		GalleryMax:    1000,
		GalleryDepth:  3,
		ProxyMaxBytes: 64 << 10,
		DLMode:        "builtin",
		DLQuality:     "720",
		DLTimeout:     30 * time.Second,
		DLMaxMB:       100,
		DLMinFreeMB:   0,
		DLConcurrency: 1,
		DLTempDir:     filepath.Join(dir, "tmp"),
		DealInterval:  time.Hour,
		DealMaxItems:  5,
		Version:       version,
	}
}

func testServer(t *testing.T, mutate func(*Config)) (*Server, *httptest.Server) {
	t.Helper()
	cfg := testConfig(t)
	if mutate != nil {
		mutate(&cfg)
	}
	srv, err := NewServer(cfg)
	if err != nil {
		t.Fatalf("NewServer: %v", err)
	}
	ts := httptest.NewServer(srv)
	t.Cleanup(ts.Close)
	return srv, ts
}

func get(t *testing.T, url string, headers map[string]string) (*http.Response, string) {
	t.Helper()
	req, err := http.NewRequest("GET", url, nil)
	if err != nil {
		t.Fatal(err)
	}
	for k, v := range headers {
		req.Header.Set(k, v)
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	b, _ := io.ReadAll(resp.Body)
	return resp, string(b)
}

func TestAuthRequired(t *testing.T) {
	_, ts := testServer(t, nil)

	resp, body := get(t, ts.URL+"/api/status", nil)
	if resp.StatusCode != 401 {
		t.Fatalf("토큰 없이 %d, want 401", resp.StatusCode)
	}
	if !strings.Contains(body, "unauthorized") {
		t.Fatalf("본문에 unauthorized 없음: %s", body)
	}

	resp, _ = get(t, ts.URL+"/api/status?token="+testToken, nil)
	if resp.StatusCode != 200 {
		t.Fatalf("쿼리 토큰 %d, want 200", resp.StatusCode)
	}
	resp, _ = get(t, ts.URL+"/api/status", map[string]string{"X-Tablet-Token": testToken})
	if resp.StatusCode != 200 {
		t.Fatalf("헤더 토큰 %d, want 200", resp.StatusCode)
	}
	resp, _ = get(t, ts.URL+"/api/status", map[string]string{"Authorization": "Bearer " + testToken})
	if resp.StatusCode != 200 {
		t.Fatalf("Bearer 토큰 %d, want 200", resp.StatusCode)
	}
	resp, _ = get(t, ts.URL+"/api/status?token=wrong", nil)
	if resp.StatusCode != 401 {
		t.Fatalf("틀린 토큰 %d, want 401", resp.StatusCode)
	}
}

func TestDashboardSetsCookieAndStripsToken(t *testing.T) {
	_, ts := testServer(t, nil)
	resp, body := get(t, ts.URL+"/?token="+testToken, nil)
	if resp.StatusCode != 200 {
		t.Fatalf("대시보드 %d", resp.StatusCode)
	}
	if !strings.Contains(body, "태블릿 서버") || !strings.Contains(body, "view-gallery") {
		t.Fatalf("대시보드 HTML 아님: %.200s", body)
	}
	var cookie *http.Cookie
	for _, c := range resp.Cookies() {
		if c.Name == "tt" {
			cookie = c
		}
	}
	if cookie == nil || cookie.Value != testToken {
		t.Fatalf("tt 쿠키가 없거나 값이 다름: %+v", cookie)
	}
	// 쿠키만으로 API 접근
	req, _ := http.NewRequest("GET", ts.URL+"/api/status", nil)
	req.AddCookie(cookie)
	r2, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	r2.Body.Close()
	if r2.StatusCode != 200 {
		t.Fatalf("쿠키 인증 %d", r2.StatusCode)
	}
}

func TestLoginPageWhenUnauthorized(t *testing.T) {
	_, ts := testServer(t, nil)
	resp, body := get(t, ts.URL+"/", nil)
	if resp.StatusCode != 200 || !strings.Contains(body, "TABLET_DL_TOKEN") {
		t.Fatalf("로그인 페이지 아님: %d %.100s", resp.StatusCode, body)
	}
}

func TestHealthIsPublicButMinimal(t *testing.T) {
	_, ts := testServer(t, nil)
	resp, body := get(t, ts.URL+"/health", nil)
	if resp.StatusCode != 200 {
		t.Fatalf("health %d", resp.StatusCode)
	}
	var v map[string]any
	if err := json.Unmarshal([]byte(body), &v); err != nil {
		t.Fatalf("JSON 아님: %s", body)
	}
	if v["ok"] != true {
		t.Fatalf("ok 아님: %v", v)
	}
	if _, has := v["token"]; has {
		t.Fatal("health 에 토큰이 노출됨")
	}
}

func TestStatusPayload(t *testing.T) {
	_, ts := testServer(t, nil)
	resp, body := get(t, ts.URL+"/api/status?token="+testToken, nil)
	if resp.StatusCode != 200 {
		t.Fatalf("status %d", resp.StatusCode)
	}
	var v map[string]any
	if err := json.Unmarshal([]byte(body), &v); err != nil {
		t.Fatal(err)
	}
	for _, k := range []string{"ok", "version", "dl_engine", "gallery_dirs"} {
		if _, has := v[k]; !has {
			t.Fatalf("status 에 %s 없음", k)
		}
	}
}

func TestUnknownPath(t *testing.T) {
	_, ts := testServer(t, nil)
	resp, _ := get(t, ts.URL+"/nope?token="+testToken, nil)
	if resp.StatusCode != 404 {
		t.Fatalf("404 아님: %d", resp.StatusCode)
	}
}

func TestCORSPreflight(t *testing.T) {
	_, ts := testServer(t, nil)
	req, _ := http.NewRequest(http.MethodOptions, ts.URL+"/api/deals", nil)
	req.Header.Set("Origin", "https://tae2-sudo.github.io")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != 204 {
		t.Fatalf("preflight %d", resp.StatusCode)
	}
	if resp.Header.Get("Access-Control-Allow-Origin") != "*" {
		t.Fatal("CORS 헤더 없음")
	}
	resp2, _ := get(t, ts.URL+"/api/deals?token="+testToken, nil)
	if resp2.Header.Get("Access-Control-Allow-Origin") != "*" {
		t.Fatal("GET 응답에 CORS 없음")
	}
}

func TestHealthAppContract(t *testing.T) {
	_, ts := testServer(t, nil)
	_, body := get(t, ts.URL+"/health", nil)
	var h map[string]any
	if err := json.Unmarshal([]byte(body), &h); err != nil {
		t.Fatal(err)
	}
	for _, k := range []string{"ok", "version", "features", "uptime_sec", "uptime_text", "tmp_mb", "gallery_files", "now"} {
		if _, has := h[k]; !has {
			t.Fatalf("/health 에 %s 없음: %s", k, body)
		}
	}
	feats, _ := h["features"].([]any)
	hasAdmin := false
	for _, f := range feats {
		if f == "admin" {
			hasAdmin = true
		}
	}
	if !hasAdmin {
		t.Fatalf("features 에 admin 없음(앱 정리·재시작 버튼): %v", feats)
	}
	if _, has := h["data_dir"]; has {
		t.Fatal("/health 에 내부 경로가 노출됨")
	}
	if f, _ := h["free_mb"].(float64); f < 0 || f > 1e9 {
		t.Fatalf("free_mb 비상식 값: %v", h["free_mb"])
	}
	if g, _ := h["total_gb"].(float64); g < 0 || g > 200000 {
		t.Fatalf("total_gb 비상식 값: %v", h["total_gb"])
	}
}

func TestAdminCleanup(t *testing.T) {
	srv, ts := testServer(t, nil)
	for i := 0; i < 3; i++ {
		if err := os.WriteFile(filepath.Join(srv.cfg.DLTempDir, "old.part"), []byte("0123456789"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	resp, _ := get(t, ts.URL+"/admin/cleanup?token="+testToken, nil)
	if resp.StatusCode != 405 {
		t.Fatalf("GET %d, want 405", resp.StatusCode)
	}
	code, out := postJSON(t, ts.URL+"/admin/cleanup?token="+testToken, map[string]any{})
	if code != 200 || out["ok"] != true {
		t.Fatalf("%d %v", code, out)
	}
	if n, _ := out["removed"].(float64); n < 1 {
		t.Fatalf("삭제 수 %v", out["removed"])
	}
	entries, _ := os.ReadDir(srv.cfg.DLTempDir)
	if len(entries) != 0 {
		t.Fatalf("임시 폴더가 비지 않음: %d", len(entries))
	}
}

func TestAdminCleanupBusyGuard(t *testing.T) {
	srv, ts := testServer(t, nil)
	srv.dl.active = 1
	code, out := postJSON(t, ts.URL+"/admin/cleanup?token="+testToken, map[string]any{})
	if code != 409 {
		t.Fatalf("%d %v", code, out)
	}
	srv.dl.active = 0
}

func TestAdminRestart(t *testing.T) {
	srv, ts := testServer(t, nil)
	ch := make(chan int, 1)
	srv.exitFunc = func(code int) { ch <- code }
	code, out := postJSON(t, ts.URL+"/admin/restart?token="+testToken, map[string]any{})
	if code != 200 || out["ok"] != true {
		t.Fatalf("%d %v", code, out)
	}
	select {
	case c := <-ch:
		if c != 42 {
			t.Fatalf("exit code %d, want 42", c)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("재시작 콜백이 불리지 않음")
	}
}

func TestLegacyPassthrough(t *testing.T) {
	legacy := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/radar" {
			w.WriteHeader(404)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		io.WriteString(w, `{"ok":true,"videos":[{"id":"x"}]}`)
	}))
	defer legacy.Close()

	_, ts := testServer(t, func(c *Config) { c.LegacyURL = legacy.URL })
	resp, body := get(t, ts.URL+"/radar?token="+testToken, nil)
	if resp.StatusCode != 200 || !strings.Contains(body, `"videos"`) {
		t.Fatalf("legacy 중계 %d %s", resp.StatusCode, body)
	}
	resp, _ = get(t, ts.URL+"/api/status?token="+testToken, nil)
	if resp.StatusCode != 200 {
		t.Fatal("애드온 경로가 legacy 로 새면 안 됨")
	}
}

func TestLegacyDisabledReturns404(t *testing.T) {
	_, ts := testServer(t, nil)
	resp, _ := get(t, ts.URL+"/radar?token="+testToken, nil)
	if resp.StatusCode != 404 {
		t.Fatalf("%d", resp.StatusCode)
	}
}
