package main

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func postJSON(t *testing.T, url string, body any) (int, map[string]any) {
	t.Helper()
	b, _ := json.Marshal(body)
	resp, err := http.Post(url, "application/json", bytes.NewReader(b))
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	var out map[string]any
	json.NewDecoder(resp.Body).Decode(&out)
	return resp.StatusCode, out
}

func TestDealWatchHTTP(t *testing.T) {
	srv, ts := testServer(t, nil)

	code, out := postJSON(t, ts.URL+"/api/deals/watch?token="+testToken, map[string]any{
		"kind": "product", "url": "https://www.coupang.com/vp/products/7950388322?itemId=1", "name": "테스트 상품",
		"targetPrice": 30000, "targetDropPercent": 10,
	})
	if code != 200 || out["ok"] != true {
		t.Fatalf("%d %v", code, out)
	}
	item := out["item"].(map[string]any)
	if item["productId"] != "7950388322" {
		t.Fatalf("productId %v", item["productId"])
	}

	st := srv.store.Snapshot()
	if len(st.Items) != 1 || st.Items[0].TargetPrice != 30000 || st.Items[0].TargetDropPct != 10 {
		t.Fatalf("저장된 항목 %+v", st.Items)
	}

	code, out = postJSON(t, ts.URL+"/api/deals/unwatch?token="+testToken, map[string]any{"id": item["id"]})
	if code != 200 || out["removed"] != true {
		t.Fatalf("삭제 %d %v", code, out)
	}
	if got := len(srv.store.Snapshot().Items); got != 0 {
		t.Fatalf("삭제 후 %d개", got)
	}
}

func TestDealWatchValidation(t *testing.T) {
	_, ts := testServer(t, nil)
	code, out := postJSON(t, ts.URL+"/api/deals/watch?token="+testToken, map[string]any{"kind": "product"})
	if code != 400 {
		t.Fatalf("URL 없이 %d %v", code, out)
	}
	code, out = postJSON(t, ts.URL+"/api/deals/watch?token="+testToken, map[string]any{"kind": "manual", "name": "x"})
	if code != 400 {
		t.Fatalf("수동 가격 없이 %d %v", code, out)
	}
	code, out = postJSON(t, ts.URL+"/api/deals/watch?token="+testToken, map[string]any{"kind": "keyword"})
	if code != 400 {
		t.Fatalf("검색어 없이 %d %v", code, out)
	}
}

func seedItem(t *testing.T, srv *Server, it *DealItem) {
	t.Helper()
	srv.store.Update(func(st *DealState) { st.Items = append(st.Items, it) })
	if err := srv.store.Flush(); err != nil {
		t.Fatal(err)
	}
}

func TestRecordPriceAlerts(t *testing.T) {
	srv, _ := testServer(t, nil)
	now := time.Now()
	it := &DealItem{ID: "abc123", Kind: "manual", Name: "무선 청소기", URL: "https://example.com/p", TargetPrice: 45000, Enabled: true, CreatedAt: now}
	seedItem(t, srv, it)

	if a := srv.dealer.recordPrice(it, priceResult{Price: 50000}, now); len(a) != 0 {
		t.Fatalf("첫 관측에 알림 %d", len(a))
	}
	alerts := srv.dealer.recordPrice(it, priceResult{Price: 44000}, now.Add(time.Minute))
	kinds := map[string]bool{}
	for _, a := range alerts {
		kinds[a.Kind] = true
		if a.Text == "" {
			t.Fatal("알림 문구 없음")
		}
	}
	if !kinds["target"] {
		t.Fatalf("목표가 알림 없음: %+v", alerts)
	}
	if !kinds["low"] {
		t.Fatalf("최저가 알림 없음: %+v", alerts)
	}

	// 같은 조건 반복 → 6시간 쿨다운
	if a := srv.dealer.recordPrice(it, priceResult{Price: 43000}, now.Add(2*time.Minute)); len(a) != 0 {
		t.Fatalf("쿨다운 무시: %+v", a)
	}

	st := srv.store.Snapshot()
	if len(st.Alerts) < 2 {
		t.Fatalf("알림 저장 %d", len(st.Alerts))
	}
	if got := len(st.History["abc123"]); got != 3 {
		t.Fatalf("가격 이력 %d", got)
	}
	if st.Items[0].LastPrice != 43000 {
		t.Fatalf("LastPrice %d", st.Items[0].LastPrice)
	}
}

func TestRecordPriceDropPercent(t *testing.T) {
	srv, _ := testServer(t, nil)
	now := time.Now()
	it := &DealItem{ID: "drop1", Kind: "manual", Name: "모니터", TargetDropPct: 15, Enabled: true}
	seedItem(t, srv, it)

	srv.dealer.recordPrice(it, priceResult{Price: 100000}, now)
	alerts := srv.dealer.recordPrice(it, priceResult{Price: 80000}, now.Add(time.Hour))
	found := false
	for _, a := range alerts {
		if a.Kind == "drop" {
			found = true
			if a.DropPct < 19.9 || a.DropPct > 20.1 {
				t.Fatalf("급락률 %.1f", a.DropPct)
			}
			if !contains(a.Text, "80,000원") || !contains(a.Text, "100,000원") {
				t.Fatalf("문구 %q", a.Text)
			}
		}
	}
	if !found {
		t.Fatalf("급락 알림 없음: %+v", alerts)
	}
}

func TestRecordPriceKeepsLastPriceForKeywordFinds(t *testing.T) {
	srv, _ := testServer(t, nil)
	now := time.Now()
	it := &DealItem{ID: "kw1", Kind: "keyword", Keyword: "청소기", Enabled: true}
	seedItem(t, srv, it)
	srv.dealer.recordPrice(it, priceResult{Price: 30000, Source: "manual"}, now)
	srv.dealer.recordPrice(it, priceResult{Price: 0, Source: "coupang-api", Finds: []Find{{Name: "x", Price: 1}}}, now.Add(time.Minute))
	if got := srv.store.Snapshot().Items[0].LastPrice; got != 30000 {
		t.Fatalf("Finds 응답이 마지막 가격을 0으로 덮었다: %d", got)
	}
}

func TestManualPriceHTTP(t *testing.T) {
	srv, ts := testServer(t, nil)
	_, out := postJSON(t, ts.URL+"/api/deals/watch?token="+testToken, map[string]any{
		"kind": "manual", "name": "수동 상품", "price": 10000, "targetPrice": 9500,
	})
	id := out["item"].(map[string]any)["id"].(string)

	code, res := postJSON(t, ts.URL+"/api/deals/price?token="+testToken, map[string]any{"id": id, "price": 9000})
	if code != 200 || res["ok"] != true {
		t.Fatalf("%d %v", code, res)
	}
	srv.store.View(func(st *DealState) {
		if st.Items[0].ManualPrice != 9000 || st.Items[0].LastPrice != 9000 {
			t.Fatalf("수동 가격 %+v", st.Items[0])
		}
	})
	if alerts, _ := res["alerts"].([]any); len(alerts) == 0 {
		t.Fatalf("목표가 알림 없음: %v", res)
	}
}

func TestStorePersistence(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "deals.json")
	st := NewStore(path)
	if err := st.Load(); err == nil {
		t.Fatal("없는 파일인데 Load 성공")
	}
	st.Update(func(s *DealState) {
		s.Items = append(s.Items, &DealItem{ID: "p1", Kind: "product", Name: "상품", Enabled: true})
		s.History["p1"] = []PricePoint{{At: time.Now(), Price: 1000}}
	})
	if err := st.Flush(); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(path); err != nil {
		t.Fatal(err)
	}
	st2 := NewStore(path)
	if err := st2.Load(); err != nil {
		t.Fatal(err)
	}
	snap := st2.Snapshot()
	if len(snap.Items) != 1 || snap.Items[0].Name != "상품" {
		t.Fatalf("복원 %+v", snap.Items)
	}
	if len(snap.History["p1"]) != 1 {
		t.Fatalf("이력 복원 %+v", snap.History)
	}
	// 파일 권한 600
	info, _ := os.Stat(path)
	if info.Mode().Perm() != 0o600 {
		t.Fatalf("권한 %v", info.Mode().Perm())
	}
}

func TestDealCheckEndpointStartsJob(t *testing.T) {
	srv, ts := testServer(t, nil)
	srv.dealer.cfg.DealScrape = false
	code, out := postJSON(t, ts.URL+"/api/deals/check?token="+testToken, map[string]any{})
	if code != 202 {
		t.Fatalf("%d %v", code, out)
	}
	deadline := time.Now().Add(3 * time.Second)
	for time.Now().Before(deadline) {
		if !srv.dealer.Job().Running {
			return
		}
		time.Sleep(50 * time.Millisecond)
	}
	t.Fatal("검사 작업이 끝나지 않음")
}

func TestWonFormat(t *testing.T) {
	cases := map[int64]string{0: "-", 900: "900원", 12900: "12,900원", 1234567: "1,234,567원"}
	for in, want := range cases {
		if got := won(in); got != want {
			t.Fatalf("won(%d)=%q want %q", in, got, want)
		}
	}
}

func contains(s, sub string) bool { return bytes.Contains([]byte(s), []byte(sub)) }

func TestDealCheckWithOfficialAPI(t *testing.T) {
	api := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		auth := r.Header.Get("Authorization")
		if !strings.HasPrefix(auth, "CEA algorithm=HmacSHA256, access-key=ak, signed-date=") {
			w.WriteHeader(401)
			return
		}
		if strings.Contains(auth, "signature= ") {
			w.WriteHeader(401)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		switch {
		case strings.Contains(r.URL.Path, "/products/goldbox"):
			io.WriteString(w, `{"rCode":"0","data":{"productData":[
			  {"productId":"111","productName":"골드박스 청소기","productPrice":19900,"productBasePrice":39900,"productUrl":"https://www.coupang.com/vp/products/111"},
			  {"productId":"222","productName":"골드박스 이어폰","productPrice":9900,"productBasePrice":19900,"productUrl":"https://www.coupang.com/vp/products/222"}]}}`)
		case strings.Contains(r.URL.Path, "/products/search"):
			io.WriteString(w, `{"rCode":"0","data":{"productData":[
			  {"productId":"7950388322","productName":"감시 상품","productPrice":28000,"productUrl":"https://www.coupang.com/vp/products/7950388322"}]}}`)
		default:
			w.WriteHeader(404)
		}
	}))
	defer api.Close()

	srv, ts := testServer(t, func(c *Config) {
		c.CoupangAccess = "ak"
		c.CoupangSecret = "sk"
		c.CoupangBase = api.URL
		c.CoupangPerHour = 10
		c.ProxyAllowPrivate = true
		c.DealScrape = false
	})
	code, _ := postJSON(t, ts.URL+"/api/deals/watch?token="+testToken, map[string]any{
		"kind": "product", "url": "https://www.coupang.com/vp/products/7950388322", "name": "감시 상품", "targetPrice": 30000,
	})
	if code != 200 {
		t.Fatalf("watch %d", code)
	}

	deadline := time.Now().Add(5 * time.Second)
	srv.dealer.CheckAsync("test")
	for time.Now().Before(deadline) {
		if !srv.dealer.Job().Running {
			break
		}
		time.Sleep(30 * time.Millisecond)
	}
	if srv.dealer.Job().Running {
		t.Fatal("검사가 끝나지 않음")
	}

	_, body := get(t, ts.URL+"/api/deals?token="+testToken, nil)
	var res struct {
		Items []DealItem     `json:"items"`
		Finds []Find         `json:"finds"`
		Job   map[string]any `json:"job"`
	}
	if err := json.Unmarshal([]byte(body), &res); err != nil {
		t.Fatal(err)
	}
	if len(res.Finds) != 2 {
		t.Fatalf("골드박스 finds %d: %s", len(res.Finds), body)
	}
	if res.Finds[0].Price != 19900 || res.Finds[0].DiscountPct < 50 {
		t.Fatalf("골드박스 파싱 %+v", res.Finds[0])
	}
	if len(res.Items) != 1 || res.Items[0].LastPrice != 28000 || res.Items[0].LastSource != "coupang-api" {
		t.Fatalf("감시 상품 %+v", res.Items)
	}
	if len(srv.store.Snapshot().Alerts) == 0 {
		t.Fatal("목표가(30000) 알림이 없다")
	}
	if srv.store.Snapshot().APICount < 2 {
		t.Fatalf("API 호출 예산 기록 %d", srv.store.Snapshot().APICount)
	}
}
