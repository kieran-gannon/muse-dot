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
