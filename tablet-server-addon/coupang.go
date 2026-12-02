package main

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
)

// ── 쿠팡 파트너스 공식 API (HMAC-SHA256 CEA 서명) ─────────────────
// 서명 = HMAC-SHA256(secret, signedDate + method + path + query)
// Authorization: CEA algorithm=HmacSHA256, access-key=…, signed-date=…, signature=…
type CoupangClient struct {
	access  string
	secret  string
	partner string
	base    string
	f       *Fetcher
}

func (c *CoupangClient) Sign(method, path, query string, now time.Time) string {
	dt := now.UTC().Format("060102T150405Z")
	msg := dt + method + path + query
	mac := hmac.New(sha256.New, []byte(c.secret))
	mac.Write([]byte(msg))
	sig := hex.EncodeToString(mac.Sum(nil))
	return fmt.Sprintf("CEA algorithm=HmacSHA256, access-key=%s, signed-date=%s, signature=%s", c.access, dt, sig)
}

func (c *CoupangClient) do(ctx context.Context, path string, vals url.Values) ([]byte, error) {
	c.base = strings.TrimRight(c.base, "/")
	query := vals.Encode()
	full := c.base + path + "?" + query
	if len(full) > 4096 {
		return nil, errors.New("요청 URL 이 너무 깁니다")
	}
	u, err := url.Parse(full)
	if err != nil {
		return nil, err
	}
	if err := c.f.validate(u); err != nil {
		return nil, err
	}
	ctx, cancel := context.WithTimeout(ctx, 20*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, u.String(), nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", c.Sign(http.MethodGet, path, query, time.Now()))
	req.Header.Set("Accept", "application/json")
	req.Header.Set("Content-Type", "application/json;charset=UTF-8")
	req.Header.Set("User-Agent", "tablet-server-addon/"+version)
	resp, err := c.f.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	body, err := readLimited(resp.Body, 4<<20)
	if err != nil {
		return nil, err
	}
	if resp.StatusCode != 200 {
		return nil, fmt.Errorf("쿠팡 API HTTP %d: %s", resp.StatusCode, truncate(strings.TrimSpace(string(body)), 200))
	}
	return body, nil
}

type flexStr string

func (f *flexStr) UnmarshalJSON(b []byte) error {
	s := strings.TrimSpace(string(b))
	s = strings.Trim(s, `"`)
	*f = flexStr(s)
	return nil
}

type flexInt int64

func (f *flexInt) UnmarshalJSON(b []byte) error {
	s := strings.TrimSpace(string(b))
	s = strings.Trim(s, `"`)
	s = strings.ReplaceAll(s, ",", "")
	if s == "" || s == "null" {
		*f = 0
		return nil
	}
	// "12,900원" 같은 값 방어
	s = strings.TrimSuffix(strings.TrimSpace(s), "원")
	if n, err := strconv.ParseInt(s, 10, 64); err == nil {
		*f = flexInt(n)
		return nil
	}
	if fl, err := strconv.ParseFloat(s, 64); err == nil {
		*f = flexInt(int64(fl))
		return nil
	}
	*f = 0
	return nil
}

type CProduct struct {
	ProductID string `json:"productId"`
	Name      string `json:"name"`
	Price     int64  `json:"price"`
	BasePrice int64  `json:"basePrice,omitempty"`
	Image     string `json:"image,omitempty"`
	URL       string `json:"url,omitempty"`
	IsRocket  bool   `json:"isRocket,omitempty"`
	Keyword   string `json:"keyword,omitempty"`
}

type apiProduct struct {
	ProductID    flexStr `json:"productId"`
	ProductName  string  `json:"productName"`
	ProductPrice flexInt `json:"productPrice"`
	BasePrice    flexInt `json:"productBasePrice"`
	OriginPrice  flexInt `json:"originPrice"`
	ProductImage string  `json:"productImage"`
	ProductURL   string  `json:"productUrl"`
	IsRocket     bool    `json:"isRocket"`
	Keyword      string  `json:"keyword"`
}

type apiEnvelope struct {
	RCode    flexStr `json:"rCode"`
	RMessage string  `json:"rMessage"`
	Code     flexStr `json:"code"`
	Message  string  `json:"message"`
	Data     struct {
		ProductData []apiProduct `json:"productData"`
	} `json:"data"`
}

func (c *CoupangClient) search(ctx context.Context, keyword string, limit int) ([]CProduct, error) {
	if limit < 1 || limit > 10 {
		limit = 10
	}
	vals := url.Values{"keyword": {keyword}, "limit": {strconv.Itoa(limit)}}
	body, err := c.do(ctx, "/v2/providers/affiliate_open_api/apis/openapi/v1/products/search", vals)
	if err != nil {
		return nil, err
	}
	return parseAPIProducts(body)
}

func (c *CoupangClient) Search(ctx context.Context, keyword string, limit int) ([]CProduct, error) {
	return c.search(ctx, keyword, limit)
}

func (c *CoupangClient) Goldbox(ctx context.Context, limit int) ([]CProduct, error) {
	if limit < 1 || limit > 50 {
		limit = 50
	}
	vals := url.Values{"limit": {strconv.Itoa(limit)}}
	if c.partner != "" {
		vals.Set("subId", c.partner)
	}
	body, err := c.do(ctx, "/v2/providers/affiliate_open_api/apis/openapi/v1/products/goldbox", vals)
	if err != nil {
		return nil, err
	}
	return parseAPIProducts(body)
}

func parseAPIProducts(body []byte) ([]CProduct, error) {
	var env apiEnvelope
	if err := json.Unmarshal(body, &env); err != nil {
		return nil, fmt.Errorf("쿠팡 응답 해석 실패: %w", err)
	}
	if rc := strings.TrimSpace(string(env.RCode)); rc != "" && rc != "0" {
		return nil, fmt.Errorf("쿠팡 API 오류 rCode=%s %s", rc, env.RMessage)
	}
	if strings.TrimSpace(string(env.RCode)) == "" && strings.TrimSpace(string(env.Code)) != "" {
		return nil, fmt.Errorf("쿠팡 API 오류 code=%s %s", env.Code, env.Message)
	}
	var out []CProduct
	for _, p := range env.Data.ProductData {
		base := int64(p.BasePrice)
		if base == 0 {
			base = int64(p.OriginPrice)
		}
		out = append(out, CProduct{
			ProductID: string(p.ProductID),
			Name:      strings.TrimSpace(p.ProductName),
			Price:     int64(p.ProductPrice),
			BasePrice: base,
			Image:     p.ProductImage,
			URL:       p.ProductURL,
			IsRocket:  p.IsRocket,
			Keyword:   p.Keyword,
		})
	}
	return out, nil
}

// ── 상품 페이지 스크랩(공식 키가 없을 때의 보조 수단) ─────────────
type PriceCandidate struct {
	Pattern string `json:"pattern"`
	Value   int64  `json:"value"`
}

type Scraped struct {
	ProductID  string
	Name       string
	Price      int64
	BasePrice  int64
	Image      string
	FinalURL   string
	Status     int
	Bytes      int
	Blocked    bool
	Candidates []PriceCandidate
}

var errBlocked = errors.New("쿠팡이 자동 접근을 차단했습니다(집 IP 에서도 차단될 수 있음)")

var (
	reProductID = regexp.MustCompile(`/(?:vp/)?products/(\d{5,})`)
	rePIDQuery  = regexp.MustCompile(`[?&](?:productId|itemId)=(\d{5,})`)

	reSalePrice  = regexp.MustCompile(`(?i)"(?:salePrice|finalPrice|discountPrice|couponPrice|productPrice)"\s*:\s*"?([0-9]{3,9})`)
	rePriceField = regexp.MustCompile(`(?i)"price"\s*:\s*"?([0-9]{3,9})`)
	rePriceClass = regexp.MustCompile(`(?i)class="[^"]*(?:price-value|total-price|final-price|sales-price)[^"]*"[^>]*>\s*([0-9][0-9,]{2,11})`)
	reMetaPrice  = regexp.MustCompile(`(?i)(?:property|name)="(?:product:price:amount|og:price:amount)"[^>]*content="([0-9.,]+)"`)
	reMetaPrice2 = regexp.MustCompile(`(?i)content="([0-9.,]+)"[^>]*(?:property|name)="(?:product:price:amount|og:price:amount)"`)
	reWon        = regexp.MustCompile(`([0-9][0-9,]{3,11})\s*원`)

	reOriginPrice = regexp.MustCompile(`(?i)"(?:originPrice|basePrice|listPrice|originalPrice)"\s*:\s*"?([0-9]{3,9})`)
	reOriginClass = regexp.MustCompile(`(?i)class="[^"]*(?:origin-price|list-price|base-price)[^"]*"[^>]*>\s*([0-9][0-9,]{2,11})`)

	reTitle  = regexp.MustCompile(`(?is)<title[^>]*>(.*?)</title>`)
	reOGT    = regexp.MustCompile(`(?i)<meta[^>]+property="og:title"[^>]+content="([^"]*)"`)
	reOGI    = regexp.MustCompile(`(?i)<meta[^>]+property="og:image"[^>]+content="([^"]*)"`)
	reLDJSON = regexp.MustCompile(`(?is)<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>`)

	reBlocked = []string{"access denied", "자동화된 접근", "비정상적인 접근", "로봇이 아닙니다", "captcha", "요청이 차단되었습니다"}
)

func extractProductID(s string) string {
	if m := reProductID.FindStringSubmatch(s); len(m) > 1 {
		return m[1]
	}
	if m := rePIDQuery.FindStringSubmatch(s); len(m) > 1 {
		return m[1]
	}
	return ""
}

func parseKRW(s string) int64 {
	s = strings.TrimSpace(s)
	s = strings.Trim(s, `"`)
	s = strings.ReplaceAll(s, ",", "")
	s = strings.ReplaceAll(s, " ", "")
	s = strings.TrimSuffix(s, "원")
	if strings.Contains(s, ".") {
		if f, err := strconv.ParseFloat(s, 64); err == nil {
			return int64(f)
		}
		return 0
	}
	n, _ := strconv.ParseInt(s, 10, 64)
	return n
}

func plausiblePrice(v int64) bool { return v >= 100 && v <= 100_000_000 }

func firstPlausible(re *regexp.Regexp, body string, label string) (PriceCandidate, bool) {
	for _, m := range re.FindAllStringSubmatch(body, 6) {
		if len(m) < 2 {
			continue
		}
		if v := parseKRW(m[1]); plausiblePrice(v) {
			return PriceCandidate{Pattern: label, Value: v}, true
		}
	}
	return PriceCandidate{}, false
}

func mostCommonWon(body string) (PriceCandidate, bool) {
	counts := map[int64]int{}
	for _, m := range reWon.FindAllStringSubmatch(body, 200) {
		if len(m) < 2 {
			continue
		}
		v := parseKRW(m[1])
		if v >= 1000 && v <= 100_000_000 {
			counts[v]++
		}
	}
	best, n := int64(0), 0
	for v, c := range counts {
		if c > n || (c == n && v < best) {
			best, n = v, c
		}
	}
	if best == 0 {
		return PriceCandidate{}, false
	}
	return PriceCandidate{Pattern: "원 표기 최빈값", Value: best}, true
}

func parseCoupangHTML(body []byte, finalURL string) (*Scraped, error) {
	s := string(body)
	sc := &Scraped{FinalURL: finalURL, ProductID: extractProductID(finalURL)}
	low := strings.ToLower(s)
	if strings.Contains(low, "<title>access denied</title>") {
		sc.Blocked = true
		return sc, errBlocked
	}
	for _, b := range reBlocked {
		if strings.Contains(low, strings.ToLower(b)) {
			sc.Blocked = true
			return sc, errBlocked
		}
	}

	// JSON-LD 우선
	for _, m := range reLDJSON.FindAllStringSubmatch(s, 4) {
		var v any
		if err := json.Unmarshal([]byte(strings.TrimSpace(m[1])), &v); err != nil {
			continue
		}
		if name, price, img := walkJSONLD(v); price > 0 && plausiblePrice(price) {
			sc.Price = price
			sc.Name = name
			sc.Image = img
			sc.Candidates = append(sc.Candidates, PriceCandidate{Pattern: "JSON-LD", Value: price})
			break
		}
	}

	if sc.Price == 0 {
		for _, c := range []struct {
			re    *regexp.Regexp
			label string
		}{
			{reSalePrice, "salePrice"},
			{rePriceClass, "price-class"},
			{reMetaPrice, "meta"},
			{reMetaPrice2, "meta"},
			{rePriceField, "price"},
		} {
			if c, ok := firstPlausible(c.re, s, c.label); ok {
				sc.Price = c.Value
				sc.Candidates = append(sc.Candidates, c)
				break
			}
		}
	}
	if sc.Price == 0 {
		if c, ok := mostCommonWon(s); ok {
			sc.Price = c.Value
			sc.Candidates = append(sc.Candidates, c)
		}
	}
	if sc.Price == 0 {
		return sc, errors.New("상품 페이지에서 가격을 찾지 못했습니다(구조 변경 또는 차단)")
	}
	for _, c := range []struct {
		re    *regexp.Regexp
		label string
	}{{reOriginPrice, "originPrice"}, {reOriginClass, "origin-class"}} {
		if c, ok := firstPlausible(c.re, s, c.label); ok && c.Value > sc.Price {
			sc.BasePrice = c.Value
			break
		}
	}
	if sc.Name == "" {
		if m := reOGT.FindStringSubmatch(s); len(m) > 1 {
			sc.Name = htmlUnescape(m[1])
		} else if m := reTitle.FindStringSubmatch(s); len(m) > 1 {
			sc.Name = htmlUnescape(strings.TrimSpace(m[1]))
		}
		sc.Name = strings.TrimSpace(sc.Name)
		sc.Name = strings.TrimSpace(strings.TrimSuffix(sc.Name, "| 쿠팡"))
		sc.Name = strings.TrimSpace(strings.TrimSuffix(sc.Name, "- 쿠팡"))
	}
	if sc.Image == "" {
		if m := reOGI.FindStringSubmatch(s); len(m) > 1 {
			sc.Image = htmlUnescape(m[1])
		}
	}
	return sc, nil
}

func walkJSONLD(v any, depth ...int) (name string, price int64, image string) {
	d := 0
	if len(depth) > 0 {
		d = depth[0]
	}
	if d > 4 {
		return
	}
	switch t := v.(type) {
	case map[string]any:
		if n, ok := t["name"].(string); ok && name == "" {
			name = n
		}
		if im, ok := t["image"].(string); ok && image == "" {
			image = im
		}
		if p, ok := t["price"]; ok {
			switch pv := p.(type) {
			case string:
				price = parseKRW(pv)
			case float64:
				price = int64(pv)
			case json.Number:
				price, _ = pv.Int64()
			}
		}
		if price == 0 {
			for _, key := range []string{"offers", "lowPrice"} {
				if ov, ok := t[key]; ok {
					_, p2, _ := walkJSONLD(ov, d+1)
					if p2 > 0 {
						price = p2
					}
				}
			}
		}
	case []any:
		for _, it := range t {
			n, p, im := walkJSONLD(it, d+1)
			if name == "" {
				name = n
			}
			if image == "" {
				image = im
			}
			if price == 0 {
				price = p
			}
		}
	}
	return
}

func htmlUnescape(s string) string {
	r := strings.NewReplacer("&amp;", "&", "&lt;", "<", "&gt;", ">", "&quot;", `"`, "&#39;", "'", "&#x27;", "'")
	return strings.TrimSpace(r.Replace(s))
}

// FetchProductPage 는 쿠팡 상품 페이지를 집 IP 로 받아 가격을 뽑는다.
func (d *Dealer) FetchProductPage(ctx context.Context, rawURL string) (*Scraped, error) {
	u, err := url.Parse(strings.TrimSpace(rawURL))
	if err != nil || u.Host == "" {
		return nil, errors.New("상품 URL 형식 오류")
	}
	if !isCoupangHost(u.Hostname()) {
		return nil, errors.New("쿠팡 도메인만 지원합니다")
	}
	if id := extractProductID(rawURL); id != "" {
		u, _ = url.Parse("https://www.coupang.com/vp/products/" + id)
	}
	if err := d.f.validate(u); err != nil {
		return nil, err
	}
	h := http.Header{}
	h.Set("User-Agent", defaultUA)
	h.Set("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8")
	h.Set("Accept-Language", "ko-KR,ko;q=0.9,en;q=0.6")
	h.Set("Referer", "https://www.coupang.com/")
	h.Set("Upgrade-Insecure-Requests", "1")
	body, truncated, resp, err := d.f.GetText(ctx, u.String(), 4<<20, FetchOptions{Headers: h, Timeout: 35 * time.Second})
	_ = truncated
	if err != nil {
		return nil, fmt.Errorf("상품 페이지 요청 실패: %w", err)
	}
	final := resp.Request.URL.String()
	sc := &Scraped{FinalURL: final, Status: resp.StatusCode, Bytes: len(body)}
	if resp.StatusCode == 403 || resp.StatusCode == 429 {
		sc.Blocked = true
		return sc, fmt.Errorf("%w (HTTP %d)", errBlocked, resp.StatusCode)
	}
	parsed, perr := parseCoupangHTML(body, final)
	parsed.Status = resp.StatusCode
	parsed.Bytes = len(body)
	if perr != nil {
		return parsed, perr
	}
	return parsed, nil
}

func isCoupangHost(host string) bool {
	host = strings.ToLower(host)
	return host == "coupang.com" || strings.HasSuffix(host, ".coupang.com")
}

// Probe 는 UI 진단용 — 차단 여부와 가격 후보를 그대로 보여준다.
func (d *Dealer) Probe(ctx context.Context, rawURL string) (*Scraped, error) {
	return d.FetchProductPage(ctx, rawURL)
}

// SearchScrape 는 검색 결과에서 상품 ID 를 모아 상위 몇 개의 가격을 확인한다.
func (d *Dealer) SearchScrape(ctx context.Context, keyword string, limit int) ([]Find, error) {
	if limit < 1 || limit > 8 {
		limit = 5
	}
	surl := "https://www.coupang.com/np/search?q=" + url.QueryEscape(keyword) + "&sorter=saleCountDesc"
	h := http.Header{}
	h.Set("User-Agent", defaultUA)
	h.Set("Accept-Language", "ko-KR,ko;q=0.9")
	body, _, resp, err := d.f.GetText(ctx, surl, 4<<20, FetchOptions{Headers: h, Timeout: 35 * time.Second})
	if err != nil {
		return nil, err
	}
	if resp.StatusCode == 403 || resp.StatusCode == 429 {
		return nil, fmt.Errorf("%w (HTTP %d)", errBlocked, resp.StatusCode)
	}
	ids := extractProductIDs(string(body), 10)
	if len(ids) == 0 {
		return nil, errors.New("검색 결과에서 상품을 찾지 못했습니다")
	}
	var finds []Find
	for i, id := range ids {
		if len(finds) >= limit || i >= 6 {
			break
		}
		time.Sleep(1200 * time.Millisecond)
		sc, err := d.FetchProductPage(ctx, "https://www.coupang.com/vp/products/"+id)
		if err != nil || sc == nil || sc.Price <= 0 {
			continue
		}
		finds = append(finds, Find{
			At: time.Now().In(KST), ProductID: id, Name: sc.Name, Price: sc.Price,
			BasePrice: sc.BasePrice, DiscountPct: pct(sc.BasePrice, sc.Price),
			URL: "https://www.coupang.com/vp/products/" + id, Image: sc.Image,
			Source: "scrape", Keyword: keyword,
		})
	}
	if len(finds) == 0 {
		return nil, errors.New("상품 페이지 가격을 하나도 읽지 못했습니다")
	}
	sort.Slice(finds, func(i, j int) bool { return finds[i].DiscountPct > finds[j].DiscountPct })
	return finds, nil
}

func extractProductIDs(body string, n int) []string {
	seen := map[string]bool{}
	var out []string
	for _, m := range reProductID.FindAllStringSubmatch(body, 200) {
		id := m[1]
		if seen[id] {
			continue
		}
		seen[id] = true
		out = append(out, id)
		if len(out) >= n {
			break
		}
	}
	return out
}
