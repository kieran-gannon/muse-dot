package voice

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"

	"github.com/HuskerMinion/techo5/echod/internal/config"
)

func TestHermesVoiceAuthenticatedAudioAndReply(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer "+strings.Repeat("x", 32) || len(r.Header.Get("X-RootDot-Turn-ID")) != 32 || r.URL.Path != "/v1/voice" {
			t.Error("bad authenticated request")
		}
		_ = json.NewEncoder(w).Encode(hermesReply{Version: 1, DeviceID: "rootdot", Status: "ok", Transcript: "hello", Reply: "Hello.", Rate: 22050, Audio: []byte{0, 0}})
	}))
	defer server.Close()
	b := config.Brain{Mode: config.BrainHermes, LLM: server.URL, Key: strings.Repeat("x", 32)}
	if !b.Direct() {
		t.Fatal("Hermes pipeline not ready")
	}
	answer, err := askHermes(t.Context(), b, make([]byte, 3200))
	if err != nil || answer.Reply != "Hello." {
		t.Fatalf("%+v %v", answer, err)
	}
	canceled, cancel := context.WithCancel(t.Context())
	cancel()
	if _, err := askHermes(canceled, b, make([]byte, 3200)); err == nil {
		t.Fatal("canceled turn continued")
	}
	for _, u := range []string{"http://192.0.2.1:8766", "https://100.64.0.3:8766", "http://user@100.64.0.3:8766", "http://100.64.0.3:8766/?token=x"} {
		if validHermesURL(u) {
			t.Fatal(u)
		}
	}
}

func TestHermesVoiceRefusesRedirectAndWrongIdentity(t *testing.T) {
	for _, redirect := range []bool{false, true} {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if redirect {
				http.Redirect(w, r, "http://127.0.0.1:1/", 302)
				return
			}
			_ = json.NewEncoder(w).Encode(hermesReply{Version: 1, DeviceID: "other", Status: "ok", Rate: 22050})
		}))
		_, err := askHermes(t.Context(), config.Brain{LLM: server.URL, Key: strings.Repeat("x", 32)}, make([]byte, 3200))
		server.Close()
		if err == nil {
			t.Fatal("unverified reply accepted")
		}
	}
}

func TestHermesOfflineFeedbackIsLocalAndCancelable(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, "unavailable", http.StatusServiceUnavailable)
	}))
	defer server.Close()
	b := config.Brain{LLM: server.URL, Key: strings.Repeat("x", 32)}
	var events []event
	d := newDirect(func(e event) { events = append(events, e) })
	d.answerHermes(t.Context(), b, make([]byte, 3200))
	if len(events) != 5 || events[0].kind != evHeard || events[1].kind != evReplyText ||
		events[1].text != hermesUnavailableText || events[2].kind != evStreamAudio ||
		len(events[2].audio) == 0 || len(events[2].audio)%2 != 0 ||
		events[3].kind != evStreamEnd || events[4].kind != evRunEnd {
		t.Fatalf("offline reply did not follow normal cancelable playback: %d events", len(events))
	}
	if len(hermesUnavailablePCM) == 0 || len(hermesUnavailablePCM) > 720000 || len(hermesUnavailablePCM)%2 != 0 {
		t.Fatal("invalid embedded offline audio")
	}
	events = nil
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	d.answerHermes(ctx, b, make([]byte, 3200))
	if len(events) != 0 {
		t.Fatal("canceled turn spoke offline feedback")
	}
}

func TestHermesStreamDeliversBeforeResponseEnds(t *testing.T) {
	release := make(chan struct{})
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Accept") != "application/x-ndjson" {
			t.Error("stream not requested")
		}
		w.Header().Set("Content-Type", "application/x-ndjson")
		encoder := json.NewEncoder(w)
		_ = encoder.Encode(hermesReply{Version: 1, DeviceID: "rootdot", Status: "ok", Type: "meta", Transcript: "hello", Reply: "Hello. More follows."})
		_ = encoder.Encode(hermesReply{Version: 1, DeviceID: "rootdot", Status: "ok", Type: "audio", Rate: 24000, Audio: []byte{0, 0}})
		w.(http.Flusher).Flush()
		<-release
		_ = encoder.Encode(hermesReply{Version: 1, DeviceID: "rootdot", Status: "ok", Type: "audio", Rate: 24000, Audio: []byte{1, 0}})
		_ = encoder.Encode(hermesReply{Version: 1, DeviceID: "rootdot", Status: "ok", Type: "end"})
	}))
	defer server.Close()
	frames := 0
	_, err := askHermesStream(t.Context(), config.Brain{LLM: server.URL, Key: strings.Repeat("x", 32)}, make([]byte, 3200), func(frame hermesReply) {
		if frame.Type == "audio" {
			frames++
			if frames == 1 {
				close(release)
			}
		}
	})
	if err != nil || frames != 2 {
		t.Fatalf("frames=%d err=%v", frames, err)
	}
}

func TestHermesStreamRejectsTruncationIdentityAndOrdering(t *testing.T) {
	meta := `{"version":1,"device_id":"rootdot","status":"ok","type":"meta","reply":"Hello."}` + "\n"
	audio := `{"version":1,"device_id":"rootdot","status":"ok","type":"audio","rate":24000,"audio":"AAA="}` + "\n"
	end := `{"version":1,"device_id":"rootdot","status":"ok","type":"end"}` + "\n"
	for _, raw := range []string{meta + audio, audio + meta + end, meta + end, meta + audio + end + audio,
		meta + strings.Replace(audio, "rootdot", "other", 1) + end,
		meta + strings.Replace(audio, "AAA=", "AA==", 1) + end,
		meta + audio + `{"version":1,"device_id":"rootdot","status":"ok","type":"error"}` + "\n"} {
		if _, err := readHermesStream(t.Context(), strings.NewReader(raw), func(hermesReply) {}); err == nil {
			t.Fatal("invalid stream accepted")
		}
	}
	var delivered int
	_, err := readHermesStream(t.Context(), strings.NewReader(meta+audio+end), func(f hermesReply) {
		if f.Type == "audio" {
			delivered++
		}
	})
	if err != nil || delivered != 1 {
		t.Fatal("valid stream rejected", err)
	}
}

func TestHermesStreamCancellationClosesNetwork(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/x-ndjson")
		encoder := json.NewEncoder(w)
		_ = encoder.Encode(hermesReply{Version: 1, DeviceID: "rootdot", Status: "ok", Type: "meta", Reply: "Hello."})
		_ = encoder.Encode(hermesReply{Version: 1, DeviceID: "rootdot", Status: "ok", Type: "audio", Rate: 24000, Audio: []byte{0, 0}})
		w.(http.Flusher).Flush()
		<-r.Context().Done()
	}))
	defer server.Close()
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	count := 0
	_, err := askHermesStream(ctx, config.Brain{LLM: server.URL, Key: strings.Repeat("x", 32)}, make([]byte, 3200), func(frame hermesReply) {
		if frame.Type == "audio" {
			count++
			cancel()
		}
	})
	if err == nil || count != 1 {
		t.Fatal("stream did not stop on cancellation", err, count)
	}
}

func TestStandaloneQuestionContinuesOnlyAfterSuccessfulStream(t *testing.T) {
	for _, fail := range []bool{false, true} {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Content-Type", "application/x-ndjson")
			enc := json.NewEncoder(w)
			_ = enc.Encode(hermesReply{Version: 1, DeviceID: "rootdot", Status: "ok", Type: "meta", Reply: "For how long?", ContinueConversation: true})
			_ = enc.Encode(hermesReply{Version: 1, DeviceID: "rootdot", Status: "ok", Type: "audio", Rate: 24000, Audio: []byte{0, 0}})
			if !fail {
				_ = enc.Encode(hermesReply{Version: 1, DeviceID: "rootdot", Status: "ok", Type: "end"})
			}
		}))
		var events []event
		d := newDirect(func(e event) { events = append(events, e) })
		d.answerHermes(t.Context(), config.Brain{LLM: server.URL, Key: strings.Repeat("x", 32)}, make([]byte, 3200))
		server.Close()
		count := 0
		for i, e := range events {
			if e.kind == evContinue {
				count++
				if i >= len(events)-1 || events[i+1].kind != evStreamEnd {
					t.Fatal("continuation not deferred until stream completion")
				}
			}
		}
		if fail && count != 0 || !fail && count != 1 {
			t.Fatal("unexpected continuation", fail, count)
		}
	}
}

func TestStandaloneFollowUpTriggerSentAndFreshWakeClearsIt(t *testing.T) {
	var expected atomic.Bool
	expected.Store(true)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if (r.Header.Get("X-RootDot-Follow-Up") == "1") != expected.Load() {
			t.Error("follow-up identity mismatch")
		}
		_ = json.NewEncoder(w).Encode(hermesReply{Version: 1, DeviceID: "rootdot", Status: "ok", Rate: 24000})
	}))
	defer server.Close()
	d := newDirect(func(event) {})
	_ = d.StartFollowUp("Alexa", true)
	_, err := askHermes(d.ctx, config.Brain{LLM: server.URL, Key: strings.Repeat("x", 32)}, make([]byte, 3200))
	if err != nil {
		t.Fatal(err)
	}
	expected.Store(false)
	_ = d.Start("Alexa")
	_, err = askHermes(d.ctx, config.Brain{LLM: server.URL, Key: strings.Repeat("x", 32)}, make([]byte, 3200))
	if err != nil {
		t.Fatal(err)
	}
	_ = d.Stop()
}
