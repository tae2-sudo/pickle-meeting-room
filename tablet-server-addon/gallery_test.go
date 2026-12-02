package main

import (
	"encoding/json"
	"image"
	"image/color"
	"image/jpeg"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func makeGalleryFixture(t *testing.T) (root string, outside string) {
	t.Helper()
	base := t.TempDir()
	root = filepath.Join(base, "root")
	if err := os.MkdirAll(filepath.Join(root, "sub"), 0o755); err != nil {
		t.Fatal(err)
	}
	// 가짜 mp4
	if err := os.WriteFile(filepath.Join(root, "a.mp4"), []byte("\x00\x00\x00\x18ftypisom"+strings.Repeat("x", 5000)), 0o644); err != nil {
		t.Fatal(err)
	}
	// 진짜 jpeg 200x100
	img := image.NewRGBA(image.Rect(0, 0, 200, 100))
	for y := 0; y < 100; y++ {
		for x := 0; x < 200; x++ {
			img.Set(x, y, color.RGBA{R: uint8(x), G: uint8(y), B: 120, A: 255})
		}
	}
	f, err := os.Create(filepath.Join(root, "sub", "b.jpg"))
	if err != nil {
		t.Fatal(err)
	}
	if err := jpeg.Encode(f, img, nil); err != nil {
		t.Fatal(err)
	}
	f.Close()
	if err := os.WriteFile(filepath.Join(root, "qc.md"), []byte("# QC\n좋음"), 0o644); err != nil {
		t.Fatal(err)
	}
	// 시간 차등
	old := time.Now().Add(-48 * time.Hour)
	_ = os.Chtimes(filepath.Join(root, "qc.md"), old, old)

	outside = filepath.Join(base, "secret.txt")
	if err := os.WriteFile(outside, []byte("SECRET"), 0o644); err != nil {
		t.Fatal(err)
	}
	_ = os.Symlink(outside, filepath.Join(root, "link.txt"))
	return root, outside
}

func TestGalleryListAndFilters(t *testing.T) {
	root, _ := makeGalleryFixture(t)
	_, ts := testServer(t, func(c *Config) { c.GalleryDirs = []string{root} })

	resp, body := get(t, ts.URL+"/api/gallery?token="+testToken, nil)
	if resp.StatusCode != 200 {
		t.Fatalf("gallery %d %s", resp.StatusCode, body)
	}
	var res struct {
		OK    bool          `json:"ok"`
		Items []MediaItem   `json:"items"`
		Total int           `json:"total"`
		Roots []GalleryRoot `json:"roots"`
	}
	if err := json.Unmarshal([]byte(body), &res); err != nil {
		t.Fatal(err)
	}
	if !res.OK || res.Total < 4 {
		t.Fatalf("items=%d total=%d", len(res.Items), res.Total)
	}
	if len(res.Roots) != 1 || res.Roots[0].Label != "root" {
		t.Fatalf("roots %+v", res.Roots)
	}

	_, body = get(t, ts.URL+"/api/gallery?token="+testToken+"&kind=image", nil)
	var onlyImages struct {
		Items []MediaItem `json:"items"`
	}
	json.Unmarshal([]byte(body), &onlyImages)
	if len(onlyImages.Items) != 1 || onlyImages.Items[0].Ext != "jpg" {
		t.Fatalf("이미지 필터 %+v", onlyImages.Items)
	}
	if onlyImages.Items[0].W != 200 || onlyImages.Items[0].H != 100 {
		t.Fatalf("이미지 크기 %dx%d", onlyImages.Items[0].W, onlyImages.Items[0].H)
	}

	_, body = get(t, ts.URL+"/api/gallery?token="+testToken+"&q=qc", nil)
	var found struct {
		Matched int `json:"matched"`
	}
	json.Unmarshal([]byte(body), &found)
	if found.Matched != 1 {
		t.Fatalf("검색 결과 %d", found.Matched)
	}
}

func TestGallerySort(t *testing.T) {
	root, _ := makeGalleryFixture(t)
	g, err := NewGallery(Config{GalleryDirs: []string{root}, GalleryMax: 100, DataDir: t.TempDir()}, testLogger())
	if err != nil {
		t.Fatal(err)
	}
	res, err := g.List(map[string][]string{"sort": {"newest"}})
	if err != nil {
		t.Fatal(err)
	}
	if len(res.Items) < 3 {
		t.Fatalf("items %d", len(res.Items))
	}
	if res.Items[0].Name != "b.jpg" && res.Items[0].Name != "link.txt" && res.Items[0].Name != "a.mp4" {
		t.Fatalf("최신순 첫 항목 %s", res.Items[0].Name)
	}
	res, _ = g.List(map[string][]string{"sort": {"name"}})
	if res.Items[0].Name != "a.mp4" {
		t.Fatalf("이름순 첫 항목 %s", res.Items[0].Name)
	}
}

func TestGalleryThumb(t *testing.T) {
	root, _ := makeGalleryFixture(t)
	_, ts := testServer(t, func(c *Config) { c.GalleryDirs = []string{root} })

	resp, body := get(t, ts.URL+"/thumb?token="+testToken+"&w=120&p=0/sub/b.jpg", nil)
	if resp.StatusCode != 200 {
		t.Fatalf("thumb %d %s", resp.StatusCode, strings.TrimSpace(body))
	}
	if resp.Header.Get("Content-Type") != "image/jpeg" {
		t.Fatalf("Content-Type %q", resp.Header.Get("Content-Type"))
	}
	img, err := jpeg.Decode(strings.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	if b := img.Bounds(); b.Dx() != 120 || b.Dy() != 60 {
		t.Fatalf("썸네일 크기 %dx%d", b.Dx(), b.Dy())
	}
}

func TestGalleryPlaceholderForVideoWithoutFFmpeg(t *testing.T) {
	root, _ := makeGalleryFixture(t)
	_, ts := testServer(t, func(c *Config) {
		c.GalleryDirs = []string{root}
		c.FFMPEG = "/nonexistent"
	})
	resp, body := get(t, ts.URL+"/thumb?token="+testToken+"&p=0/a.mp4", nil)
	if resp.StatusCode != 200 {
		t.Fatalf("placeholder %d %s", resp.StatusCode, body)
	}
	if _, err := jpeg.Decode(strings.NewReader(body)); err != nil {
		t.Fatalf("플레이스홀더가 JPEG 가 아님: %v", err)
	}
}

func TestGalleryMediaRangeAndDownload(t *testing.T) {
	root, _ := makeGalleryFixture(t)
	_, ts := testServer(t, func(c *Config) { c.GalleryDirs = []string{root} })

	resp, body := get(t, ts.URL+"/media?token="+testToken+"&p=0/a.mp4", map[string]string{"Range": "bytes=0-9"})
	if resp.StatusCode != 206 {
		t.Fatalf("range %d", resp.StatusCode)
	}
	if len(body) != 10 {
		t.Fatalf("range 본문 %d", len(body))
	}
	if ct := resp.Header.Get("Content-Type"); ct != "video/mp4" {
		t.Fatalf("Content-Type %q", ct)
	}

	resp, _ = get(t, ts.URL+"/media?token="+testToken+"&p=0/a.mp4&dl=1", nil)
	if cd := resp.Header.Get("Content-Disposition"); !strings.Contains(cd, "attachment") {
		t.Fatalf("다운로드 헤더 %q", cd)
	}

	resp, body = get(t, ts.URL+"/media?token="+testToken+"&p=0/qc.md", nil)
	if resp.StatusCode != 200 || !strings.Contains(resp.Header.Get("Content-Type"), "text/plain") {
		t.Fatalf("문서 %d %q", resp.StatusCode, resp.Header.Get("Content-Type"))
	}
	if !strings.Contains(body, "QC") {
		t.Fatalf("문서 본문 %q", body)
	}
}

func TestGalleryPathTraversal(t *testing.T) {
	root, _ := makeGalleryFixture(t)
	_, ts := testServer(t, func(c *Config) { c.GalleryDirs = []string{root} })

	for _, p := range []string{"0/../../secret.txt", "0/../../etc/passwd", "9/x", "nope"} {
		resp, _ := get(t, ts.URL+"/media?token="+testToken+"&p="+urlq(p), nil)
		if resp.StatusCode != 404 {
			t.Fatalf("%s → %d (404 여야 함)", p, resp.StatusCode)
		}
	}
}

func TestGallerySymlinkEscape(t *testing.T) {
	root, outside := makeGalleryFixture(t)
	g, err := NewGallery(Config{GalleryDirs: []string{root}, GalleryMax: 100, DataDir: t.TempDir()}, testLogger())
	if err != nil {
		t.Fatal(err)
	}
	_ = outside
	if _, _, err := g.Resolve("0/link.txt"); err == nil {
		t.Fatal("루트 밖 심볼릭 링크가 열렸다")
	}
}

func TestGalleryMissingDirs(t *testing.T) {
	cfg := testConfig(t)
	g, err := NewGallery(Config{GalleryDirs: []string{"/no/such/dir"}, GalleryMax: 10, DataDir: cfg.DataDir}, testLogger())
	if err != nil {
		t.Fatal(err)
	}
	res, err := g.List(map[string][]string{})
	if err != nil {
		t.Fatal(err)
	}
	if len(res.Items) != 0 || res.Total != 0 {
		t.Fatalf("빈 폴더 결과 %+v", res)
	}
}
