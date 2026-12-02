package main

import (
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"
)

func proxyUpstream(t *testing.T) *httptest.Server {
	t.Helper()
	mux := http.NewServeMux()
	mux.HandleFunc("/page", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		io.WriteString(w, "<html><body>안녕하세요 한국 IP</body></html>")
	})
	mux.HandleFunc("/echo-cookie", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/plain")
		io.WriteString(w, "cookie="+r.Header.Get("Cookie")+"|auth="+r.Header.Get("Authorization"))
	})
	mux.HandleFunc("/video", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "video/mp4")
		http.ServeContent(w, r, "v.mp4", time.Unix(1700000000, 0), strings.NewReader(strings.Repeat("0123456789", 100)))
	})
	mux.HandleFunc("/big", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/plain")
		io.WriteString(w, strings.Repeat("가", 200000))
	})
	mux.HandleFunc("/redir", func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, "/page", http.StatusFound)
	})
	mux.HandleFunc("/boom", func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, "nope", http.StatusBadGateway)
	})
	return httptest.NewServer(mux)
}

func proxyTestServer(t *testing.T, allowPrivate bool, allow []string) (*Server, *httptest.Server) {
	t.Helper()
	return testServer(t, func(c *Config) {
		c.ProxyAllowPrivate = allowPrivate
		c.ProxyAllow = allow
	})
}

func TestProxyRawAndHeaders(t *testing.T) {
	up := proxyUpstream(t)
	defer up.Close()
	_, ts := proxyTestServer(t, true, nil)

	resp, body := get(t, ts.URL+"/proxy?token="+testToken+"&url="+urlq(up.URL+"/page"), nil)
	if resp.StatusCode != 200 {
		t.Fatalf("proxy %d", resp.StatusCode)
	}
	if !strings.Contains(body, "한국 IP") {
		t.Fatalf("본문 다름: %s", body)
	}
	if ct := resp.Header.Get("Content-Type"); !strings.HasPrefix(ct, "text/html") {
		t.Fatalf("Content-Type %q", ct)
	}
	if resp.Header.Get("Access-Control-Allow-Origin") != "*" {
		t.Fatal("CORS 헤더 없음")
	}
	if resp.Header.Get("X-Final-URL") == "" {
		t.Fatal("X-Final-URL 없음")
	}
}

func TestProxyRange(t *testing.T) {
	up := proxyUpstream(t)
	defer up.Close()
	_, ts := proxyTestServer(t, true, nil)

	resp, body := get(t, ts.URL+"/proxy?token="+testToken+"&url="+urlq(up.URL+"/video"), map[string]string{"Range": "bytes=0-9"})
	if resp.StatusCode != 206 {
		t.Fatalf("Range %d, want 206", resp.StatusCode)
	}
	if body != "0123456789" {
		t.Fatalf("Range 본문 %q", body)
	}
	if cr := resp.Header.Get("Content-Range"); !strings.HasPrefix(cr, "bytes 0-9/") {
		t.Fatalf("Content-Range %q", cr)
	}
	if resp.Header.Get("Accept-Ranges") == "" {
		t.Fatal("Accept-Ranges 없음")
	}
}

func TestProxyTextTruncation(t *testing.T) {
	up := proxyUpstream(t)
	defer up.Close()
	_, ts := proxyTestServer(t, true, nil)

	resp, body := get(t, ts.URL+"/proxy?token="+testToken+"&mode=text&max=1000&url="+urlq(up.URL+"/big"), nil)
	if resp.StatusCode != 200 {
		t.Fatalf("text %d", resp.StatusCode)
	}
	if len(body) > 1000 || len(body) < 900 {
		t.Fatalf("잘림 길이 %d, want ≤1000", len(body))
	}
	if resp.Header.Get("X-Truncated") != "1" {
		t.Fatal("X-Truncated 없음")
	}
}

func TestProxyJSONEnvelope(t *testing.T) {
	up := proxyUpstream(t)
	defer up.Close()
	_, ts := proxyTestServer(t, true, nil)

	resp, body := get(t, ts.URL+"/proxy?token="+testToken+"&mode=json&url="+urlq(up.URL+"/page"), nil)
	if resp.StatusCode != 200 {
		t.Fatalf("json %d", resp.StatusCode)
	}
	var v map[string]any
	if err := json.Unmarshal([]byte(body), &v); err != nil {
		t.Fatal(err)
	}
	if v["ok"] != true || v["status"].(float64) != 200 {
		t.Fatalf("envelope %v", v)
	}
	if !strings.Contains(v["text"].(string), "한국 IP") {
		t.Fatalf("text %q", v["text"])
	}
}

func TestProxyFollowsRedirect(t *testing.T) {
	up := proxyUpstream(t)
	defer up.Close()
	_, ts := proxyTestServer(t, true, nil)

	_, body := get(t, ts.URL+"/proxy?token="+testToken+"&url="+urlq(up.URL+"/redir"), nil)
	if !strings.Contains(body, "한국 IP") {
		t.Fatalf("리다이렉트 미추적: %s", body)
	}
}

func TestProxyDoesNotLeakGalleryCookie(t *testing.T) {
	up := proxyUpstream(t)
	defer up.Close()
	_, ts := proxyTestServer(t, true, nil)

	req, _ := http.NewRequest("GET", ts.URL+"/proxy?token="+testToken+"&mode=text&url="+urlq(up.URL+"/echo-cookie"), nil)
	req.AddCookie(&http.Cookie{Name: "tt", Value: testToken})
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	b, _ := io.ReadAll(resp.Body)
	if strings.Contains(string(b), testToken) {
		t.Fatalf("게이트웨이 토큰이 업스트림으로 샜다: %s", b)
	}
	if !strings.Contains(string(b), "cookie=|auth=") {
		t.Fatalf("쿠키가 전달됨: %s", b)
	}
}

func TestProxyExplicitCookieForward(t *testing.T) {
	up := proxyUpstream(t)
	defer up.Close()
	_, ts := proxyTestServer(t, true, nil)

	_, body := get(t, ts.URL+"/proxy?token="+testToken+"&mode=text&url="+urlq(up.URL+"/echo-cookie"),
		map[string]string{"X-Proxy-Cookie": "sid=abc"})
	if !strings.Contains(body, "cookie=sid=abc") {
		t.Fatalf("명시 쿠키 전달 실패: %s", body)
	}
}

func TestProxyBlocksPrivateByDefault(t *testing.T) {
	up := proxyUpstream(t)
	defer up.Close()
	_, ts := proxyTestServer(t, false, nil)

	resp, body := get(t, ts.URL+"/proxy?token="+testToken+"&url="+urlq(up.URL+"/page"), nil)
	if resp.StatusCode != 400 {
		t.Fatalf("사설 주소 %d, want 400 (%s)", resp.StatusCode, body)
	}
	if !strings.Contains(body, "사설") {
		t.Fatalf("이유 없음: %s", body)
	}
}

func TestProxyAllowlist(t *testing.T) {
	up := proxyUpstream(t)
	defer up.Close()
	_, ts := proxyTestServer(t, true, []string{"example.com"})

	resp, body := get(t, ts.URL+"/proxy?token="+testToken+"&url="+urlq(up.URL+"/page"), nil)
	if resp.StatusCode != 400 || !strings.Contains(body, "허용 목록") {
		t.Fatalf("허용 목록 차단 실패: %d %s", resp.StatusCode, body)
	}

	if !hostAllowed("www.example.com", []string{"example.com"}) {
		t.Fatal("서브도메인 허용 실패")
	}
	if hostAllowed("evilexample.com", []string{"example.com"}) {
		t.Fatal("접미사 오탐")
	}
}

func TestProxyUpstreamError(t *testing.T) {
	up := proxyUpstream(t)
	defer up.Close()
	_, ts := proxyTestServer(t, true, nil)
	resp, _ := get(t, ts.URL+"/proxy?token="+testToken+"&url="+urlq(up.URL+"/boom"), nil)
	if resp.StatusCode != 502 {
		t.Fatalf("502 아님: %d", resp.StatusCode)
	}
}

func TestFetcherPortPolicy(t *testing.T) {
	f := NewFetcher(testConfig(t))
	if err := f.control("tcp", "1.1.1.1:8080", nil); err == nil {
		t.Fatal("8080 이 허용됨")
	}
	if err := f.control("tcp", "1.1.1.1:443", nil); err != nil {
		t.Fatalf("443 차단: %v", err)
	}
}

func TestIsBlockedIP(t *testing.T) {
	cases := map[string]bool{
		"127.0.0.1": true, "10.1.2.3": true, "172.20.0.1": true, "192.168.0.5": true,
		"169.254.169.254": true, "100.64.1.1": true, "0.0.0.0": true, "::1": true, "fd00::1": true,
		"8.8.8.8": false, "142.250.1.1": false,
	}
	for ip, want := range cases {
		if got := isBlockedIP(net.ParseIP(ip)); got != want {
			t.Fatalf("%s: %v, want %v", ip, got, want)
		}
	}
}

func urlq(s string) string { return url.QueryEscape(s) }
