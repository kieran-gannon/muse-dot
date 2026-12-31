package voice

import (
	"context"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"math"
	"net"
	"os"
	"time"

	"github.com/HuskerMinion/techo5/echod/internal/config"
	"github.com/HuskerMinion/techo5/echod/internal/feature/media"
	"github.com/HuskerMinion/techo5/echod/internal/feature/phone"
	"github.com/HuskerMinion/techo5/echod/internal/feature/ring"
	"github.com/HuskerMinion/techo5/echod/internal/feature/wakeword"
	"github.com/HuskerMinion/techo5/echod/internal/hardware/speaker"
	"github.com/HuskerMinion/techo5/echod/internal/lib/safe"
)

const duplexSocket = "/data/rootdot/muse/root/run/musegadget/duplex.sock"

func (c *conversation) tryDuplex(n nextTurn) bool {
	if n.slot != 0 || n.followUp || n.continued || n.asked || c.source == nil {
		return false
	}
	if _, ok := c.be.(*direct); !ok {
		return false
	}
	if _, err := os.Stat("/run/muse-duplex.enabled"); err != nil {
		return false
	}
	b := config.Get().Brain
	if b.Mode != config.BrainHermes || b.LLM != "http://127.0.0.1:8792" || !config.Get().Microphone.Cancel || ring.IsSounding() || phone.Get().Busy() {
		return false
	}
	conn, err := net.DialTimeout("unix", duplexSocket, 100*time.Millisecond)
	if err != nil {
		return false
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Minute)
	c.duplexCancel = cancel
	c.duplexSerial++
	id := c.duplexSerial
	c.shown = State{}
	c.enter(phaseListening)
	c.turn.Listening()
	c.reply = reply{}
	c.arm(30 * time.Minute)
	if effect := wakeword.Effect(0); effect != "" {
		c.claim.Play(effect, c.ring.Base())
	}
	skipUntil := time.Now().Add(toneEnds(0, false))
	held := c.sound.ClaimSpeech("muse-duplex", func(owner context.Context, p *speaker.Player) error {
		stop := context.AfterFunc(owner, cancel)
		defer stop()
		defer conn.Close()
		return c.duplexAudio(ctx, conn, p, skipUntil)
	})
	slog.Info("duplex listening")
	safe.Go("duplex completion", func() {
		<-held.Done()
		conn.Close()
		cancel()
		if err := held.Err(); err != nil {
			slog.Warn("duplex stopped", "reason", err, "preempted", held.Preempted(), "stopped", held.Stopped())
		}
		c.postSure(event{kind: evDuplexDone, reply: id})
	})
	return true
}

func (c *conversation) duplexAudio(ctx context.Context, conn net.Conn, p *speaker.Player, skip time.Time) error {
	frames, release, err := c.source.Duplex()
	if err != nil {
		return err
	}
	defer release()
	ctx, cancel := context.WithCancelCause(ctx)
	stop := context.AfterFunc(ctx, func() { conn.Close() })
	defer stop()
	finished := make(chan struct{})
	go func() {
		defer close(finished)
		var gate speechGate
		defer func() {
			slog.Info("duplex input", "openings", gate.opens, "short", gate.short, "peak_rms", int(gate.peak))
		}()
		for {
			select {
			case <-ctx.Done():
				return
			case f, ok := <-frames:
				if !ok {
					cancel(errors.New("microphone subscription ended"))
					return
				}
				muted, readErr := c.muted()
				switch {
				case readErr != nil:
					cancel(fmt.Errorf("mute switch: %w", readErr))
					return
				case muted:
					cancel(errors.New("microphone muted"))
					return
				case ring.IsSounding():
					cancel(errors.New("alarm or timer ringing"))
					return
				case phone.Get().Busy():
					cancel(errors.New("phone took audio"))
					return
				case !config.Get().Microphone.Cancel:
					cancel(errors.New("echo control disabled"))
					return
				}
				if time.Now().Before(skip) {
					continue
				}
				// ALSA can return short reads. The Unix stream has no packet boundaries.
				data := gate.process(f, p.Queued() > 0)
				if len(data) == 0 {
					continue
				}
				conn.SetWriteDeadline(time.Now().Add(time.Second))
				if _, err := conn.Write(data); err != nil {
					cancel(fmt.Errorf("microphone send: %w", err))
					return
				}
			}
		}
	}()
	defer func() { cancel(nil); conn.Close(); <-finished }()
	p.MuseSpeech(true)
	defer p.MuseSpeech(false)
	err = duplexPlay(ctx, conn, p)
	if err != nil && context.Cause(ctx) != nil {
		return context.Cause(ctx)
	}
	return err
}

// Keep a short lookback so a sustained onset retains its first consonants.
// Estimate the caller's level from recent speech. This is not speaker ID.
type speechGate struct {
	history                                  [5][640]byte
	index, hits, hold, playing, opens, short int
	peak                                     float64
}

func (g *speechGate) process(samples []int16, playing bool) []byte {
	if len(samples) != 320 {
		g.short++
	}
	var sum float64
	slot := &g.history[g.index]
	clear(slot[:])
	for i, x := range samples[:min(len(samples), 320)] {
		sum += float64(x) * float64(x)
		binary.LittleEndian.PutUint16(slot[i*2:], uint16(x))
	}
	rms := math.Sqrt(sum / 320)
	if playing {
		g.playing = 12
	} else if g.playing > 0 {
		g.playing--
	}
	threshold := max(450., min(900., g.peak*.35))
	if g.playing > 0 {
		threshold = max(650., min(1200., g.peak*.48))
	}
	g.peak *= .999
	if rms >= threshold {
		g.hits = min(4, g.hits+1)
	} else {
		g.hits = max(0, g.hits-1)
	}
	needed := 2
	if g.playing > 0 {
		needed = 4
	}
	if g.hits >= needed {
		if g.hold == 0 {
			g.opens++
		}
		g.hold = 16
		if g.playing == 0 {
			g.peak = max(g.peak, rms)
		}
	} else if g.hold > 0 {
		g.hold--
	}
	g.index = (g.index + 1) % len(g.history)
	out := g.history[g.index][:]
	if g.hold == 0 {
		clear(out)
	}
	return out
}

type duplexPlayer interface {
	Drain()
	Queued() int
	PlayVoice([]int16)
}

func duplexPlay(ctx context.Context, r io.Reader, p duplexPlayer) error {
	var hdr [4]byte
	var audio [1920]byte
	var samples [960]int16
	var speech media.Louder
	for {
		if _, err := io.ReadFull(r, hdr[:]); err != nil {
			return err
		}
		if ctx.Err() != nil {
			return ctx.Err()
		}
		n := binary.BigEndian.Uint32(hdr[:])
		switch n {
		case 0:
			return nil
		case 0xffffffff:
			speech = media.Louder{}
			if p.Queued() > 0 {
				p.Drain()
				slog.Info("duplex playback interrupted")
			}
			continue
		}
		if n > 1920 || n%2 != 0 {
			return errors.New("invalid duplex audio")
		}
		if _, err := io.ReadFull(r, audio[:n]); err != nil {
			return err
		}
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if p.Queued() > speaker.Rate/2 {
			return errors.New("duplex speaker stalled")
		}
		for i := 0; i < int(n)/2; i++ {
			samples[i] = int16(binary.LittleEndian.Uint16(audio[i*2:]))
		}
		// Boost quiet speech with a continuous envelope and soft-limited peaks.
		p.PlayVoice(speech.Process(media.ToVoiceRate(samples[:n/2], 24000)))
	}
}
