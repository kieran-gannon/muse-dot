package mic

import "testing"

func TestDuplexOverlap(t *testing.T) {
	tap := duplexTap{}
	input := []int16{800, -800}
	ref := []int16{3000, -3000}
	for i := 0; i < 40; i++ {
		if !tap.observe(input, []int16{30, -30}, ref) || !tap.suppress {
			t.Fatal("echo passed")
		}
	}
	if tap.observe(input, []int16{690, -690}, ref) || tap.suppress {
		t.Fatal("lost speech")
	}
	for i := 0; i < 10; i++ {
		tap.observe(input, []int16{20, -20}, ref)
	}
	if !tap.suppress {
		t.Fatal("failed to restore suppression")
	}
	for i := 0; i < 10; i++ {
		tap.observe(input, input, []int16{0, 0})
	}
	if tap.suppress {
		t.Fatal("lost quiet speech")
	}
}

func TestDelayedEchoAndInterruption(t *testing.T) {
	var tap duplexTap
	var ref, echo, quiet, voice [FrameSamples]int16
	seed := uint32(123)
	next := func() int16 { seed = seed*1664525 + 1013904223; return int16(seed>>16) / 8 }
	for i := range ref {
		ref[i] = next()
		echo[i] = -ref[i] / 3
		voice[i] = next()
	}
	for i := 0; i < 40; i++ {
		tap.observe(ref[:], quiet[:], ref[:])
	}
	for i := 0; i < 7; i++ {
		tap.observe(quiet[:], quiet[:], quiet[:])
	}
	if !tap.observe(echo[:], echo[:], quiet[:]) || tap.matched != 1 {
		t.Fatal("160 ms inverted speaker echo opened input")
	}
	if tap.observe(voice[:], voice[:], ref[:]) {
		t.Fatal("independent interruption blocked")
	}
	for i := 0; i < 10; i++ {
		tap.observe(quiet[:], quiet[:], quiet[:])
	}
	if tap.suppress || tap.matchesPlayback(ref[:], .68) {
		t.Fatal("stale playback after tail")
	}
}
