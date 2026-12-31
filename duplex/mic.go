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
	matched                                 int
	historyActive                           bool
	history                                 [9 * (FrameSamples / 4)]int32
}

func duplexPower(x []int16) float64 {
	var sum float64
	for _, s := range x {
		sum += float64(s) * float64(s)
	}
	return sum / float64(max(len(x), 1))
}

// Compare the pre-leveler residual with up to 160 ms of speaker history.
// Average groups of four samples to keep the lag search cheap on ARM.
// Squared normalized correlation tolerates gain changes and inverted echoes.
func (t *duplexTap) matchesPlayback(signal []int16, threshold float64) bool {
	const n = FrameSamples / 4
	if len(signal) != FrameSamples {
		return false
	}
	var x [n]int32
	var energy int64
	for i := range x {
		v := mono4(signal[i*4:])
		x[i] = v
		energy += int64(v) * int64(v)
	}
	if energy == 0 {
		return false
	}
	var power int64
	for i, v := range t.history[:] {
		power += int64(v) * int64(v)
		if i < n-1 {
			continue
		}
		window := t.history[i+1-n : i+1]
		if power > 100*n {
			var dot int64
			for j, y := range window {
				dot += int64(x[j]) * int64(y)
			}
			if float64(dot)*float64(dot) > threshold*threshold*float64(power)*float64(energy) {
				return true
			}
		}
		power -= int64(window[0]) * int64(window[0])
	}
	return false
}

func mono4(x []int16) int32 {
	return (int32(x[0]) + int32(x[1]) + int32(x[2]) + int32(x[3])) / 4
}

func (t *duplexTap) observe(input, residual, ref []int16) bool {
	r := duplexPower(ref)
	t.refPeak = max(r, t.refPeak*.60)
	if r > 100 {
		t.tail = 9
	} else if t.tail > 0 {
		t.tail--
	}
	if t.tail == 0 {
		t.suppress = false
		t.near = 0
		if t.historyActive {
			clear(t.history[:])
			t.historyActive = false
		}
		return false
	}
	t.far++
	if len(ref) == FrameSamples {
		const n = FrameSamples / 4
		t.historyActive = true
		copy(t.history[:], t.history[n:])
		for i := 0; i < n; i++ {
			t.history[len(t.history)-n+i] = mono4(ref[4*i:])
		}
	}
	// A strong residual relative to both input and playback suggests
	// overlapping speech. Give the filter time to learn a cold path first.
	err, raw := duplexPower(residual), duplexPower(input)
	if t.far > 32 && err > max(144.0, t.refPeak*.005) && err > raw*.44 {
		// When cancellation barely reduces energy, compare the raw mic
		// instead. A misaligned filter can distort its own residual.
		// A match cannot start or extend an interruption, but let the
		// existing speech hold expire normally to protect brief pauses.
		signal, threshold := residual, .91
		if err > raw*.80 {
			signal, threshold = input, .68
		}
		if t.matchesPlayback(signal, threshold) {
			t.matched++
			t.near = max(0, t.near-1)
		} else {
			t.near = 7
		}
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
		slog.Info("duplex capture", "frames", t.total, "far", t.far, "overlap", t.passed, "echo_matches", t.matched, "drops", t.dropped)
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
