package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"syscall"
	"time"
)

// Fetcher 는 바깥으로 나가는 모든 요청의 유일한 통로다.
// - 공개 터널에 열린 서버이므로 SSRF(사설망 접근) 를 막는다.
// - PROXY_ALLOW 가 있으면 그 도메인(서브도메인 포함)만 허용한다.
// - 포트는 기본 80/443 만(프록시 용도), 필요하면 PROXY_EXTRA_PORTS 로 추가.
type Fetcher struct {
	client       *http.Client
	allow        []string
	allowPrivate bool
	ports        map[string]bool
}

func NewFetcher(cfg Config) *Fetcher {
	f := &Fetcher{
		allow:        cfg.ProxyAllow,
		allowPrivate: cfg.ProxyAllowPrivate,
		ports:        map[string]bool{"80": true, "443": true},
	}
	for _, p := range cfg.ProxyExtraPorts {
		f.ports[strconv.Itoa(p)] = true
	}
	dialer := &net.Dialer{
		Timeout:   10 * time.Second,
		KeepAlive: 30 * time.Second,
		Control:   f.control,
	}
	tr := &http.Transport{
		Proxy:                 nil, // 환경변수 프록시를 타지 않는다(집 IP 로 나가야 함)
		DialContext:           dialer.DialContext,
		TLSHandshakeTimeout:   10 * time.Second,
		ResponseHeaderTimeout: 40 * time.Second,
		ExpectContinueTimeout: 2 * time.Second,
		IdleConnTimeout:       60 * time.Second,
		MaxIdleConns:          16,
		MaxIdleConnsPerHost:   4,
		ForceAttemptHTTP2:     true,
	}
	f.client = &http.Client{
		Transport: tr,
		Timeout:   0, // 요청별 context 로 제한
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			if len(via) >= 5 {
				return errors.New("리다이렉트가 5회를 넘었습니다")
			}
			return f.validate(req.URL)
		},
	}
	return f
}

// control 은 DNS 해석이 끝난 실제 접속 주소를 검사한다(리바인딩 방어).
func (f *Fetcher) control(network, address string, c syscall.RawConn) error {
	host, port, err := net.SplitHostPort(address)
	if err != nil {
		return err
	}
	if !f.allowPrivate && !f.ports[port] {
		return fmt.Errorf("허용되지 않은 포트 %s", port)
	}
	ip := net.ParseIP(strings.Trim(host, "[]"))
	if ip == nil {
		return fmt.Errorf("주소 해석 실패: %s", host)
	}
	if f.allowPrivate {
		return nil
	}
	if isBlockedIP(ip) {
		return fmt.Errorf("사설/내부 주소로는 나갈 수 없습니다: %s", ip)
	}
	return nil
}

func isBlockedIP(ip net.IP) bool {
	if ip.IsLoopback() || ip.IsPrivate() || ip.IsUnspecified() ||
		ip.IsLinkLocalUnicast() || ip.IsLinkLocalMulticast() || ip.IsMulticast() {
		return true
	}
	if v4 := ip.To4(); v4 != nil {
		switch {
		case v4[0] == 0: // 0.0.0.0/8
			return true
		case v4[0] == 100 && v4[1] >= 64 && v4[1] <= 127: // CGNAT 100.64/10
			return true
		case v4[0] == 192 && v4[1] == 0 && v4[2] == 0: // 192.0.0.0/24
			return true
		case v4[0] == 198 && (v4[1] == 18 || v4[1] == 19): // 198.18/15
			return true
		case v4[0] >= 240: // 240/4 + 브로드캐스트
			return true
		}
	}
	if v6 := ip.To16(); v6 != nil && ip.To4() == nil {
		if v6[0]&0xfe == 0xfc { // fc00::/7
			return true
		}
	}
	return false
}

// validate 는 요청 전에 URL 자체를 검사한다.
func (f *Fetcher) validate(u *url.URL) error {
	if u == nil {
		return errors.New("URL 이 없습니다")
	}
	if u.Scheme != "http" && u.Scheme != "https" {
		return fmt.Errorf("http/https 만 허용합니다 (%s)", u.Scheme)
	}
	if u.Hostname() == "" {
		return errors.New("호스트가 없습니다")
	}
	if u.User != nil {
		return errors.New("URL 에 사용자 정보를 넣을 수 없습니다")
	}
	if len(u.String()) > 4096 {
		return errors.New("URL 이 너무 깁니다")
	}
	host := strings.ToLower(strings.TrimSuffix(u.Hostname(), "."))
	if ip := net.ParseIP(host); ip != nil && !f.allowPrivate && isBlockedIP(ip) {
		return errors.New("사설/내부 주소는 허용하지 않습니다")
	}
	if host == "localhost" || strings.HasSuffix(host, ".localhost") || strings.HasSuffix(host, ".local") || strings.HasSuffix(host, ".internal") {
		if !f.allowPrivate {
			return errors.New("내부 호스트 이름은 허용하지 않습니다")
		}
	}
	if len(f.allow) > 0 && !hostAllowed(host, f.allow) {
		return fmt.Errorf("허용 목록에 없는 도메인입니다: %s", host)
	}
	return nil
}

func hostAllowed(host string, allow []string) bool {
	host = strings.ToLower(strings.TrimSuffix(host, "."))
	for _, a := range allow {
		a = strings.ToLower(strings.TrimSpace(a))
		if a == "" {
			continue
		}
		if a == "*" {
			return true
		}
		a = strings.TrimPrefix(a, ".")
		if host == a || strings.HasSuffix(host, "."+a) {
			return true
		}
	}
	return false
}

type FetchOptions struct {
	Method  string
	Headers http.Header
	Timeout time.Duration
}

func (f *Fetcher) newRequest(ctx context.Context, rawURL string, opt FetchOptions) (*http.Request, *url.URL, error) {
	u, err := url.Parse(strings.TrimSpace(rawURL))
	if err != nil {
		return nil, nil, fmt.Errorf("URL 형식 오류: %w", err)
	}
	if err := f.validate(u); err != nil {
		return nil, nil, err
	}
	method := opt.Method
	if method == "" {
		method = http.MethodGet
	}
	req, err := http.NewRequestWithContext(ctx, method, u.String(), nil)
	if err != nil {
		return nil, nil, err
	}
	for k, vs := range opt.Headers {
		for _, v := range vs {
			req.Header.Add(k, v)
		}
	}
	if req.Header.Get("User-Agent") == "" {
		req.Header.Set("User-Agent", defaultUA)
	}
	return req, u, nil
}

func (f *Fetcher) Do(req *http.Request) (*http.Response, error) {
	return f.client.Do(req)
}

// GetText 는 최대 max 바이트만 읽어 본문을 돌려준다(text/json 모드).
func (f *Fetcher) GetText(ctx context.Context, rawURL string, max int64, opt FetchOptions) (body []byte, truncated bool, resp *http.Response, err error) {
	if opt.Timeout <= 0 {
		opt.Timeout = 30 * time.Second
	}
	ctx, cancel := context.WithTimeout(ctx, opt.Timeout)
	defer cancel()
	req, _, err := f.newRequest(ctx, rawURL, opt)
	if err != nil {
		return nil, false, nil, err
	}
	req.Header.Set("Accept-Encoding", "identity")
	resp, err = f.client.Do(req)
	if err != nil {
		return nil, false, nil, err
	}
	defer resp.Body.Close()
	limited := io.LimitReader(resp.Body, max+1)
	body, err = io.ReadAll(limited)
	if err != nil {
		return nil, false, resp, err
	}
	if int64(len(body)) > max {
		body = body[:max]
		truncated = true
	}
	return body, truncated, resp, nil
}

const defaultUA = "Mozilla/5.0 (Linux; Android 14; SM-X710) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
