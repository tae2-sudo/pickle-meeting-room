package main

import (
	"context"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"
)

// Proxy 는 태블릿의 한국 집 IP 로 대신 받아오는 중계 엔드포인트다.
//
//	GET /proxy?url=…&mode=raw|text|json
//
// raw  : 원본 그대로 스트리밍(Range 지원 → VOD 탐색 가능)
// text : 본문을 텍스트로(스크래핑·HTML 확인)
// json : 상태·헤더·본문을 JSON 으로
func (s *Server) handleProxy(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		writeErr(w, 405, "method", "GET/HEAD 만 허용합니다")
		return
	}
	setCORS(w)
	q := r.URL.Query()
	raw := strings.TrimSpace(q.Get("url"))
	if raw == "" {
		writeErr(w, 400, "no_url", "url 파라미터가 필요합니다 (예: /proxy?url=https://example.com)")
		return
	}
	mode := strings.ToLower(strings.TrimSpace(q.Get("mode")))
	if mode == "" {
		mode = "raw"
	}
	if mode != "raw" && mode != "text" && mode != "json" {
		writeErr(w, 400, "bad_mode", "mode 는 raw/text/json 중 하나입니다")
		return
	}
	if !s.limiter.Allow("proxy:"+clientIP(r), 180, 40) {
		writeErr(w, 429, "rate_limited", "요청이 너무 잦습니다")
		return
	}
	maxBytes := s.cfg.ProxyMaxBytes
	if v := q.Get("max"); v != "" {
		if n, err := strconv.ParseInt(v, 10, 64); err == nil && n > 0 {
			maxBytes = n
		}
	}
	if maxBytes > 8<<20 {
		maxBytes = 8 << 20
	}
	timeout := 30 * time.Second
	if mode == "raw" {
		timeout = 300 * time.Second
	}
	if v := q.Get("timeout"); v != "" {
		if n, err := strconv.Atoi(v); err == nil && n > 0 {
			timeout = time.Duration(n) * time.Second
		}
	}
	if timeout > 600*time.Second {
		timeout = 600 * time.Second
	}

	ctx, cancel := context.WithTimeout(r.Context(), timeout)
	defer cancel()

	h := http.Header{}
	for _, k := range []string{"Range", "If-Range", "If-None-Match", "If-Modified-Since", "Accept", "Accept-Language", "Referer", "User-Agent"} {
		if v := r.Header.Get(k); v != "" {
			h.Set(k, v)
		}
	}
	if c := r.Header.Get("X-Proxy-Cookie"); c != "" {
		h.Set("Cookie", c)
	}
	if a := r.Header.Get("X-Proxy-Authorization"); a != "" {
		h.Set("Authorization", a)
	}
	if h.Get("User-Agent") == "" {
		h.Set("User-Agent", defaultUA)
	}
	h.Set("Accept-Encoding", "identity")

	req, _, err := s.fetcher.newRequest(ctx, raw, FetchOptions{Method: r.Method, Headers: h})
	if err != nil {
		code := 400
		writeErr(w, code, "blocked_url", err.Error())
		return
	}
	resp, err := s.fetcher.Do(req)
	if err != nil {
		writeErr(w, 502, "upstream_failed", "대상 서버에 닿지 못했습니다: "+err.Error())
		return
	}
	defer resp.Body.Close()

	finalURL := resp.Request.URL.String()
	w.Header().Set("X-Final-URL", url.QueryEscape(finalURL))
	w.Header().Set("X-Upstream-Status", strconv.Itoa(resp.StatusCode))
	w.Header().Set("Server", "tablet-addon")

	switch mode {
	case "raw":
		copyHeader(w.Header(), resp.Header, []string{
			"Content-Type", "Content-Length", "Content-Range", "Accept-Ranges",
			"Last-Modified", "ETag", "Cache-Control", "Expires", "Content-Disposition", "Content-Language", "Content-Encoding",
		})
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(resp.StatusCode)
		if r.Method != http.MethodHead {
			if _, err := io.Copy(w, resp.Body); err != nil {
				s.log.Printf("[proxy] 복사 중단: %v", err)
			}
		}
	case "text":
		body, truncated, perr := readCapped(resp.Body, maxBytes)
		if perr != nil {
			writeErr(w, 502, "read_failed", perr.Error())
			return
		}
		text, note := decodeText(body, resp.Header.Get("Content-Type"))
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("X-Truncated", boolStr(truncated))
		if note != "" {
			w.Header().Set("X-Decode-Note", url.QueryEscape(note))
		}
		w.WriteHeader(200)
		io.WriteString(w, text)
	case "json":
		body, truncated, perr := readCapped(resp.Body, maxBytes)
		if perr != nil {
			writeErr(w, 502, "read_failed", perr.Error())
			return
		}
		text, note := decodeText(body, resp.Header.Get("Content-Type"))
		writeJSON(w, 200, map[string]any{
			"ok":           resp.StatusCode >= 200 && resp.StatusCode < 400,
			"status":       resp.StatusCode,
			"url":          raw,
			"final_url":    finalURL,
			"content_type": resp.Header.Get("Content-Type"),
			"bytes":        len(body),
			"truncated":    truncated,
			"charset_note": note,
			"text":         text,
		})
	}
}

func readCapped(r io.Reader, max int64) ([]byte, bool, error) {
	b, err := io.ReadAll(io.LimitReader(r, max+1))
	if err != nil {
		return nil, false, err
	}
	if int64(len(b)) > max {
		return b[:max], true, nil
	}
	return b, false, nil
}

var reCharset = regexp.MustCompile(`(?i)charset=["']?([a-z0-9_\-]+)`)

func decodeText(b []byte, contentType string) (string, string) {
	cs := ""
	if m := reCharset.FindStringSubmatch(contentType); len(m) > 1 {
		cs = strings.ToLower(m[1])
	}
	if utf8.Valid(b) {
		return string(b), ""
	}
	switch cs {
	case "euc-kr", "euckr", "ks_c_5601-1987", "cp949", "windows-949":
		// 표준 라이브러리에는 EUC-KR 디코더가 없다. UTF-8 로 강제하면 깨지므로
		// 호출 측이 원문 바이트를 그대로 볼 수 있게 안내만 남긴다.
		return string(b), "EUC-KR 본문입니다. UTF-8 로 변환이 필요하면 mode=json 의 text 대신 원문을 쓰세요"
	case "iso-8859-1", "latin1", "windows-1252", "cp1252":
		runes := make([]rune, len(b))
		for i, c := range b {
			runes[i] = rune(c)
		}
		return string(runes), ""
	}
	// 잘못된 UTF-8 바이트는 대체 문자로
	return strings.ToValidUTF8(string(b), ""), ""
}

func copyHeader(dst, src http.Header, keys []string) {
	for _, k := range keys {
		if vs, ok := src[k]; ok {
			for _, v := range vs {
				dst.Add(k, v)
			}
		}
	}
}

func setCORS(w http.ResponseWriter) {
	h := w.Header()
	h.Set("Access-Control-Allow-Origin", "*")
	h.Set("Access-Control-Allow-Methods", "GET, HEAD, POST, OPTIONS")
	h.Set("Access-Control-Allow-Headers", "Range, If-Range, X-Proxy-Cookie, X-Proxy-Authorization, X-Tablet-Token, Authorization, Content-Type, X-Requested-With")
	h.Set("Access-Control-Expose-Headers", "Content-Length, Content-Range, Content-Type, X-Final-URL, X-Upstream-Status, X-Truncated")
}

func boolStr(b bool) string {
	if b {
		return "1"
	}
	return "0"
}
