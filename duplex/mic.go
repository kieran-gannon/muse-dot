package mic

import (
	"errors"
	"log/slog"
)

// A call has one extra tap on the processed microphone. Estimate residual
// echo before the leveler boosts it. Never change the frames for other users.
type duplexTap struct {
	frames                                  chan []int16
	far, near, tail, total, passed, dropped int
	refPeak                                 float64
	suppress                                bool
}

func duplexPower(x []int16) float64 {
	var sum float64
	for _, s := range x {
		sum += float64(s) * float64(s)
	}
	return sum / float64(max(len(x), 1))
}

func (t *duplexTap) observe(input, residual, ref []int16) bool {
	r := duplexPower(ref)
	t.refPeak = max(r, t.refPeak*.60)
	if r > 100 {
		t.tail = 6
	} else if t.tail > 0 {
		t.tail--
	}
	if t.tail == 0 {
		t.suppress = false
		t.near = 0
		return false
	}
	t.far++
	// A strong residual relative to both input and playback suggests
	// overlapping speech. Give the filter time to learn a cold path first.
	err := duplexPower(residual)
	if t.far > 32 && err > max(144.0, t.refPeak*.005) && err > duplexPower(input)*.44 {
		t.near = 7
	} else if t.near > 0 {
		t.near--
	}
	t.suppress = t.near == 0
	if !t.suppress {
		t.passed++
	}
	return t.suppress
}

func (s *Source) Duplex() (<-chan []int16, func(), error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.duplex != nil || !s.canceling || s.cancel == nil {
		return nil, nil, errors.New("duplex requires echo cancellation")
	}
	t := &duplexTap{frames: make(chan []int16, 8)}
	s.duplex = t
	s.cancel.filter.SetAdapting(true)
	return t.frames, func() {
		s.mu.Lock()
		defer s.mu.Unlock()
		if s.duplex != t {
			return
		}
		s.duplex = nil
		s.cancel.filter.SetAdapting(true)
		slog.Info("duplex capture", "frames", t.total, "far", t.far, "overlap", t.passed, "drops", t.dropped)
	}, nil
}

func (s *Source) duplexFrame(frame []int16, cut bool) {
	t := s.duplex
	if t == nil {
		return
	}
	t.total++
	if cut || !s.canceling || t.suppress {
		frame = make([]int16, len(frame))
	}
	select {
	case t.frames <- frame:
	default:
		t.dropped++
	}
}
