package main

import (
	"errors"
	"fmt"
	"image"
	_ "image/gif"
	_ "image/jpeg"
	_ "image/png"
	"io/fs"
	"log"
	"mime"
	"net/http"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

type GalleryRoot struct {
	Index int    `json:"index"`
	Label string `json:"label"`
	Path  string `json:"path"`
}

type MediaItem struct {
	P     string `json:"p"`
	Root  string `json:"root"`
	RootI int    `json:"rootIndex"`
	Rel   string `json:"rel"`
	Name  string `json:"name"`
	Kind  string `json:"kind"`
	Ext   string `json:"ext"`
	Size  int64  `json:"size"`
	Mod   string `json:"mtime"`
	W     int    `json:"w,omitempty"`
	H     int    `json:"h,omitempty"`
	Badge string `json:"badge"`
}

type Gallery struct {
	roots  []GalleryRoot
	max    int
	depth  int
	log    *log.Logger
	ffmpeg string
	thumbs *Thumbs

	mu        sync.RWMutex
	scanMu    sync.Mutex
	items     []MediaItem
	truncated bool
	scannedAt time.Time
}

func NewGallery(cfg Config, lg *log.Logger) (*Gallery, error) {
	g := &Gallery{max: cfg.GalleryMax, depth: cfg.GalleryDepth, log: lg}
	if g.max <= 0 {
		g.max = 5000
	}
	if g.depth <= 0 {
		g.depth = 3
	}
	if g.depth > 6 {
		g.depth = 6
	}
	seen := map[string]bool{}
	for _, d := range cfg.GalleryDirs {
		abs, err := filepath.Abs(expandHome(d))
		if err != nil {
			continue
		}
		if st, err := os.Stat(abs); err != nil || !st.IsDir() {
			lg.Printf("[gallery] 폴더 없음(건너뜀): %s", abs)
			continue
		}
		if seen[abs] {
			continue
		}
		seen[abs] = true
		g.roots = append(g.roots, GalleryRoot{Index: len(g.roots), Label: filepath.Base(abs), Path: abs})
	}
	ff := cfg.FFMPEG
	if ff == "" {
		ff = toolLookup("ffmpeg")
	}
	g.ffmpeg = ff
	g.thumbs = NewThumbs(filepath.Join(cfg.DataDir, "thumbs"), ff, lg)
	return g, nil
}

func expandHome(p string) string {
	if strings.HasPrefix(p, "~/") {
		return filepath.Join(homeDir(), p[2:])
	}
	return p
}

type GalleryInfo struct {
	Dirs  []string `json:"dirs"`
	Total int      `json:"total"`
}

func (g *Gallery) Info() GalleryInfo {
	g.ensureScan()
	g.mu.RLock()
	defer g.mu.RUnlock()
	dirs := make([]string, 0, len(g.roots))
	for _, r := range g.roots {
		dirs = append(dirs, r.Path)
	}
	return GalleryInfo{Dirs: dirs, Total: len(g.items)}
}

func (g *Gallery) FFmpegPath() string { return g.ffmpeg }

// CachedCount 는 스캔을 새로 돌리지 않고 지금까지 센 개수만 돌려준다(/health 용 — 6초 제한).
func (g *Gallery) CachedCount() int {
	g.mu.RLock()
	defer g.mu.RUnlock()
	return len(g.items)
}

// ensureScan 은 15초 캐시로 폴더를 훑는다.
func (g *Gallery) ensureScan() {
	g.mu.RLock()
	fresh := time.Since(g.scannedAt) < 15*time.Second
	g.mu.RUnlock()
	if fresh {
		return
	}
	g.scanMu.Lock()
	defer g.scanMu.Unlock()
	g.mu.RLock()
	if time.Since(g.scannedAt) < 15*time.Second {
		g.mu.RUnlock()
		return
	}
	g.mu.RUnlock()

	items, truncated := g.scan()

	g.mu.Lock()
	g.items = items
	g.truncated = truncated
	g.scannedAt = time.Now()
	g.mu.Unlock()
}

func (g *Gallery) scan() ([]MediaItem, bool) {
	var items []MediaItem
	truncated := false
	for _, root := range g.roots {
		rootAbs := root.Path
		count := 0
		_ = filepath.WalkDir(rootAbs, func(p string, d fs.DirEntry, err error) error {
			if err != nil {
				return nil
			}
			if d.IsDir() {
				name := d.Name()
				if p != rootAbs && (strings.HasPrefix(name, ".") || name == "Android" || name == "node_modules" || name == "__pycache__") {
					return filepath.SkipDir
				}
				rel, _ := filepath.Rel(rootAbs, p)
				if rel != "." && strings.Count(rel, string(os.PathSeparator)) >= g.depth {
					return filepath.SkipDir
				}
				return nil
			}
			if strings.HasPrefix(d.Name(), ".") {
				return nil
			}
			if len(items) >= g.max {
				truncated = true
				return filepath.SkipAll
			}
			ext := strings.ToLower(strings.TrimPrefix(filepath.Ext(p), "."))
			kind := kindOf(ext)
			if kind == "" {
				return nil
			}
			info, err := d.Info()
			if err != nil {
				return nil
			}
			rel, err := filepath.Rel(rootAbs, p)
			if err != nil {
				return nil
			}
			rel = filepath.ToSlash(rel)
			it := MediaItem{
				P:     fmt.Sprintf("%d/%s", root.Index, rel),
				Root:  root.Label,
				RootI: root.Index,
				Rel:   rel,
				Name:  d.Name(),
				Kind:  kind,
				Ext:   ext,
				Size:  info.Size(),
				Mod:   info.ModTime().In(KST).Format(time.RFC3339),
				Badge: badgeFor(kind, ext, info.Size()),
			}
			if kind == "image" {
				if f, err := os.Open(p); err == nil {
					if cfg, _, err := image.DecodeConfig(f); err == nil {
						it.W, it.H = cfg.Width, cfg.Height
					}
					f.Close()
				}
			}
			items = append(items, it)
			count++
			return nil
		})
	}
	return items, truncated
}

func kindOf(ext string) string {
	switch ext {
	case "mp4", "mov", "m4v", "webm", "mkv", "avi":
		return "video"
	case "jpg", "jpeg", "png", "gif", "webp", "bmp", "heic":
		return "image"
	case "md", "txt", "srt", "json", "pdf":
		return "doc"
	}
	return ""
}

func badgeFor(kind, ext string, size int64) string {
	switch kind {
	case "video":
		return strings.ToUpper(ext) + " · " + humanBytes(size)
	case "image":
		return strings.ToUpper(ext) + " · " + humanBytes(size)
	}
	return strings.ToUpper(ext) + " · " + humanBytes(size)
}

type listResult struct {
	OK        bool          `json:"ok"`
	Items     []MediaItem   `json:"items"`
	Total     int           `json:"total"`
	Matched   int           `json:"matched"`
	Truncated bool          `json:"truncated"`
	Roots     []GalleryRoot `json:"roots"`
	ScannedAt string        `json:"scannedAt"`
}

func (g *Gallery) List(q map[string][]string) (*listResult, error) {
	get := func(k, def string) string {
		if vs, ok := q[k]; ok && len(vs) > 0 {
			return vs[0]
		}
		return def
	}
	if get("refresh", "") == "1" {
		g.mu.Lock()
		g.scannedAt = time.Time{}
		g.mu.Unlock()
	}
	g.ensureScan()
	g.mu.RLock()
	items := make([]MediaItem, len(g.items))
	copy(items, g.items)
	truncated := g.truncated
	scannedAt := g.scannedAt
	g.mu.RUnlock()

	query := strings.ToLower(strings.TrimSpace(get("q", "")))
	rootFilter := strings.TrimSpace(get("root", ""))
	kindFilter := strings.TrimSpace(get("kind", ""))

	filtered := make([]MediaItem, 0, len(items))
	for _, it := range items {
		if query != "" && !strings.Contains(strings.ToLower(it.Rel), query) {
			continue
		}
		if rootFilter != "" && rootFilter != "all" {
			if strconv.Itoa(it.RootI) != rootFilter && !strings.EqualFold(it.Root, rootFilter) {
				continue
			}
		}
		if kindFilter != "" && kindFilter != "all" && it.Kind != kindFilter {
			continue
		}
		filtered = append(filtered, it)
	}
	sortItems(filtered, get("sort", "newest"))
	limit := 200
	if v, err := strconv.Atoi(get("limit", "200")); err == nil && v > 0 && v <= 1000 {
		limit = v
	}
	offset := 0
	if v, err := strconv.Atoi(get("offset", "0")); err == nil && v >= 0 {
		offset = v
	}
	if offset > len(filtered) {
		offset = len(filtered)
	}
	end := offset + limit
	if end > len(filtered) {
		end = len(filtered)
	}
	page := filtered[offset:end]
	if page == nil {
		page = []MediaItem{}
	}
	return &listResult{
		OK: true, Items: page, Total: len(items), Matched: len(filtered),
		Truncated: truncated, Roots: g.roots,
		ScannedAt: scannedAt.In(KST).Format(time.RFC3339),
	}, nil
}

func sortItems(items []MediaItem, mode string) {
	switch mode {
	case "oldest":
		sort.SliceStable(items, func(i, j int) bool { return items[i].Mod < items[j].Mod })
	case "name":
		sort.SliceStable(items, func(i, j int) bool { return strings.ToLower(items[i].Name) < strings.ToLower(items[j].Name) })
	case "size":
		sort.SliceStable(items, func(i, j int) bool { return items[i].Size > items[j].Size })
	default:
		sort.SliceStable(items, func(i, j int) bool { return items[i].Mod > items[j].Mod })
	}
}

// Resolve 는 "0/rel/path" 를 실제 파일 경로로 바꾸고 루트 밖 탈출을 막는다.
func (g *Gallery) Resolve(p string) (string, GalleryRoot, error) {
	if p == "" {
		return "", GalleryRoot{}, errors.New("p 파라미터가 필요합니다")
	}
	idxStr, rel, ok := strings.Cut(p, "/")
	if !ok {
		return "", GalleryRoot{}, errors.New("p 형식은 0/상대경로 입니다")
	}
	idx, err := strconv.Atoi(idxStr)
	if err != nil || idx < 0 || idx >= len(g.roots) {
		return "", GalleryRoot{}, errors.New("없는 폴더 번호입니다")
	}
	rel = path.Clean("/" + rel)[1:]
	if rel == "" || strings.Contains(rel, "..") {
		return "", GalleryRoot{}, errors.New("잘못된 경로입니다")
	}
	root := g.roots[idx]
	full := filepath.Join(root.Path, filepath.FromSlash(rel))
	realRoot, err1 := filepath.EvalSymlinks(root.Path)
	realFull, err2 := filepath.EvalSymlinks(full)
	if err1 == nil && err2 == nil {
		relCheck, err := filepath.Rel(realRoot, realFull)
		if err != nil || strings.HasPrefix(relCheck, "..") || filepath.IsAbs(relCheck) {
			return "", GalleryRoot{}, errors.New("폴더 밖 경로는 열 수 없습니다")
		}
		full = realFull
	}
	st, err := os.Stat(full)
	if err != nil || st.IsDir() {
		return "", GalleryRoot{}, errors.New("파일을 찾지 못했습니다")
	}
	return full, root, nil
}

var mediaTypes = map[string]string{
	"mp4": "video/mp4", "m4v": "video/mp4", "mov": "video/quicktime",
	"webm": "video/webm", "mkv": "video/x-matroska", "avi": "video/x-msvideo",
	"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
	"gif": "image/gif", "webp": "image/webp", "bmp": "image/bmp", "heic": "image/heic",
	"pdf": "application/pdf", "md": "text/plain; charset=utf-8",
	"txt": "text/plain; charset=utf-8", "srt": "text/plain; charset=utf-8",
	"json": "application/json; charset=utf-8",
}

func (g *Gallery) ServeMedia(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	full, _, err := g.Resolve(q.Get("p"))
	if err != nil {
		writeErr(w, 404, "not_found", err.Error())
		return
	}
	f, err := os.Open(full)
	if err != nil {
		writeErr(w, 404, "open_failed", err.Error())
		return
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil {
		writeErr(w, 500, "stat_failed", err.Error())
		return
	}
	name := filepath.Base(full)
	ext := strings.ToLower(strings.TrimPrefix(filepath.Ext(name), "."))
	ct := mediaTypes[ext]
	if ct == "" {
		ct = mime.TypeByExtension("." + ext)
	}
	if ct == "" {
		ct = "application/octet-stream"
	}
	w.Header().Set("Content-Type", ct)
	w.Header().Set("Cache-Control", "private, max-age=3600")
	if q.Get("dl") == "1" {
		w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename*=UTF-8''%s`, pathEscape(name)))
	} else {
		w.Header().Set("Content-Disposition", fmt.Sprintf(`inline; filename*=UTF-8''%s`, pathEscape(name)))
	}
	w.Header().Set("X-Content-Type-Options", "nosniff")
	http.ServeContent(w, r, name, st.ModTime(), f)
}

func (g *Gallery) ServeThumb(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	full, root, err := g.Resolve(q.Get("p"))
	if err != nil {
		writeErr(w, 404, "not_found", err.Error())
		return
	}
	st, err := os.Stat(full)
	if err != nil {
		writeErr(w, 404, "stat_failed", err.Error())
		return
	}
	wid := 360
	if v, err := strconv.Atoi(q.Get("w")); err == nil && v >= 120 && v <= 900 {
		wid = v
	}
	ext := strings.ToLower(strings.TrimPrefix(filepath.Ext(full), "."))
	kind := kindOf(ext)
	rel, _ := filepath.Rel(root.Path, full)
	thumb, err := g.thumbs.Get(full, root.Label+"/"+filepath.ToSlash(rel), st.ModTime(), st.Size(), kind, ext, wid)
	if err != nil {
		writeErr(w, 500, "thumb_failed", err.Error())
		return
	}
	w.Header().Set("Content-Type", "image/jpeg")
	w.Header().Set("Cache-Control", "private, max-age=604800")
	http.ServeFile(w, r, thumb)
}

func pathEscape(s string) string {
	var b strings.Builder
	for i := 0; i < len(s); i++ {
		c := s[i]
		if (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '-' || c == '_' || c == '.' || c == '~' {
			b.WriteByte(c)
		} else {
			b.WriteString(fmt.Sprintf("%%%02X", c))
		}
	}
	return b.String()
}
