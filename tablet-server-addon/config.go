package main

import (
	"fmt"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

// KST 는 안드로이드에 tzdata 가 없어도 항상 동작하도록 고정 오프셋을 쓴다.
var KST = time.FixedZone("KST", 9*3600)

// Config 는 환경변수만으로 결정된다(플래그 없음 — Termux 한 줄 실행을 단순하게 유지).
type Config struct {
	Listen string
	Token  string

	DataDir      string
	GalleryDirs  []string
	GalleryMax   int
	GalleryDepth int

	// 프록시(한국 집 IP 중계)
	ProxyAllow        []string
	ProxyAllowPrivate bool
	ProxyMaxBytes     int64
	ProxyExtraPorts   []int

	// 원본 다운로드(/dl)
	DLMode        string // builtin | legacy
	LegacyDLURL   string
	LegacyURL     string // 모르는 경로(/radar 등)를 넘길 기존 서버
	YTDLP         string
	FFMPEG        string
	DLQuality     string
	DLTimeout     time.Duration
	DLMaxMB       int64
	DLMinFreeMB   int
	DLConcurrency int
	DLTempDir     string

	// 쿠팡 파트너스 / 핫딜 사냥
	DealInterval   time.Duration
	DealScrape     bool
	DealMaxItems   int
	CoupangAccess  string
	CoupangSecret  string
	CoupangPartner string
	CoupangBase    string
	CoupangPerHour int

	// 알림(선택)
	WebhookURL    string
	TelegramToken string
	TelegramChat  string

	Version string
}

const version = "1.0.0"

func envStr(key, def string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return def
}

func envInt(key string, def int) int {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		if n, err := strconv.Atoi(v); err == nil {
			return n
		}
	}
	return def
}

func envBool(key string, def bool) bool {
	v := strings.ToLower(strings.TrimSpace(os.Getenv(key)))
	switch v {
	case "1", "true", "yes", "on", "y":
		return true
	case "0", "false", "no", "off", "n":
		return false
	}
	return def
}

func envDur(key string, def time.Duration) time.Duration {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		if d, err := time.ParseDuration(v); err == nil && d > 0 {
			return d
		}
		if n, err := strconv.Atoi(v); err == nil && n > 0 {
			return time.Duration(n) * time.Second
		}
	}
	return def
}

func splitList(v string, sep string) []string {
	var out []string
	for _, p := range strings.Split(v, sep) {
		p = strings.TrimSpace(p)
		if p != "" {
			out = append(out, p)
		}
	}
	return out
}

func homeDir() string {
	if h := os.Getenv("HOME"); h != "" {
		return h
	}
	if h, err := os.UserHomeDir(); err == nil {
		return h
	}
	return "."
}

func defaultGalleryDirs(home string) []string {
	candidates := []string{
		filepath.Join(home, "storage", "shared", "Movies"),
		filepath.Join(home, "storage", "shared", "Download"),
		filepath.Join(home, "gallery"),
	}
	var out []string
	for _, c := range candidates {
		if st, err := os.Stat(c); err == nil && st.IsDir() {
			out = append(out, c)
		}
	}
	if len(out) == 0 {
		out = append(out, filepath.Join(home, "gallery"))
	}
	return out
}

func loadConfig() (Config, error) {
	home := homeDir()
	dataDir := envStr("TABLET_DATA_DIR", filepath.Join(home, ".tablet-server"))

	cfg := Config{
		Listen: envStr("LISTEN", ":8081"),
		Token:  envStr("TABLET_DL_TOKEN", envStr("TABLET_TOKEN", "")),

		DataDir:      dataDir,
		GalleryDirs:  splitList(envStr("GALLERY_DIRS", ""), string(os.PathListSeparator)),
		GalleryMax:   envInt("GALLERY_MAX", 5000),
		GalleryDepth: envInt("GALLERY_DEPTH", 3),

		ProxyAllow:        splitList(envStr("PROXY_ALLOW", ""), ","),
		ProxyAllowPrivate: envBool("PROXY_ALLOW_PRIVATE", false),
		ProxyMaxBytes:     int64(envInt("PROXY_MAX_KB", 512)) << 10,
		ProxyExtraPorts:   nil,

		DLMode:        strings.ToLower(envStr("DL_ENGINE", "auto")),
		LegacyDLURL:   strings.TrimRight(envStr("LEGACY_DL_URL", ""), "/"),
		LegacyURL:     strings.TrimRight(envStr("LEGACY_URL", ""), "/"),
		YTDLP:         envStr("YTDLP", ""),
		FFMPEG:        envStr("FFMPEG", ""),
		DLQuality:     envStr("TABLET_DL_QUALITY", "720"),
		DLTimeout:     envDur("TABLET_DL_TIMEOUT", 240*time.Second),
		DLMaxMB:       int64(envInt("TABLET_DL_MAX_MB", 600)),
		DLMinFreeMB:   envInt("DL_MIN_FREE_MB", 300),
		DLConcurrency: envInt("DL_CONCURRENCY", 2),
		DLTempDir:     envStr("DL_TEMP_DIR", filepath.Join(dataDir, "tmp")),

		DealInterval:   envDur("DEAL_INTERVAL", 90*time.Minute),
		DealScrape:     envBool("DEAL_SCRAPE", true),
		DealMaxItems:   envInt("DEAL_MAX_ITEMS", 25),
		CoupangAccess:  envStr("COUPANG_ACCESS_KEY", ""),
		CoupangSecret:  envStr("COUPANG_SECRET_KEY", ""),
		CoupangPartner: envStr("COUPANG_PARTNER_ID", ""),
		CoupangBase:    envStr("COUPANG_API_BASE", "https://api-gateway.coupang.com"),
		CoupangPerHour: envInt("COUPANG_MAX_CALLS_PER_HOUR", 10),

		WebhookURL:    envStr("ALERT_WEBHOOK_URL", ""),
		TelegramToken: envStr("ALERT_TELEGRAM_BOT_TOKEN", ""),
		TelegramChat:  envStr("ALERT_TELEGRAM_CHAT_ID", ""),

		Version: version,
	}
	if len(cfg.GalleryDirs) == 0 {
		cfg.GalleryDirs = defaultGalleryDirs(home)
	}
	if cfg.LegacyURL == "" && cfg.LegacyDLURL != "" {
		if u, err := url.Parse(cfg.LegacyDLURL); err == nil && u.Host != "" {
			cfg.LegacyURL = u.Scheme + "://" + u.Host
		}
	}
	for _, p := range splitList(envStr("PROXY_EXTRA_PORTS", ""), ",") {
		if n, err := strconv.Atoi(p); err == nil && n > 0 && n < 65536 {
			cfg.ProxyExtraPorts = append(cfg.ProxyExtraPorts, n)
		}
	}
	switch cfg.DLMode {
	case "builtin", "legacy":
	case "auto", "":
		if cfg.LegacyDLURL != "" {
			cfg.DLMode = "legacy"
		} else {
			cfg.DLMode = "builtin"
		}
	default:
		return cfg, fmt.Errorf("DL_ENGINE 은 builtin/legacy/auto 중 하나여야 합니다")
	}
	if cfg.Token == "" {
		return cfg, fmt.Errorf("TABLET_DL_TOKEN 이 비어 있습니다 — GitHub Secrets 와 같은 값을 넣어 주세요")
	}
	return cfg, nil
}
