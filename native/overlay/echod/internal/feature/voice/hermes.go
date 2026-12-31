package voice

import (
	"bytes"
	"context"
	"crypto/rand"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"mime"
	"net"
	"net/http"
	"net/netip"
	"net/url"
	"strings"
	"time"

	"github.com/HuskerMinion/techo5/echod/internal/config"
	"github.com/HuskerMinion/techo5/echod/internal/feature/media"
)

// Short synthesized 24 kHz mono s16le two-tone descending chime (see
// assets/generate_tone.py). Embedded so network failure cannot prevent local
// feedback.
//
//go:embed assets/voice-unavailable.pcm
var hermesUnavailablePCM []byte

const hermesUnavailableText = "I couldn't finish that reply. Please ask me to check the result."

// followUpKey records the native turn trigger, rather than inferring it from
// transcript wording. A fresh wake must not inherit a pending mutation.
type followUpKey struct{}

func (d *direct) StartFollowUp(_ string, followUp bool) error {
	d.mu.Lock()
	defer d.mu.Unlock()
	if d.cancel != nil {
		d.cancel()
	}
	d.ctx, d.cancel = context.WithCancel(context.WithValue(context.Background(), followUpKey{}, followUp))
	d.pcm = d.pcm[:0]
	return nil
}

type hermesReply struct {
	ContinueConversation bool   `json:"continue_conversation"`
	Type                 string `json:"type"`
	Version              int    `json:"version"`
	DeviceID             string `json:"device_id"`
	Status               string `json:"status"`
	Transcript           string `json:"transcript"`
	Reply                string `json:"reply"`
	Rate                 int    `json:"rate"`
	Audio                []byte `json:"audio"`
}

func validHermesURL(raw string) bool {
	u, err := url.Parse(raw)
	if err != nil || u.Scheme != "http" || u.User != nil || u.RawQuery != "" || u.Fragment != "" || (u.Path != "" && u.Path != "/") {
		return false
	}
	ip, err := netip.ParseAddr(u.Hostname())
	return err == nil && (ip.IsLoopback() || netip.MustParsePrefix("100.64.0.0/10").Contains(ip) || netip.MustParsePrefix("fd7a:115c:a1e0::/48").Contains(ip))
}

func askHermes(ctx context.Context, b config.Brain, pcm []byte) (hermesReply, error) {
	return askHermesStream(ctx, b, pcm, nil)
}

func askHermesStream(ctx context.Context, b config.Brain, pcm []byte, receive func(hermesReply)) (hermesReply, error) {
	var answer hermesReply
	if !validHermesURL(b.LLM) || len(b.Key) < 32 || len(pcm) > maxUtterance {
		return answer, errors.New("Hermes voice configuration unavailable")
	}
	// Same gain compensation as the existing direct pipeline; wire audio is
	// little-endian signed 16-bit mono at the microphone's native 16 kHz.
	samples := make([]int16, len(pcm)/2)
	for i := range samples {
		samples[i] = int16(uint16(pcm[2*i]) | uint16(pcm[2*i+1])<<8)
	}
	samples = media.Normalize(samples)
	audio := make([]byte, len(samples)*2)
	for i, s := range samples {
		audio[2*i], audio[2*i+1] = byte(s), byte(s>>8)
	}
	id := make([]byte, 16)
	if _, err := rand.Read(id); err != nil {
		return answer, errors.New("voice identity unavailable")
	}
	request, err := http.NewRequestWithContext(ctx, "POST", strings.TrimRight(b.LLM, "/")+"/v1/voice", bytes.NewReader(audio))
	if err != nil {
		return answer, errors.New("voice request unavailable")
	}
	request.Header.Set("Authorization", "Bearer "+b.Key)
	request.Header.Set("Content-Type", "application/octet-stream")
	if follow, ok := ctx.Value(followUpKey{}).(bool); ok && follow {
		request.Header.Set("X-RootDot-Follow-Up", "1")
	}
	if receive != nil {
		request.Header.Set("Accept", "application/x-ndjson")
	}
	request.Header.Set("X-RootDot-Turn-ID", hex.EncodeToString(id))
	transport := &http.Transport{Proxy: nil, DialContext: (&net.Dialer{Timeout: 4 * time.Second}).DialContext, ResponseHeaderTimeout: 85 * time.Second}
	defer transport.CloseIdleConnections()
	client := http.Client{Transport: transport, Timeout: 85 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return errors.New("voice redirect refused") }}
	response, err := client.Do(request)
	if err != nil {
		return answer, errors.New("Pi voice service unavailable or turn canceled")
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		return answer, errors.New("Pi voice service could not finish this turn")
	}
	contentType, _, _ := mime.ParseMediaType(response.Header.Get("Content-Type"))
	if contentType == "application/x-ndjson" {
		return readHermesStream(ctx, response.Body, receive)
	}
	raw, err := io.ReadAll(io.LimitReader(response.Body, 6*1024*1024+1))
	if err != nil || len(raw) > 6*1024*1024 || json.Unmarshal(raw, &answer) != nil {
		return hermesReply{}, errors.New("invalid voice response")
	}
	if answer.Version != 1 || answer.DeviceID != "rootdot" || answer.Status != "ok" || len(answer.Transcript) > 8000 || len(answer.Reply) > 2400 || len(answer.Audio) > 4*1024*1024 || len(answer.Audio)%2 != 0 || answer.Rate < 8000 || answer.Rate > 48000 {
		return hermesReply{}, errors.New("invalid voice response")
	}
	if receive != nil {
		receive(answer)
	}
	return answer, nil
}

func (d *direct) answerHermes(ctx context.Context, b config.Brain, pcm []byte) {
	answer, err := askHermesStream(ctx, b, pcm, func(answer hermesReply) {
		d.postHermesAudio(ctx, answer)
	})
	if ctx.Err() != nil {
		return
	}
	if err != nil {
		slog.Warn("Hermes voice unavailable; playing local feedback")
		d.postHermesAudio(ctx, hermesReply{Reply: hermesUnavailableText, Rate: 24000, Audio: hermesUnavailablePCM})
	}
	if ctx.Err() == nil {
		if err == nil && answer.ContinueConversation {
			d.post(event{kind: evContinue})
		}
		d.post(event{kind: evStreamEnd})
		d.post(event{kind: evRunEnd})
	}
}

func (d *direct) postHermesAudio(ctx context.Context, answer hermesReply) {
	if ctx.Err() != nil {
		return
	}
	if answer.Transcript != "" || answer.Reply != "" {
		d.post(event{kind: evHeard, text: answer.Transcript})
	}
	if answer.Reply != "" {
		d.post(event{kind: evReplyText, text: answer.Reply})
	}
	if len(answer.Audio) > 0 {
		samples := make([]int16, len(answer.Audio)/2)
		for i := range samples {
			samples[i] = int16(uint16(answer.Audio[2*i]) | uint16(answer.Audio[2*i+1])<<8)
		}
		samples = media.ToVoiceRate(samples, answer.Rate)
		out := make([]byte, 2*len(samples))
		for i, s := range samples {
			out[2*i], out[2*i+1] = byte(s), byte(s>>8)
		}
		if ctx.Err() != nil {
			return
		}
		d.post(event{kind: evStreamAudio, audio: out})
	}
}

// Metadata and every audio frame are identity checked before delivery. EOF before
// end is failure; never replay a request whose actions may already be accepted.
func readHermesStream(ctx context.Context, body io.Reader, receive func(hermesReply)) (hermesReply, error) {
	var answer hermesReply
	limited := &io.LimitedReader{R: body, N: 6*1024*1024 + 1}
	decoder := json.NewDecoder(limited)
	meta, ended := false, false
	total, frames := 0, 0
	for {
		var frame hermesReply
		err := decoder.Decode(&frame)
		if err == io.EOF {
			if !ended || limited.N <= 0 {
				return hermesReply{}, errors.New("incomplete voice stream")
			}
			return answer, nil
		}
		if err != nil || limited.N <= 0 || ctx.Err() != nil {
			return hermesReply{}, errors.New("invalid voice stream")
		}
		if ended || frame.Version != 1 || frame.DeviceID != "rootdot" || frame.Status != "ok" {
			return hermesReply{}, errors.New("unverified voice frame")
		}
		switch frame.Type {
		case "meta":
			if meta || len(frame.Transcript) > 8000 || len(frame.Reply) > 2400 || len(frame.Audio) != 0 {
				return hermesReply{}, errors.New("invalid voice metadata")
			}
			meta = true
			answer = frame
		case "audio":
			frames++
			total += len(frame.Audio)
			if !meta || frames > 32 || len(frame.Audio) == 0 || len(frame.Audio)%2 != 0 || total > 4*1024*1024 || frame.Rate < 8000 || frame.Rate > 48000 || frame.Reply != "" || frame.Transcript != "" {
				return hermesReply{}, errors.New("invalid voice audio frame")
			}
			if receive == nil {
				// Buffered helper is retained for transport tests; mixed-rate streams need
				// the normal per-frame resampler rather than raw concatenation.
				if answer.Rate != 0 && answer.Rate != frame.Rate {
					return hermesReply{}, errors.New("mixed buffered rates")
				}
				answer.Rate = frame.Rate
				answer.Audio = append(answer.Audio, frame.Audio...)
			}
		case "end":
			if !meta || len(frame.Audio) != 0 || (answer.Reply != "" && total == 0) {
				return hermesReply{}, errors.New("invalid voice end")
			}
			ended = true
		default:
			return hermesReply{}, errors.New("voice stream failed")
		}
		if receive != nil && (frame.Type == "meta" || frame.Type == "audio") {
			receive(frame)
		}
	}
}
