package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"sync"
	"time"
)

// Store 는 deals.json 하나를 원자적으로 관리한다(외부 DB 없이 Termux 에서 바로 동작).
type Store struct {
	path  string
	mu    sync.RWMutex
	state DealState
	dirty bool
}

func NewStore(path string) *Store {
	return &Store{path: path, state: DealState{}}
}

func (s *Store) Load() error {
	b, err := os.ReadFile(s.path)
	if err != nil {
		return err
	}
	var st DealState
	if err := json.Unmarshal(b, &st); err != nil {
		return err
	}
	if st.History == nil {
		st.History = map[string][]PricePoint{}
	}
	if st.LastAlert == nil {
		st.LastAlert = map[string]time.Time{}
	}
	if st.FindPrev == nil {
		st.FindPrev = map[string]int64{}
	}
	s.mu.Lock()
	s.state = st
	s.mu.Unlock()
	return nil
}

func (s *Store) Update(fn func(*DealState)) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.state.History == nil {
		s.state.History = map[string][]PricePoint{}
	}
	if s.state.LastAlert == nil {
		s.state.LastAlert = map[string]time.Time{}
	}
	if s.state.FindPrev == nil {
		s.state.FindPrev = map[string]int64{}
	}
	fn(&s.state)
	s.state.UpdatedAt = time.Now().In(KST)
	s.dirty = true
}

func (s *Store) Flush() error {
	s.mu.Lock()
	if !s.dirty {
		s.mu.Unlock()
		return nil
	}
	b, err := json.MarshalIndent(&s.state, "", "  ")
	s.dirty = false
	s.mu.Unlock()
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(s.path), 0o755); err != nil {
		return err
	}
	tmp := s.path + ".tmp"
	if err := os.WriteFile(tmp, b, 0o600); err != nil {
		return err
	}
	return os.Rename(tmp, s.path)
}

// Snapshot 은 깊은 복사본을 돌려준다(JSON 응답용).
func (s *Store) Snapshot() DealState {
	s.mu.RLock()
	defer s.mu.RUnlock()
	b, err := json.Marshal(&s.state)
	if err != nil {
		return DealState{}
	}
	var out DealState
	_ = json.Unmarshal(b, &out)
	return out
}

// Get 은 읽기 전용 접근(콜백 안에서 상태를 바꾸지 말 것).
func (s *Store) View(fn func(*DealState)) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	fn(&s.state)
}
