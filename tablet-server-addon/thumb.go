package main

import (
	"context"
	"crypto/sha1"
	"encoding/hex"
	"fmt"
	"image"
	"image/color"
	"image/jpeg"
	"log"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

// Thumbs 는 순수 Go 로 썸네일을 만든다.
//   - 이미지: 표준 라이브러리 디코드 + 영역 평균 축소(외부 의존성 0)
//   - 영상: ffmpeg 가 있으면 1초 지점 프레임, 없으면 자체 생성 플레이스홀더
type Thumbs struct {
	dir    string
	ffmpeg string
	log    *log.Logger
	sem    chan struct{}
	mu     sync.Mutex
}

func NewThumbs(dir, ffmpeg string, lg *log.Logger) *Thumbs {
	_ = os.MkdirAll(dir, 0o755)
	return &Thumbs{dir: dir, ffmpeg: ffmpeg, log: lg, sem: make(chan struct{}, 2)}
}

func (t *Thumbs) Get(abs, label string, mtime time.Time, size int64, kind, ext string, width int) (string, error) {
	if width <= 0 {
		width = 360
	}
	src := t.source(abs)
	sum := sha1.Sum([]byte(fmt.Sprintf("%s|%d|%d|%d|%s", label, mtime.Unix(), size, width, src)))
	name := hex.EncodeToString(sum[:]) + ".jpg"
	out := filepath.Join(t.dir, name)
	if st, err := os.Stat(out); err == nil && st.Size() > 0 {
		return out, nil
	}

	select {
	case t.sem <- struct{}{}:
		defer func() { <-t.sem }()
	default:
		// 동시에 너무 많이 만들지 않는다 — 기다렸다가 다시 시도
		t.sem <- struct{}{}
		defer func() { <-t.sem }()
	}

	if st, err := os.Stat(out); err == nil && st.Size() > 0 {
		return out, nil
	}
	tmp := out + ".tmp"
	var err error
	switch kind {
	case "image":
		err = t.fromImage(abs, tmp, width)
	case "video":
		if t.ffmpeg != "" {
			err = t.fromVideo(abs, tmp, width)
		} else {
			err = writePlaceholder(tmp, width, "video", ext)
		}
	default:
		err = writePlaceholder(tmp, width, kind, ext)
	}
	if err != nil {
		t.log.Printf("[thumb] %s 실패: %v (플레이스홀더 사용)", abs, err)
		if e2 := writePlaceholder(tmp, width, kind, ext); e2 != nil {
			return "", err
		}
	}
	if err := os.Rename(tmp, out); err != nil {
		os.Remove(tmp)
		return "", err
	}
	return out, nil
}

func (t *Thumbs) source(abs string) string {
	if t.ffmpeg != "" {
		return "ffmpeg"
	}
	return "plain"
}

func (t *Thumbs) fromVideo(abs, out string, width int) error {
	ctx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
	defer cancel()
	run := func(ss string) error {
		args := []string{"-nostdin", "-v", "error", "-ss", ss, "-i", abs, "-frames:v", "1",
			"-vf", fmt.Sprintf("scale=%d:-2", width), "-q:v", "4", "-y", out}
		cmd := exec.CommandContext(ctx, t.ffmpeg, args...)
		var stderr tailBuffer
		stderr.max = 2000
		cmd.Stderr = &stderr
		if err := cmd.Run(); err != nil {
			return fmt.Errorf("%v %s", err, strings.TrimSpace(stderr.String()))
		}
		if fi, err := os.Stat(out); err != nil || fi.Size() < 500 {
			return fmt.Errorf("프레임 없음")
		}
		return nil
	}
	if err := run("1"); err == nil {
		return nil
	}
	return run("0")
}

func (t *Thumbs) fromImage(abs, out string, width int) error {
	f, err := os.Open(abs)
	if err != nil {
		return err
	}
	defer f.Close()
	img, _, err := image.Decode(f)
	if err != nil {
		return err
	}
	small := resizeWidth(img, width)
	return writeJPEG(small, out, 82)
}

func writeJPEG(img image.Image, out string, quality int) error {
	f, err := os.Create(out)
	if err != nil {
		return err
	}
	defer f.Close()
	return jpeg.Encode(f, img, &jpeg.Options{Quality: quality})
}

// resizeWidth 는 가로 기준 영역 평균 축소(업스케일은 하지 않는다).
func resizeWidth(src image.Image, width int) image.Image {
	b := src.Bounds()
	sw, sh := b.Dx(), b.Dy()
	if sw <= 0 || sh <= 0 {
		return image.NewRGBA(image.Rect(0, 0, width, width*9/16))
	}
	if sw <= width {
		dst := image.NewRGBA(image.Rect(0, 0, sw, sh))
		for y := 0; y < sh; y++ {
			for x := 0; x < sw; x++ {
				dst.Set(x, y, src.At(b.Min.X+x, b.Min.Y+y))
			}
		}
		return dst
	}
	dw := width
	dh := int(float64(sh) * float64(dw) / float64(sw))
	if dh < 1 {
		dh = 1
	}
	if dh > 2000 {
		dh = 2000
	}
	dst := image.NewRGBA(image.Rect(0, 0, dw, dh))

	// 목적 픽셀별 원본 구간 경계를 미리 계산
	x0 := make([]int, dw+1)
	y0 := make([]int, dh+1)
	for x := 0; x <= dw; x++ {
		x0[x] = b.Min.X + int(float64(x)*float64(sw)/float64(dw))
	}
	for y := 0; y <= dh; y++ {
		y0[y] = b.Min.Y + int(float64(y)*float64(sh)/float64(dh))
	}
	for y := 0; y < dh; y++ {
		ys, ye := y0[y], y0[y+1]
		if ye <= ys {
			ye = ys + 1
		}
		for x := 0; x < dw; x++ {
			xs, xe := x0[x], x0[x+1]
			if xe <= xs {
				xe = xs + 1
			}
			var r, g, bl, a, n uint64
			for sy := ys; sy < ye; sy++ {
				for sx := xs; sx < xe; sx++ {
					cr, cg, cb, ca := src.At(sx, sy).RGBA()
					r += uint64(cr)
					g += uint64(cg)
					bl += uint64(cb)
					a += uint64(ca)
					n++
				}
			}
			if n == 0 {
				n = 1
			}
			dst.SetRGBA(x, y, color.RGBA{
				R: uint8(r / n >> 8), G: uint8(g / n >> 8), B: uint8(bl / n >> 8), A: uint8(a / n >> 8),
			})
		}
	}
	return dst
}

// writePlaceholder 는 ffmpeg/디코더가 없을 때도 격자가 비지 않게 한다.
func writePlaceholder(out string, width int, kind, ext string) error {
	h := width * 9 / 16
	img := image.NewRGBA(image.Rect(0, 0, width, h))
	// 위에서 아래로 살짝 밝아지는 배경
	for y := 0; y < h; y++ {
		f := uint8(18 + 18*y/h)
		for x := 0; x < width; x++ {
			img.SetRGBA(x, y, color.RGBA{R: f, G: f + 4, B: f + 10, A: 255})
		}
	}
	if kind == "video" {
		// 재생 삼각형
		cx, cy := width/2, h/2
		s := width / 10
		for dy := -s; dy <= s; dy++ {
			w := s - absInt(dy)
			for dx := 0; dx < w; dx++ {
				img.SetRGBA(cx-s/2+dx, cy+dy, color.RGBA{R: 235, G: 240, B: 250, A: 255})
			}
		}
		// 아래 진행 바
		for x := width / 5; x < width*4/5; x++ {
			for y := h - h/8; y < h-h/8+3; y++ {
				img.SetRGBA(x, y, color.RGBA{R: 90, G: 110, B: 145, A: 255})
			}
		}
	} else {
		// 문서 줄
		for i := 0; i < 5; i++ {
			y := h/4 + i*h/10
			x2 := width * 3 / 4
			if i == 4 {
				x2 = width / 2
			}
			for x := width / 5; x < x2; x++ {
				for dy := 0; dy < 4; dy++ {
					img.SetRGBA(x, y+dy, color.RGBA{R: 120, G: 135, B: 160, A: 255})
				}
			}
		}
	}
	return writeJPEG(img, out, 80)
}

func absInt(v int) int {
	if v < 0 {
		return -v
	}
	return v
}
