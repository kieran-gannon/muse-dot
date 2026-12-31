package detect

import (
	"encoding/binary"
	"errors"
	"github.com/HuskerMinion/techo5/echod/internal/lib/wake"
	"log/slog"
	"os"
	"os/exec"
	"syscall"
	"time"
)

// The SDK performs its own smoothing and thresholding. Only events cross the pipe.
type museBackend struct {
	cmd     *exec.Cmd
	in, out *os.File
	retry   time.Time
	scores  map[string]float64
	buf     [4098]byte
}

func (b *museBackend) load(m wake.Model) error {
	if m.ID != "hey_muse" {
		return errors.New("unknown Muse model")
	}
	b.close()
	b.scores = map[string]float64{}
	return b.start()
}
func (b *museBackend) start() error {
	c := exec.Command(wake.MuseRunner)
	c.Stderr = os.Stderr
	c.Env = []string{}
	c.SysProcAttr = &syscall.SysProcAttr{Credential: &syscall.Credential{Uid: 23171, Gid: 23171}}
	in, err := c.StdinPipe()
	if err != nil {
		return err
	}
	out, err := c.StdoutPipe()
	if err != nil {
		in.Close()
		return err
	}
	if err = c.Start(); err != nil {
		return err
	}
	b.cmd, b.in, b.out = c, in.(*os.File), out.(*os.File)
	if b.read(time.Now().Add(time.Second)) != 'R' {
		b.close()
		return errors.New("Muse startup failed")
	}
	return nil
}
func (b *museBackend) read(deadline time.Time) byte {
	var r [1]byte
	if b.out.SetReadDeadline(deadline) != nil {
		return 0
	}
	if n, err := b.out.Read(r[:]); n != 1 || err != nil {
		return 0
	}
	return r[0]
}
func (b *museBackend) feed(frame []int16) (map[string]float64, bool) {
	if len(frame) == 0 {
		return nil, false
	}
	if b.cmd == nil {
		if time.Now().Before(b.retry) {
			return nil, false
		}
		if err := b.start(); err != nil {
			b.retry = time.Now().Add(5 * time.Second)
			slog.Warn("Muse restart failed", "error", err)
			return nil, false
		}
	}
	deadline := time.Now().Add(100 * time.Millisecond)
	score := 0.0
	for len(frame) > 0 {
		n := min(len(frame), 2048)
		binary.LittleEndian.PutUint16(b.buf[:], uint16(n))
		for i, s := range frame[:n] {
			binary.LittleEndian.PutUint16(b.buf[2+i*2:], uint16(s))
		}
		frame = frame[n:]
		if b.in.SetWriteDeadline(deadline) == nil {
			if _, err := b.in.Write(b.buf[:2+n*2]); err == nil {
				switch b.read(deadline) {
				case '1':
					score = 1
					continue
				case '0':
					continue
				}
			}
		}
		b.close()
		b.retry = time.Now().Add(time.Second)
		slog.Warn("Muse runner disconnected")
		return nil, false
	}
	b.scores["hey_muse"] = score
	return b.scores, true
}
func (b *museBackend) failed() []string { return nil }
func (b *museBackend) unload(string)    { b.close() }
func (b *museBackend) close() {
	if b.cmd != nil {
		b.cmd.Process.Kill()
		b.cmd.Wait()
		b.cmd = nil
	}
}
