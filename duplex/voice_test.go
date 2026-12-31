package voice

import (
	"bytes"
	"context"
	"encoding/binary"
	"testing"
)

type duplexSink struct{ size, cleared int }

func (p *duplexSink) Queued() int             { return p.size }
func (p *duplexSink) Drain()                  { p.cleared += p.size; p.size = 0 }
func (p *duplexSink) PlayVoice(frame []int16) { p.size += len(frame) }
func TestDuplexInterrupt(t *testing.T) {
	var stream bytes.Buffer
	for _, n := range []uint32{1920, 1920, 0xffffffff, 960, 0} {
		binary.Write(&stream, binary.BigEndian, n)
		if n <= 1920 {
			stream.Write(make([]byte, n))
		}
	}
	var sink duplexSink
	if err := duplexPlay(context.Background(), &stream, &sink); err != nil {
		t.Fatal(err)
	}
	if sink.cleared != 1280 || sink.size != 320 {
		t.Fatalf("bad flush %+v", sink)
	}
	for _, n := range []uint32{3, 1922, 0xfffffffe, 640} {
		stream.Reset()
		binary.Write(&stream, binary.BigEndian, n)
		if duplexPlay(context.Background(), &stream, &sink) == nil {
			t.Fatal("accepted invalid frame", n)
		}
	}
}

type levelSink struct {
	duplexSink
	pcm []int16
}

func (p *levelSink) PlayVoice(x []int16) { p.pcm = append(p.pcm, x...) }

func TestDuplexSpeechLevel(t *testing.T) {
	var stream bytes.Buffer
	for _, amplitude := range []int16{0, 1000, 32767, -32768} {
		binary.Write(&stream, binary.BigEndian, uint32(1920))
		for i := 0; i < 960; i++ {
			binary.Write(&stream, binary.LittleEndian, amplitude)
		}
	}
	binary.Write(&stream, binary.BigEndian, uint32(0))
	var output levelSink
	if err := duplexPlay(context.Background(), &stream, &output); err != nil {
		t.Fatal(err)
	}
	if len(output.pcm) != 2560 {
		t.Fatal(len(output.pcm))
	}
	for i, v := range output.pcm {
		switch i / 640 {
		case 0:
			if v != 0 {
				t.Fatal("amplified silence")
			}
		case 1:
			if v < 2000 || v > 2501 {
				t.Fatal("quiet speech gain", v)
			}
		case 2:
			if v <= 0 || v == 32767 {
				t.Fatal("positive peak", v)
			}
		case 3:
			if v >= 0 || v == -32768 {
				t.Fatal("negative peak", v)
			}
		}
	}
}

func TestSpeechGate(t *testing.T) {
	var g speechGate
	feed := func(level int16, playing bool) int16 {
		var f [320]int16
		for i := range f {
			f[i] = level
		}
		return int16(binary.LittleEndian.Uint16(g.process(f[:], playing)))
	}
	for i := 0; i < 30; i++ {
		if feed(390, false) != 0 {
			t.Fatal("quiet speech leaked")
		}
	}
	for i := 0; i < 5; i++ {
		feed(1800, false)
	}
	if feed(1800, false) != 1800 {
		t.Fatal("missed foreground")
	}
	for i := 0; i < 30; i++ {
		feed(390, false)
	}
	for i := 0; i < 30; i++ {
		if feed(700, true) != 0 {
			t.Fatal("background interrupted reply")
		}
	}
	feed(1500, true)
	for i := 0; i < 8; i++ {
		if feed(0, true) != 0 {
			t.Fatal("single impulse passed")
		}
	}
	for i := 0; i < 5; i++ {
		feed(1400, true)
	}
	if feed(1400, true) != 1400 {
		t.Fatal("missed interruption")
	}
	if len(g.process([]int16{42}, false)) != 640 || g.short != 1 {
		t.Fatal("short read")
	}
}
