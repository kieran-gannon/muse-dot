package voice

import (
	"github.com/HuskerMinion/techo5/echod/internal/config"
	"testing"
)

func TestMusicPreventsQuestionContinuation(t *testing.T) {
	for _, playing := range []bool{false, true} {
		c := thinkingTurn(t)
		old := followUpMusicPlaying
		followUpMusicPlaying = func() bool { return playing }
		c.handle(event{kind: evContinue})
		followUpMusicPlaying = old
		if (c.pending != nil) == playing {
			t.Fatalf("playing=%v, pending=%v", playing, c.pending != nil)
		}
	}
}

func TestMusicPreventsAlreadyQueuedFollowUp(t *testing.T) {
	c := thinkingTurn(t)
	old := followUpMusicPlaying
	followUpMusicPlaying = func() bool { return true }
	defer func() { followUpMusicPlaying = old }()
	if c.start(nextTurn{slot: 0, followUp: true}) {
		t.Fatal("follow-up opened over music")
	}
}

func TestMusicPreventsOrdinaryPostReplyListening(t *testing.T) {
	c := thinkingTurn(t)
	if err := config.Set().Wake(0).FollowUp(5); err != nil {
		t.Fatal(err)
	}
	if err := config.Set().Wake(0).FollowUps(2); err != nil {
		t.Fatal(err)
	}
	old := followUpMusicPlaying
	followUpMusicPlaying = func() bool { return true }
	defer func() { followUpMusicPlaying = old }()
	c.phase = phaseReplying
	c.handle(event{kind: evPlayed})
	if c.pending != nil || c.phase != phaseIdle {
		t.Fatalf("music reopened microphone: phase=%v pending=%v", c.phase, c.pending != nil)
	}
}
