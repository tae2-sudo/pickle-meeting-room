package main

import (
	"bytes"
	"context"
	"crypto/sha1"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os/exec"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

// ── 데이터 모델 ─────────────────────────────────────────────────
type DealItem struct {
	ID            string    `json:"id"`
	Kind          string    `json:"kind"` // product | keyword | manual
	URL           string    `json:"url,omitempty"`
	ProductID     string    `json:"productId,omitempty"`
	Keyword       string    `json:"keyword,omitempty"`
	Name          string    `json:"name"`
	TargetPrice   int64     `json:"targetPrice,omitempty"`
	TargetDropPct float64   `json:"targetDropPercent,omitempty"`
	Enabled       bool      `json:"enabled"`
	ManualPrice   int64     `json:"manualPrice,omitempty"`
	CreatedAt     time.Time `json:"createdAt"`
	LastPrice     int64     `json:"lastPrice,omitempty"`
	LastChecked   time.Time `json:"lastChecked,omitempty"`
	LastError     string    `json:"lastError,omitempty"`
	LastSource    string    `json:"lastSource,omitempty"`
	Image         string    `json:"image,omitempty"`
	Note          string    `json:"note,omitempty"`
}

type PricePoint struct {
	At     time.Time `json:"at"`
	Price  int64     `json:"price,omitempty"`
	Source string    `json:"source,omitempty"`
	Note   string    `json:"note,omitempty"`
}

type Alert struct {
	At        time.Time `json:"at"`
	ItemID    string    `json:"itemId"`
	Name      string    `json:"name"`
	URL       string    `json:"url"`
	Kind      string    `json:"kind"` // target | drop | low
	Price     int64     `json:"price"`
	PrevPrice int64     `json:"prevPrice,omitempty"`
	LowPrice  int64     `json:"lowPrice,omitempty"`
	DropPct   float64   `json:"dropPercent,omitempty"`
	Text      string    `json:"text"`
}

type Find struct {
	At          time.Time `json:"at"`
	ProductID   string    `json:"productId"`
	Name        string    `json:"name"`
	Price       int64     `json:"price"`
	PrevPrice   int64     `json:"prevPrice,omitempty"`
	BasePrice   int64     `json:"basePrice,omitempty"`
	DiscountPct float64   `json:"discountPercent,omitempty"`
	DropPct     float64   `json:"dropPercent,omitempty"`
	URL         string    `json:"url"`
	Image       string    `json:"image,omitempty"`
	Source      string    `json:"source"`
	Keyword     string    `json:"keyword,omitempty"`
}

type DealState struct {
	Version   int                     `json:"version"`
	Items     []*DealItem             `json:"items"`
	History   map[string][]PricePoint `json:"history"`
	Alerts    []Alert                 `json:"alerts"`
	Finds     []Find                  `json:"finds"`
	FindPrev  map[string]int64        `json:"findPrev"`
	LastAlert map[string]time.Time    `json:"lastAlert"`
	LastRun   time.Time               `json:"lastRun"`
	LastNote  string                  `json:"lastNote"`
	APICount  int                     `json:"apiCount"`
	APIHour   time.Time               `json:"apiHour"`
	UpdatedAt time.Time               `json:"updatedAt"`
}

type DealJob struct {
	Running    bool      `json:"running"`
	Trigger    string    `json:"trigger,omitempty"`
	StartedAt  time.Time `json:"startedAt,omitempty"`
	FinishedAt time.Time `json:"finishedAt,omitempty"`
	Total      int       `json:"total"`
	Done       int       `json:"done"`
	OK         int       `json:"ok"`
	Failed     int       `json:"failed"`
	Note       string    `json:"note,omitempty"`
}

// ── Dealer ─────────────────────────────────────────────────────
type Dealer struct {
	cfg     Config
	store   *Store
	f       *Fetcher
	coupang *CoupangClient
	log     *log.Logger

	runMu   sync.Mutex
	job     DealJob
	jobMu   sync.Mutex
	stop    chan struct{}
	lastRun time.Time
}

func NewDealer(cfg Config, st *Store, f *Fetcher, lg *log.Logger) *Dealer {
	d := &Dealer{cfg: cfg, store: st, f: f, log: lg, stop: make(chan struct{})}
	if cfg.CoupangAccess != "" && cfg.CoupangSecret != "" {
		d.coupang = &CoupangClient{
			access: cfg.CoupangAccess, secret: cfg.CoupangSecret,
			partner: cfg.CoupangPartner, base: cfg.CoupangBase, f: f,
		}
	}
	return d
}

func (d *Dealer) HasOfficialAPI() bool { return d.coupang != nil }

func (d *Dealer) Start() {
	interval := d.cfg.DealInterval
	if interval < 10*time.Minute {
		interval = 10 * time.Minute
	}
	go func() {
		// 시작 직후 한 번은 조용히 쉬고, 이후 주기적으로.
		t := time.NewTimer(2 * time.Minute)
		defer t.Stop()
		for {
			select {
			case <-d.stop:
				return
			case <-t.C:
			}
			if d.shouldRun() {
				d.Run(context.Background(), "schedule")
			}
			t.Reset(interval)
		}
	}()
}

func (d *Dealer) shouldRun() bool {
	st := d.store.Snapshot()
	if d.coupang != nil {
		return true
	}
	for _, it := range st.Items {
		if it.Enabled {
			return true
		}
	}
	return false
}

func (d *Dealer) Snapshot(withJob bool) map[string]any {
	st := d.store.Snapshot()
	out := map[string]any{
		"items":    st.Items,
		"alerts":   st.Alerts,
		"finds":    st.Finds,
		"lastNote": st.LastNote,
		"apiCalls": st.APICount,
		"official": d.coupang != nil,
		"scrape":   d.cfg.DealScrape,
		"interval": d.cfg.DealInterval.String(),
		"targets":  len(st.Items),
	}
	if !st.LastRun.IsZero() {
		out["lastRun"] = st.LastRun
	}
	hist := map[string][]PricePoint{}
	for id, pts := range st.History {
		if len(pts) > 60 {
			pts = pts[len(pts)-60:]
		}
		hist[id] = pts
	}
	out["history"] = hist
	if withJob {
		out["job"] = d.jobView()
	}
	return out
}

func (d *Dealer) Job() DealJob {
	d.jobMu.Lock()
	defer d.jobMu.Unlock()
	return d.job
}

// jobView 는 0값 시각을 빼고 응답한다(UI 에 0001년이 뜨지 않게).
func (d *Dealer) jobView() map[string]any {
	d.jobMu.Lock()
	defer d.jobMu.Unlock()
	m := map[string]any{
		"running": d.job.Running, "total": d.job.Total, "done": d.job.Done,
		"ok": d.job.OK, "failed": d.job.Failed,
	}
	if d.job.Trigger != "" {
		m["trigger"] = d.job.Trigger
	}
	if !d.job.StartedAt.IsZero() {
		m["startedAt"] = d.job.StartedAt
	}
	if !d.job.FinishedAt.IsZero() {
		m["finishedAt"] = d.job.FinishedAt
	}
	if d.job.Note != "" {
		m["note"] = d.job.Note
	}
	return m
}

func (d *Dealer) CheckAsync(trigger string) bool {
	d.jobMu.Lock()
	if d.job.Running {
		d.jobMu.Unlock()
		return false
	}
	d.job = DealJob{Running: true, Trigger: trigger, StartedAt: time.Now().In(KST)}
	d.jobMu.Unlock()
	go d.Run(context.Background(), trigger)
	return true
}

func (d *Dealer) setJob(fn func(*DealJob)) {
	d.jobMu.Lock()
	fn(&d.job)
	d.jobMu.Unlock()
}

// Run 은 감시 항목을 순서대로 확인한다(동시 실행 금지).
func (d *Dealer) Run(ctx context.Context, trigger string) DealJob {
	d.runMu.Lock()
	defer d.runMu.Unlock()

	started := time.Now()
	d.setJob(func(j *DealJob) {
		if !j.Running {
			j.Running = true
			j.StartedAt = started.In(KST)
			j.Trigger = trigger
		}
	})

	st := d.store.Snapshot()
	items := make([]*DealItem, 0, len(st.Items))
	for _, it := range st.Items {
		if it.Enabled {
			items = append(items, it)
		}
	}
	if len(items) > d.cfg.DealMaxItems {
		items = items[:d.cfg.DealMaxItems]
	}
	d.setJob(func(j *DealJob) { j.Total = len(items) })

	var newAlerts []Alert
	okCount, failCount := 0, 0
	notes := []string{}

	// 1) 골드박스(공식 API) — 오늘의 핫딜
	if d.coupang != nil {
		if !d.reserveCall() {
			notes = append(notes, "골드박스: API 시간당 한도 보호로 건너뜀")
		} else if finds, err := d.fetchGoldbox(ctx); err != nil {
			notes = append(notes, "골드박스: "+err.Error())
		} else if len(finds) > 0 {
			d.store.Update(func(s *DealState) {
				s.Finds = mergeFinds(s.Finds, finds, 100)
			})
		}
	}

	// 2) 감시 항목
loop:
	for i, item := range items {
		select {
		case <-ctx.Done():
			notes = append(notes, "중단됨")
			break loop
		default:
		}
		res, err := d.checkItem(ctx, item)
		d.setJob(func(j *DealJob) { j.Done = i + 1 })
		now := time.Now().In(KST)
		if err != nil {
			failCount++
			d.setJob(func(j *DealJob) { j.Failed++ })
			d.store.Update(func(s *DealState) {
				it := findItem(s, item.ID)
				if it != nil {
					it.LastChecked = now
					it.LastError = err.Error()
				}
				pts := s.History[item.ID]
				pts = append(pts, PricePoint{At: now, Source: "error", Note: truncate(err.Error(), 160)})
				s.History[item.ID] = capPoints(pts, 200)
			})
			continue
		}
		okCount++
		d.setJob(func(j *DealJob) { j.OK++ })
		alerts := d.recordPrice(item, res, now)
		newAlerts = append(newAlerts, alerts...)
		if item.Kind == "keyword" && res.Finds != nil {
			d.store.Update(func(s *DealState) {
				s.Finds = mergeFinds(s.Finds, res.Finds, 100)
			})
		}
		if res.Source == "scrape" {
			time.Sleep(time.Duration(1500+len(item.ID)%1500) * time.Millisecond)
		}
	}

	elapsed := time.Since(started)
	note := fmt.Sprintf("확인 %d개 · 성공 %d · 실패 %d · %.1f초", len(items), okCount, failCount, elapsed.Seconds())
	if len(notes) > 0 {
		note += " · " + strings.Join(notes, " / ")
	}
	d.store.Update(func(s *DealState) {
		s.LastRun = time.Now().In(KST)
		s.LastNote = note
	})
	_ = d.store.Flush()
	d.lastRun = time.Now()

	d.setJob(func(j *DealJob) {
		j.Running = false
		j.FinishedAt = time.Now().In(KST)
		j.Note = note
	})

	if len(newAlerts) > 0 {
		go d.notifyAll(newAlerts)
	}
	return d.Job()
}

type priceResult struct {
	Price     int64
	BasePrice int64
	Name      string
	Image     string
	Source    string
	Note      string
	Finds     []Find
}

func (d *Dealer) checkItem(ctx context.Context, item *DealItem) (priceResult, error) {
	switch item.Kind {
	case "manual":
		if item.ManualPrice <= 0 {
			return priceResult{}, errors.New("수동 가격이 아직 없습니다")
		}
		return priceResult{Price: item.ManualPrice, Source: "manual", Name: item.Name}, nil
	case "keyword":
		return d.checkKeyword(ctx, item)
	}
	// product
	if d.coupang != nil && item.Name != "" && d.reserveCall() {
		if p, err := d.lookupOfficial(ctx, item); err == nil && p != nil {
			return priceResult{Price: p.Price, BasePrice: p.BasePrice, Name: p.Name, Image: p.Image, Source: "coupang-api"}, nil
		}
	}
	if d.cfg.DealScrape || d.coupang == nil {
		sc, err := d.FetchProductPage(ctx, item.URL)
		if err != nil {
			if item.ManualPrice > 0 {
				return priceResult{Price: item.ManualPrice, Source: "manual", Name: item.Name, Note: "스크랩 실패 → 수동 가격"}, nil
			}
			return priceResult{}, err
		}
		return priceResult{Price: sc.Price, BasePrice: sc.BasePrice, Name: sc.Name, Image: sc.Image, Source: "scrape"}, nil
	}
	return priceResult{}, errors.New("가격 소스가 없습니다(쿠팡 API 키 또는 DEAL_SCRAPE=1 필요)")
}

func (d *Dealer) checkKeyword(ctx context.Context, item *DealItem) (priceResult, error) {
	kw := strings.TrimSpace(item.Keyword)
	if kw == "" {
		kw = item.Name
	}
	if kw == "" {
		return priceResult{}, errors.New("검색어가 없습니다")
	}
	if d.coupang != nil {
		if !d.reserveCall() {
			return priceResult{}, errors.New("쿠팡 API 시간당 한도 보호로 건너뜀")
		}
		ps, err := d.coupang.Search(ctx, kw, 10)
		if err != nil {
			return priceResult{}, err
		}
		finds := make([]Find, 0, len(ps))
		for _, p := range ps {
			finds = append(finds, Find{
				At: time.Now().In(KST), ProductID: p.ProductID, Name: p.Name, Price: p.Price,
				BasePrice: p.BasePrice, DiscountPct: pct(p.BasePrice, p.Price),
				URL: p.URL, Image: p.Image, Source: "coupang-api", Keyword: kw,
			})
		}
		return priceResult{Source: "coupang-api", Finds: finds}, nil
	}
	if !d.cfg.DealScrape {
		return priceResult{}, errors.New("검색 스크랩이 꺼져 있습니다(DEAL_SCRAPE=1)")
	}
	finds, err := d.SearchScrape(ctx, kw, 5)
	if err != nil {
		return priceResult{}, err
	}
	return priceResult{Source: "scrape", Finds: finds}, nil
}

func (d *Dealer) lookupOfficial(ctx context.Context, item *DealItem) (*CProduct, error) {
	kw := strings.TrimSpace(item.Name)
	if kw == "" {
		kw = strings.TrimSpace(item.Keyword)
	}
	if kw == "" {
		return nil, errors.New("상품명을 먼저 알아야 검색할 수 있습니다")
	}
	ps, err := d.coupang.Search(ctx, kw, 10)
	if err != nil {
		return nil, err
	}
	if item.ProductID != "" {
		for i := range ps {
			if ps[i].ProductID == item.ProductID {
				return &ps[i], nil
			}
		}
	}
	if len(ps) > 0 {
		return &ps[0], nil
	}
	return nil, errors.New("검색 결과 없음")
}

func (d *Dealer) reserveCall() bool {
	ok := false
	d.store.Update(func(s *DealState) {
		now := time.Now()
		if s.APIHour.IsZero() || now.Sub(s.APIHour) >= time.Hour {
			s.APIHour = now
			s.APICount = 0
		}
		if s.APICount >= d.cfg.CoupangPerHour {
			return
		}
		s.APICount++
		ok = true
	})
	if ok {
		_ = d.store.Flush()
	}
	return ok
}

func (d *Dealer) fetchGoldbox(ctx context.Context) ([]Find, error) {
	ps, err := d.coupang.Goldbox(ctx, 50)
	if err != nil {
		return nil, err
	}
	now := time.Now().In(KST)
	finds := make([]Find, 0, len(ps))
	d.store.View(func(s *DealState) {
		for _, p := range ps {
			f := Find{
				At: now, ProductID: p.ProductID, Name: p.Name, Price: p.Price,
				BasePrice: p.BasePrice, DiscountPct: pct(p.BasePrice, p.Price),
				URL: p.URL, Image: p.Image, Source: "goldbox",
			}
			if prev, ok := s.FindPrev[p.ProductID]; ok && prev > 0 {
				f.PrevPrice = prev
				f.DropPct = pct(prev, p.Price)
			}
			finds = append(finds, f)
		}
	})
	d.store.Update(func(s *DealState) {
		for _, p := range ps {
			s.FindPrev[p.ProductID] = p.Price
		}
		// 500개까지만 유지
		if len(s.FindPrev) > 500 {
			keys := make([]string, 0, len(s.FindPrev))
			for k := range s.FindPrev {
				keys = append(keys, k)
			}
			sort.Strings(keys)
			for _, k := range keys[:len(keys)-500] {
				delete(s.FindPrev, k)
			}
		}
	})
	sort.Slice(finds, func(i, j int) bool { return finds[i].DropPct > finds[j].DropPct })
	return finds, nil
}

func mergeFinds(old, add []Find, keep int) []Find {
	seen := map[string]bool{}
	out := make([]Find, 0, len(add)+len(old))
	for _, f := range add {
		key := f.Source + "|" + f.ProductID + "|" + f.URL
		if seen[key] {
			continue
		}
		seen[key] = true
		out = append(out, f)
	}
	for _, f := range old {
		key := f.Source + "|" + f.ProductID + "|" + f.URL
		if seen[key] {
			continue
		}
		seen[key] = true
		out = append(out, f)
		if len(out) >= keep {
			break
		}
	}
	if len(out) > keep {
		out = out[:keep]
	}
	return out
}

func (d *Dealer) recordPrice(item *DealItem, res priceResult, now time.Time) []Alert {
	var alerts []Alert
	d.store.Update(func(s *DealState) {
		it := findItem(s, item.ID)
		if it == nil {
			return
		}
		pts := s.History[item.ID]
		prev, low := lastPrice(pts), lowestPrice(pts)
		it.LastChecked = now
		it.LastError = ""
		it.LastSource = res.Source
		if res.Price > 0 {
			it.LastPrice = res.Price
		}
		if res.Name != "" && it.Name == "" {
			it.Name = res.Name
		}
		if it.Name == "" && res.Name != "" {
			it.Name = res.Name
		}
		if res.Image != "" {
			it.Image = res.Image
		}
		s.History[item.ID] = capPoints(append(pts, PricePoint{At: now, Price: res.Price, Source: res.Source}), 200)

		if res.Price <= 0 {
			return
		}
		var cand []Alert
		if it.TargetPrice > 0 && res.Price <= it.TargetPrice {
			cand = append(cand, Alert{Kind: "target", Text: fmt.Sprintf("🎯 목표가 도달 · %s\n%s → %s (목표 %s 이하)", nameOf(it), won(prev), won(res.Price), won(it.TargetPrice))})
		}
		if it.TargetDropPct > 0 && prev > 0 {
			if dp := pctF(prev, res.Price); dp >= it.TargetDropPct {
				cand = append(cand, Alert{Kind: "drop", Text: fmt.Sprintf("💰 가격 급락 · %s\n%s → %s (-%.0f%%, 기준 %.0f%%)", nameOf(it), won(prev), won(res.Price), dp, it.TargetDropPct)})
			}
		}
		if prev > 0 && low > 0 && res.Price < low {
			cand = append(cand, Alert{Kind: "low", Text: fmt.Sprintf("📉 역대 최저가 · %s\n%s (이전 최저 %s)", nameOf(it), won(res.Price), won(low))})
		}
		for _, a := range cand {
			key := it.ID + "|" + a.Kind
			if t, ok := s.LastAlert[key]; ok && now.Sub(t) < 6*time.Hour {
				continue
			}
			a.At = now
			a.ItemID = it.ID
			a.Name = nameOf(it)
			a.URL = it.URL
			a.Price = res.Price
			a.PrevPrice = prev
			a.LowPrice = res.Price
			a.DropPct = pctF(prev, res.Price)
			s.LastAlert[key] = now
			alerts = append(alerts, a)
		}
		if len(alerts) > 0 {
			s.Alerts = append(alerts, s.Alerts...)
			if len(s.Alerts) > 200 {
				s.Alerts = s.Alerts[:200]
			}
		}
	})
	return alerts
}

func (d *Dealer) notifyAll(alerts []Alert) {
	for _, a := range alerts {
		d.notify(a)
	}
}

func (d *Dealer) notify(a Alert) {
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	if d.cfg.WebhookURL != "" {
		payload, _ := json.Marshal(map[string]any{"text": a.Text, "alert": a})
		req, err := http.NewRequestWithContext(ctx, "POST", d.cfg.WebhookURL, bytes.NewReader(payload))
		if err == nil {
			req.Header.Set("Content-Type", "application/json")
			if resp, err := d.f.client.Do(req); err == nil {
				io.Copy(io.Discard, io.LimitReader(resp.Body, 4096))
				resp.Body.Close()
			} else {
				d.log.Printf("[alert] webhook 실패: %v", err)
			}
		}
	}
	if d.cfg.TelegramToken != "" && d.cfg.TelegramChat != "" {
		api := fmt.Sprintf("https://api.telegram.org/bot%s/sendMessage", d.cfg.TelegramToken)
		form := url.Values{"chat_id": {d.cfg.TelegramChat}, "text": {a.Text}, "disable_web_page_preview": {"true"}}
		req, err := http.NewRequestWithContext(ctx, "POST", api, strings.NewReader(form.Encode()))
		if err == nil {
			req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
			if resp, err := d.f.client.Do(req); err == nil {
				io.Copy(io.Discard, io.LimitReader(resp.Body, 4096))
				resp.Body.Close()
			} else {
				d.log.Printf("[alert] telegram 실패: %v", err)
			}
		}
	}
}

// ── HTTP 핸들러 ─────────────────────────────────────────────────
func (s *Server) handleDeals(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeErr(w, 405, "method", "GET 만 허용합니다")
		return
	}
	out := s.dealer.Snapshot(true)
	if since := r.URL.Query().Get("since"); since != "" {
		if t, err := time.Parse(time.RFC3339, since); err == nil {
			st := s.store.Snapshot()
			var filtered []Alert
			for _, a := range st.Alerts {
				if a.At.After(t) {
					filtered = append(filtered, a)
				}
			}
			out["alerts"] = filtered
		}
	}
	writeJSON(w, 200, out)
}

func (s *Server) handleDealCheck(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, 405, "method", "POST 만 허용합니다")
		return
	}
	if !s.limiter.Allow("check:"+clientIP(r), 4, 4) {
		writeErr(w, 429, "rate_limited", "검사 요청이 너무 잦습니다")
		return
	}
	if !s.dealer.CheckAsync("manual") {
		writeJSON(w, 409, map[string]any{"ok": false, "error": "running", "message": "이미 검사 중입니다", "job": s.dealer.Job()})
		return
	}
	writeJSON(w, 202, map[string]any{"ok": true, "started": true, "job": s.dealer.Job()})
}

type watchReq struct {
	Kind          string  `json:"kind"`
	URL           string  `json:"url"`
	ProductID     string  `json:"productId"`
	Keyword       string  `json:"keyword"`
	Name          string  `json:"name"`
	TargetPrice   int64   `json:"targetPrice"`
	TargetDropPct float64 `json:"targetDropPercent"`
	Price         int64   `json:"price"`
}

func (s *Server) handleDealWatch(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, 405, "method", "POST 만 허용합니다")
		return
	}
	var req watchReq
	if err := json.NewDecoder(io.LimitReader(r.Body, 64<<10)).Decode(&req); err != nil {
		writeErr(w, 400, "bad_json", "JSON 본문을 읽지 못했습니다")
		return
	}
	kind := strings.TrimSpace(req.Kind)
	if kind == "" {
		kind = "product"
	}
	switch kind {
	case "product", "keyword", "manual":
	default:
		writeErr(w, 400, "bad_kind", "kind 는 product/keyword/manual 중 하나입니다")
		return
	}
	item := &DealItem{
		Kind: kind, URL: strings.TrimSpace(req.URL), ProductID: strings.TrimSpace(req.ProductID),
		Keyword: strings.TrimSpace(req.Keyword), Name: strings.TrimSpace(req.Name),
		TargetPrice: req.TargetPrice, TargetDropPct: req.TargetDropPct, ManualPrice: req.Price,
		Enabled: true, CreatedAt: time.Now().In(KST),
	}
	if item.TargetDropPct < 0 || item.TargetDropPct > 90 {
		writeErr(w, 400, "bad_drop", "급락 기준은 0~90% 사이여야 합니다")
		return
	}
	if kind == "keyword" && item.Keyword == "" && item.Name == "" {
		writeErr(w, 400, "no_keyword", "검색어를 넣어 주세요")
		return
	}
	if kind != "keyword" && item.URL == "" && item.ProductID == "" && item.ManualPrice == 0 {
		writeErr(w, 400, "no_target", "쿠팡 상품 URL(또는 상품 ID)을 넣어 주세요")
		return
	}
	if item.ProductID == "" && item.URL != "" {
		item.ProductID = extractProductID(item.URL)
	}
	if item.ProductID != "" && item.URL == "" {
		item.URL = "https://www.coupang.com/vp/products/" + item.ProductID
	}
	if item.URL != "" {
		u, err := url.Parse(item.URL)
		if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" {
			writeErr(w, 400, "bad_url", "URL 형식을 확인해 주세요")
			return
		}
	}
	if kind == "manual" && item.ManualPrice <= 0 {
		writeErr(w, 400, "no_price", "수동 감시는 현재 가격이 필요합니다")
		return
	}
	if item.Name == "" {
		if item.Keyword != "" {
			item.Name = "검색: " + item.Keyword
		} else if item.ProductID != "" {
			item.Name = "쿠팡 상품 " + item.ProductID
		}
	}
	item.ID = shortID(kind + "|" + item.ProductID + "|" + item.Keyword + "|" + item.URL + "|" + item.Name)

	var exists bool
	s.store.Update(func(st *DealState) {
		for i, it := range st.Items {
			if it.ID == item.ID {
				st.Items[i] = item
				exists = true
				return
			}
		}
		st.Items = append(st.Items, item)
	})
	_ = s.store.Flush()
	writeJSON(w, 200, map[string]any{"ok": true, "item": item, "replaced": exists})
}

func (s *Server) handleDealUnwatch(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, 405, "method", "POST 만 허용합니다")
		return
	}
	var req struct {
		ID string `json:"id"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 8<<10)).Decode(&req); err != nil || req.ID == "" {
		writeErr(w, 400, "bad_request", "id 가 필요합니다")
		return
	}
	removed := false
	s.store.Update(func(st *DealState) {
		out := st.Items[:0]
		for _, it := range st.Items {
			if it.ID == req.ID {
				removed = true
				continue
			}
			out = append(out, it)
		}
		st.Items = out
		delete(st.History, req.ID)
	})
	_ = s.store.Flush()
	writeJSON(w, 200, map[string]any{"ok": true, "removed": removed})
}

func (s *Server) handleDealPrice(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeErr(w, 405, "method", "POST 만 허용합니다")
		return
	}
	var req struct {
		ID    string `json:"id"`
		Price int64  `json:"price"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 8<<10)).Decode(&req); err != nil || req.ID == "" || req.Price <= 0 {
		writeErr(w, 400, "bad_request", "id 와 price 가 필요합니다")
		return
	}
	var item *DealItem
	s.store.View(func(st *DealState) {
		if it := findItem(st, req.ID); it != nil {
			cp := *it
			item = &cp
		}
	})
	if item == nil {
		writeErr(w, 404, "not_found", "감시 항목을 찾지 못했습니다")
		return
	}
	now := time.Now().In(KST)
	alerts := s.dealer.recordPrice(item, priceResult{Price: req.Price, Source: "manual", Name: item.Name}, now)
	s.store.Update(func(st *DealState) {
		if it := findItem(st, req.ID); it != nil {
			it.ManualPrice = req.Price
		}
	})
	_ = s.store.Flush()
	writeJSON(w, 200, map[string]any{"ok": true, "price": req.Price, "alerts": alerts})
}

func (s *Server) handleDealProbe(w http.ResponseWriter, r *http.Request) {
	raw := strings.TrimSpace(r.URL.Query().Get("url"))
	if raw == "" {
		writeErr(w, 400, "no_url", "url 파라미터가 필요합니다")
		return
	}
	if !s.limiter.Allow("probe:"+clientIP(r), 10, 5) {
		writeErr(w, 429, "rate_limited", "진단 요청이 너무 잦습니다")
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 40*time.Second)
	defer cancel()
	res := map[string]any{"url": raw}
	sc, err := s.dealer.Probe(ctx, raw)
	if err != nil {
		res["ok"] = false
		res["error"] = err.Error()
		writeJSON(w, 200, res)
		return
	}
	res["ok"] = true
	res["productId"] = sc.ProductID
	res["name"] = sc.Name
	res["price"] = sc.Price
	res["basePrice"] = sc.BasePrice
	res["finalUrl"] = sc.FinalURL
	res["blocked"] = sc.Blocked
	res["httpStatus"] = sc.Status
	res["candidates"] = sc.Candidates
	res["bytes"] = sc.Bytes
	writeJSON(w, 200, res)
}

// ── 유틸 ────────────────────────────────────────────────────────
func findItem(s *DealState, id string) *DealItem {
	for _, it := range s.Items {
		if it.ID == id {
			return it
		}
	}
	return nil
}

func lastPrice(pts []PricePoint) int64 {
	for i := len(pts) - 1; i >= 0; i-- {
		if pts[i].Price > 0 {
			return pts[i].Price
		}
	}
	return 0
}

func lowestPrice(pts []PricePoint) int64 {
	var low int64
	for _, p := range pts {
		if p.Price > 0 && (low == 0 || p.Price < low) {
			low = p.Price
		}
	}
	return low
}

func capPoints(pts []PricePoint, n int) []PricePoint {
	if len(pts) > n {
		return pts[len(pts)-n:]
	}
	return pts
}

func shortID(s string) string {
	h := sha1.Sum([]byte(s))
	return hex.EncodeToString(h[:])[:10]
}

func pct(base, price int64) float64 {
	if base <= 0 || price <= 0 || price >= base {
		return 0
	}
	return float64(base-price) * 100 / float64(base)
}

func pctF(prev, price int64) float64 {
	if prev <= 0 || price <= 0 || price >= prev {
		return 0
	}
	return float64(prev-price) * 100 / float64(prev)
}

func won(v int64) string {
	if v <= 0 {
		return "-"
	}
	s := strconv.FormatInt(v, 10)
	var out []byte
	for i, c := range []byte(s) {
		if i > 0 && (len(s)-i)%3 == 0 {
			out = append(out, ',')
		}
		out = append(out, c)
	}
	return string(out) + "원"
}

func nameOf(it *DealItem) string {
	if it.Name != "" {
		return it.Name
	}
	if it.ProductID != "" {
		return "쿠팡 " + it.ProductID
	}
	return it.Keyword
}

func truncate(s string, n int) string {
	if len(s) <= n {
		return s
	}
	return s[:n] + "…"
}

func toolLookup(name string) string {
	if p, err := exec.LookPath(name); err == nil {
		return p
	}
	return ""
}
