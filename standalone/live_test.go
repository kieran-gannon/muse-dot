package voice

import (
	"bytes"
	"context"
	"encoding/binary"
	"io"
	"net"
	"testing"
	"time"
)

func TestMuseLiveFraming(t *testing.T) {
	client, server := net.Pipe()
	defer server.Close()
	defer client.Close()
	events := make(chan event, 5)
	d := newDirect(func(e event) { events <- e })
	d.ctx = context.Background()
	d.live = &liveTurn{conn: client}
	done := make(chan error, 1)
	go func() {
		if err := d.Audio([]byte{3, 0, 5, 0}); err != nil {
			done <- err
			return
		}
		done <- d.End()
	}()
	server.SetDeadline(time.Now().Add(2 * time.Second))
	data := make([]byte, 12)
	if _, err := io.ReadFull(server, data); err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(data, []byte{0, 0, 0, 4, 3, 0, 5, 0, 0, 0, 0, 0}) {
		t.Fatal(data)
	}
	if err := <-done; err != nil {
		t.Fatal(err)
	}
	binary.BigEndian.PutUint32(data, 1920)
	if _, err := server.Write(append(data[:4], make([]byte, 1924)...)); err != nil {
		t.Fatal(err)
	}
	for _, expected := range []eventKind{evStreamAudio, evStreamEnd, evRunEnd} {
		select {
		case e := <-events:
			if e.kind != expected {
				t.Fatalf("got %v want %v", e.kind, expected)
			}
		case <-time.After(time.Second):
			t.Fatal("missing event")
		}
	}
}
