package main

import (
	"context"
	"encoding/json"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

// ── 태블릿 상태(배터리·저장공간·임시폴더) ───────────────────────
// pickle-meeting-room 의 📱 태블릿 서버 카드가 읽는 /health 필드에 맞춘다:
//   version · features · battery{percent,charging} · free_mb · total_gb · tmp_mb · uptime_sec · tunnel_url

type batteryInfo struct {
	Percent  int  `json:"percent"`
	Charging bool `json:"charging"`
}

type sysCache struct {
	mu       sync.Mutex
	battery  *batteryInfo
	batAt    time.Time
	storage  *storageInfo
	storeAt  time.Time
	tunnel   string
	tunnelAt time.Time
}

type storageInfo struct {
	FreeMB  int64   `json:"free_mb"`
	TotalGB float64 `json:"total_gb"`
}

var sysc = &sysCache{}

func readBattery() *batteryInfo {
	sysc.mu.Lock()
	defer sysc.mu.Unlock()
	if sysc.battery != nil && time.Since(sysc.batAt) < 60*time.Second {
		cp := *sysc.battery
		return &cp
	}
	info := readBatteryOnce()
	if info != nil {
		sysc.battery = info
		sysc.batAt = time.Now()
		cp := *info
		return &cp
	}
	return nil
}

func readBatteryOnce() *batteryInfo {
	const base = "/sys/class/power_supply/battery"
	if b, err := os.ReadFile(base + "/capacity"); err == nil {
		n, err := strconv.Atoi(strings.TrimSpace(string(b)))
		if err == nil && n >= 0 && n <= 100 {
			charging := false
			if st, err := os.ReadFile(base + "/status"); err == nil {
				s := strings.ToLower(strings.TrimSpace(string(st)))
				charging = strings.HasPrefix(s, "charg") || s == "full"
			}
			return &batteryInfo{Percent: n, Charging: charging}
		}
	}
	// Termux:API 가 있으면 그쪽이 확실하다
	if p := toolLookup("termux-battery-status"); p != "" {
		ctx, cancel := context.WithTimeout(context.Background(), 4*time.Second)
		defer cancel()
		out, err := exec.CommandContext(ctx, p).Output()
		if err == nil {
			var v struct {
				Percentage int    `json:"percentage"`
				Status     string `json:"status"`
			}
			if json.Unmarshal(out, &v) == nil && v.Percentage > 0 {
				st := strings.ToUpper(v.Status)
				return &batteryInfo{Percent: v.Percentage, Charging: st == "CHARGING" || st == "FULL"}
			}
		}
	}
	return nil
}

func readStorage(paths ...string) *storageInfo {
	sysc.mu.Lock()
	defer sysc.mu.Unlock()
	if sysc.storage != nil && time.Since(sysc.storeAt) < 30*time.Second {
		cp := *sysc.storage
		return &cp
	}
	for _, p := range paths {
		if p == "" {
			continue
		}
		var st syscall.Statfs_t
		if err := syscall.Statfs(p, &st); err != nil {
			continue
		}
		blocks, bsize, bavail := float64(st.Blocks), float64(st.Bsize), float64(st.Bavail)
		totalGB := blocks * bsize / (1 << 30)
		freeMB := int64(bavail * bsize / (1 << 20))
		// 일부 가상 FS(overlay/FUSE)는 2^63 같은 값을 준다 — 상식 범위만 채택
		if totalGB < 0.5 || totalGB > 200000 {
			continue
		}
		if freeMB < 0 || float64(freeMB) > totalGB*1024 {
			freeMB = int64(totalGB * 1024)
		}
		out := &storageInfo{FreeMB: freeMB, TotalGB: totalGB}
		sysc.storage = out
		sysc.storeAt = time.Now()
		cp := *out
		return &cp
	}
	return nil
}

func dirSizeMB(dir string) int64 {
	var total int64
	n := 0
	_ = filepath.WalkDir(dir, func(p string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return nil
		}
		if n++; n > 5000 {
			return filepath.SkipAll
		}
		if info, err := d.Info(); err == nil {
			total += info.Size()
		}
		return nil
	})
	return total >> 20
}

// tunnelURL 은 tunnel.sh 가 남긴 주소(또는 환경변수)를 읽는다.
func (s *Server) tunnelURL() string {
	if v := strings.TrimSpace(os.Getenv("TABLET_TUNNEL_URL")); v != "" {
		return v
	}
	sysc.mu.Lock()
	defer sysc.mu.Unlock()
	if sysc.tunnel != "" && time.Since(sysc.tunnelAt) < 30*time.Second {
		return sysc.tunnel
	}
	for _, p := range []string{
		filepath.Join(s.cfg.DataDir, "tunnel_url.txt"),
		filepath.Join(homeDir(), ".tablet-server", "tunnel_url.txt"),
	} {
		b, err := os.ReadFile(p)
		if err != nil {
			continue
		}
		v := strings.TrimSpace(string(b))
		if strings.HasPrefix(v, "https://") {
			sysc.tunnel = v
			sysc.tunnelAt = time.Now()
			return v
		}
	}
	return ""
}

func uptimeText(d time.Duration) string {
	sec := int(d.Seconds())
	day := sec / 86400
	hr := (sec % 86400) / 3600
	min := (sec % 3600) / 60
	switch {
	case day > 0:
		return strconv.Itoa(day) + "일 " + strconv.Itoa(hr) + "시간"
	case hr > 0:
		return strconv.Itoa(hr) + "시간 " + strconv.Itoa(min) + "분"
	default:
		return strconv.Itoa(min) + "분"
	}
}
