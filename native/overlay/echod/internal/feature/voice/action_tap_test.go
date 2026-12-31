package voice

import "testing"

func TestRingingActionTapPreemptsFirstRunSetup(t *testing.T) {
	owner.mu.Lock()
	before := owner.fn
	claimed := 0
	owner.fn = func() bool { claimed++; return true }
	owner.mu.Unlock()
	t.Cleanup(func() { owner.mu.Lock(); owner.fn = before; owner.mu.Unlock() })
	sound(t)
	v := &Voice{}
	v.actionTap()
	if ringing.Load() {
		t.Fatal("setup swallowed alarm stop")
	}
	if claimed != 0 {
		t.Fatal("ringing press reached setup owner")
	}
	// Idle setup still owns a press, without starting a microphone turn.
	v.actionTap()
	if claimed != 1 {
		t.Fatal("idle setup did not retain its press")
	}
}
