package voice

import (
	"context"
	"encoding/binary"
	"github.com/HuskerMinion/techo5/echod/internal/config"
	"github.com/HuskerMinion/techo5/echod/internal/feature/wakeword"
	"github.com/HuskerMinion/techo5/echod/internal/lib/safe"
	"io"
	"log/slog"
	"net"
	"time"
)

// Only the experimental build knows about this local socket. Once any
// audio is submitted we never retry a request on the legacy endpoint.
type liveTurn struct {
	conn net.Conn
	err  error
}

func startLive(ctx context.Context, follow bool) *liveTurn {
	if !wakeword.MuseLive() {
		return nil
	}
	brain := config.Get().Brain
	if brain.Mode != config.BrainHermes || brain.LLM != "http://127.0.0.1:8792" || len(brain.Key) < 32 {
		return nil
	}
	c, err := net.DialTimeout("tcp", "127.0.0.1:8793", 150*time.Millisecond)
	if err != nil {
		return nil
	}
	context.AfterFunc(ctx, func() { c.Close() })
	flag := byte(0)
	if follow {
		flag = 1
	}
	c.SetWriteDeadline(time.Now().Add(200 * time.Millisecond))
	_, err = c.Write(append([]byte{flag}, []byte(brain.Key)...))
	return &liveTurn{conn: c, err: err}
}

func (t *liveTurn) send(frame []byte) {
	if t.err != nil {
		return
	}
	packet := make([]byte, len(frame)+4)
	binary.BigEndian.PutUint32(packet, uint32(len(frame)))
	copy(packet[4:], frame)
	t.conn.SetWriteDeadline(time.Now().Add(200 * time.Millisecond))
	_, t.err = t.conn.Write(packet)
}

func (d *direct) finishLive(ctx context.Context, t *liveTurn) {
	safe.Go("live reply", func() {
		defer t.conn.Close()
		t.send(nil)
		t.conn.SetReadDeadline(time.Now().Add(85 * time.Second))
		total := 0
		complete := false
		for t.err == nil && ctx.Err() == nil {
			var size [4]byte
			if _, err := io.ReadFull(t.conn, size[:]); err != nil {
				break
			}
			n := binary.BigEndian.Uint32(size[:])
			if n == 0 {
				complete = total > 0
				break
			}
			if n > 192000 || n%2 != 0 || total > 4<<20 {
				break
			}
			pcm := make([]byte, n)
			if _, err := io.ReadFull(t.conn, pcm); err != nil {
				break
			}
			total += len(pcm)
			d.postHermesAudio(ctx, hermesReply{Audio: pcm, Rate: 24000})
		}
		if ctx.Err() != nil {
			return
		}
		if !complete {
			slog.Warn("incomplete live Muse reply")
			if total == 0 {
				d.post(event{kind: evError, code: "live-ended", msg: "Muse call ended"})
				return
			}
		}
		d.post(event{kind: evStreamEnd})
		d.post(event{kind: evRunEnd})
	})
}
