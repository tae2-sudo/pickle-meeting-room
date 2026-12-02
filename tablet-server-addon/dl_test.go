package main

import (
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// fakeYtdlp 는 -o 경로에 40KB 짜리 가짜 mp4 를 쓴다.
func fakeYtdlp(t *testing.T, fail bool) string {
	t.Helper()
	dir := t.TempDir()
	p := filepath.Join(dir, "yt-dlp")
	body := "#!/bin/sh\nout=\"\"\nwhile [ $# -gt 0 ]; do\n  case \"$1\" in\n    -o) out=\"$2\"; shift 2 ;;\n    *) shift ;;\n  esac\ndone\n"
	if fail {
		body += "echo 'ERROR: sign in to confirm you are not a bot' >&2\nexit 1\n"
	} else {
		body += "printf '\\000\\000\\000\\030ftypisom' > \"$out\"\nhead -c 40000 /dev/zero >> \"$out\"\nexit 0\n"
	}
	if err := os.WriteFile(p, []byte(body), 0o755); err != nil {
		t.Fatal(err)
	}
	return p
}

func TestDownloadSuccess(t *testing.T) {
	tool := fakeYtdlp(t, false)
	_, ts := testServer(t, func(c *Config) { c.YTDLP = tool })

	resp, body := get(t, ts.URL+"/dl?token="+testToken+"&q=720&url="+urlq("https://www.youtube.com/watch?v=abc123"), nil)
	if resp.StatusCode != 200 {
		t.Fatalf("dl %d: %s", resp.StatusCode, body)
	}
	if ct := resp.Header.Get("Content-Type"); ct != "video/mp4" {
		t.Fatalf("Content-Type %q", ct)
	}
	if resp.Header.Get("X-Tablet-Engine") != "builtin" {
		t.Fatalf("engine 헤더 %q", resp.Header.Get("X-Tablet-Engine"))
	}
	if len(body) < 10000 {
		t.Fatalf("본문 %d bytes", len(body))
	}
	if !looksLikeMP4Bytes([]byte(body)) {
		t.Fatalf("mp4 박스 아님: % x", body[:16])
	}
	if cd := resp.Header.Get("Content-Disposition"); !strings.Contains(cd, "attachment") {
		t.Fatalf("Content-Disposition %q", cd)
	}
}

func TestDownloadBadQuality(t *testing.T) {
	tool := fakeYtdlp(t, false)
	_, ts := testServer(t, func(c *Config) { c.YTDLP = tool })
	resp, body := get(t, ts.URL+"/dl?token="+testToken+"&q=9999&url="+urlq("https://example.com/v"), nil)
	if resp.StatusCode != 400 || !strings.Contains(body, "bad_quality") {
		t.Fatalf("%d %s", resp.StatusCode, body)
	}
	if ct := resp.Header.Get("Content-Type"); !strings.HasPrefix(ct, "application/json") {
		t.Fatalf("실패 응답이 video 면 클라이언트가 오인한다: %q", ct)
	}
}

func TestDownloadMissingURL(t *testing.T) {
	tool := fakeYtdlp(t, false)
	_, ts := testServer(t, func(c *Config) { c.YTDLP = tool })
	resp, _ := get(t, ts.URL+"/dl?token="+testToken, nil)
	if resp.StatusCode != 400 {
		t.Fatalf("%d", resp.StatusCode)
	}
}

func TestDownloadFailureIsJSON(t *testing.T) {
	tool := fakeYtdlp(t, true)
	_, ts := testServer(t, func(c *Config) { c.YTDLP = tool })
	resp, body := get(t, ts.URL+"/dl?token="+testToken+"&url="+urlq("https://example.com/v"), nil)
	if resp.StatusCode != 502 {
		t.Fatalf("%d %s", resp.StatusCode, body)
	}
	if !strings.Contains(body, "download_failed") || !strings.Contains(body, "not a bot") {
		t.Fatalf("실패 본문 %s", body)
	}
	if ct := resp.Header.Get("Content-Type"); !strings.HasPrefix(ct, "application/json") {
		t.Fatalf("Content-Type %q", ct)
	}
}

func TestDownloadNoTool(t *testing.T) {
	_, ts := testServer(t, func(c *Config) { c.YTDLP = "" })
	// PATH 에 yt-dlp 가 없는 환경을 가정 — 있으면 이 테스트는 건너뛴다.
	if toolLookup("yt-dlp") != "" {
		t.Skip("환경에 yt-dlp 가 있음")
	}
	resp, body := get(t, ts.URL+"/dl?token="+testToken+"&url="+urlq("https://example.com/v"), nil)
	if resp.StatusCode != 503 || !strings.Contains(body, "no_ytdlp") {
		t.Fatalf("%d %s", resp.StatusCode, body)
	}
}

func TestDownloadLegacyProxy(t *testing.T) {
	mp4 := "\x00\x00\x00\x18ftypisom" + strings.Repeat("\x00", 20000)
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Query().Get("token") != testToken {
			w.WriteHeader(401)
			return
		}
		w.Header().Set("Content-Type", "video/mp4")
		io.WriteString(w, mp4)
	}))
	defer up.Close()

	_, ts := testServer(t, func(c *Config) {
		c.DLMode = "legacy"
		c.LegacyDLURL = up.URL
	})
	resp, body := get(t, ts.URL+"/dl?token="+testToken+"&q=720&url="+urlq("https://youtu.be/x"), nil)
	if resp.StatusCode != 200 {
		t.Fatalf("legacy %d", resp.StatusCode)
	}
	if len(body) != len(mp4) {
		t.Fatalf("본문 길이 %d != %d", len(body), len(mp4))
	}
	if resp.Header.Get("Content-Type") != "video/mp4" {
		t.Fatalf("Content-Type %q", resp.Header.Get("Content-Type"))
	}
}

func looksLikeMP4Bytes(b []byte) bool {
	if len(b) < 12 {
		return false
	}
	switch string(b[4:8]) {
	case "ftyp", "moov", "mdat", "free", "wide":
		return true
	}
	return false
}
