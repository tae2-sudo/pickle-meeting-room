package main

import (
	"context"
	"errors"
	"fmt"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"
)

func main() {
	log.SetFlags(log.LstdFlags)
	cfg, err := loadConfig()
	if err != nil {
		fmt.Fprintln(os.Stderr, "설정 오류:", err)
		os.Exit(2)
	}
	srv, err := NewServer(cfg)
	if err != nil {
		fmt.Fprintln(os.Stderr, "시작 실패:", err)
		os.Exit(1)
	}
	srv.Start()

	httpSrv := &http.Server{
		Addr:              cfg.Listen,
		Handler:           srv,
		ReadHeaderTimeout: 15 * time.Second,
		IdleTimeout:       120 * time.Second,
		MaxHeaderBytes:    1 << 20,
	}

	banner(srv)

	errCh := make(chan error, 1)
	go func() {
		if err := httpSrv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			errCh <- err
		}
	}()

	sig := make(chan os.Signal, 1)
	signal.Notify(sig, syscall.SIGINT, syscall.SIGTERM)
	select {
	case err := <-errCh:
		log.Printf("서버 오류: %v", err)
		os.Exit(1)
	case s := <-sig:
		log.Printf("종료 신호 %s — 정리 중", s)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	_ = httpSrv.Shutdown(ctx)
	_ = srv.store.Flush()
}

func banner(s *Server) {
	c := s.cfg
	port := c.Listen
	if len(port) > 0 && port[0] == ':' {
		port = port[1:]
	}
	log.Printf("📱 태블릿 서버 v%s — %s", c.Version, c.Listen)
	log.Printf("   토큰: %s (TABLET_DL_TOKEN)", mask(c.Token, 3, 2))
	log.Printf("   데이터: %s", c.DataDir)
	log.Printf("   갤러리: %v", galleryPaths(s))
	log.Printf("   원본 다운로드: engine=%s legacy=%s yt-dlp=%s", c.DLMode, orNone(c.LegacyDLURL), orNone(s.dl.ToolPath()))
	log.Printf("   썸네일 ffmpeg: %s", orNone(s.gallery.FFmpegPath()))
	if s.dealer.HasOfficialAPI() {
		log.Printf("   쿠팡 파트너스 API: 사용 (시간당 최대 %d회)", c.CoupangPerHour)
	} else {
		log.Printf("   쿠팡 파트너스 API: 키 없음 → 스크랩 모드(차단될 수 있음)")
	}
	log.Printf("   접속: http://127.0.0.1:%s/?token=<토큰>", port)
	if ip := lanIP(); ip != "" {
		log.Printf("   같은 Wi-Fi: http://%s:%s/?token=<토큰>", ip, port)
	}
	log.Printf("   터널 예: cloudflared tunnel --url http://127.0.0.1:%s", port)
}

func galleryPaths(s *Server) []string {
	var out []string
	for _, r := range s.gallery.roots {
		out = append(out, r.Path)
	}
	return out
}

func orNone(v string) string {
	if v == "" {
		return "-"
	}
	return v
}

func mask(v string, head, tail int) string {
	if len(v) <= head+tail {
		return "***"
	}
	return v[:head] + "…" + v[len(v)-tail:]
}

func lanIP() string {
	ifs, err := net.Interfaces()
	if err != nil {
		return ""
	}
	for _, ifc := range ifs {
		if ifc.Flags&net.FlagUp == 0 || ifc.Flags&net.FlagLoopback != 0 {
			continue
		}
		addrs, err := ifc.Addrs()
		if err != nil {
			continue
		}
		for _, a := range addrs {
			var ip net.IP
			switch v := a.(type) {
			case *net.IPNet:
				ip = v.IP
			case *net.IPAddr:
				ip = v.IP
			}
			if ip == nil || ip.IsLoopback() {
				continue
			}
			if v4 := ip.To4(); v4 != nil && (v4[0] == 192 || v4[0] == 10 || (v4[0] == 172 && v4[1] >= 16 && v4[1] <= 31)) {
				return ip.String()
			}
		}
	}
	return ""
}

var _ = strconv.Itoa
