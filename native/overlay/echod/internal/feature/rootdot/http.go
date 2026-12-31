package rootdot

import (
	"context"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net"
	"net/http"
	"net/netip"
	"os"
	"strings"
	"time"

	"github.com/HuskerMinion/techo5/echod/internal/feature/alarm"
	"github.com/HuskerMinion/techo5/echod/internal/feature/media"
	"github.com/HuskerMinion/techo5/echod/internal/feature/timer"
)

const DeploymentFile = "/data/rootdot/device.json"

type Deployment struct {
	DeviceID  string `json:"device_id"`
	Bind      string `json:"bind"`
	TokenFile string `json:"token_file"`
}

func allowedBind(bind string) bool {
	ap, err := netip.ParseAddrPort(bind)
	if err != nil || ap.Port() == 0 {
		return false
	}
	ip := ap.Addr()
	return ip.IsLoopback() || netip.MustParsePrefix("100.64.0.0/10").Contains(ip) || netip.MustParsePrefix("fd7a:115c:a1e0::/48").Contains(ip)
}

// SyncedThisBoot uses the boot/ntpd success marker, not a plausible date or the
// kernel UNSYNC bit (BusyBox ntpd leaves that bit set even after setting time).
func SyncedThisBoot() bool {
	_, err := os.Stat("/run/techo5/ntp-set")
	return err == nil
}

// StartConfigured is called only after native component restoration. A missing
// deployment file disables this feature. Network failures never stop local audio.
func StartConfigured(parent context.Context) func() {
	raw, err := os.ReadFile(DeploymentFile)
	if errors.Is(err, os.ErrNotExist) {
		return func() {}
	}
	var deployment Deployment
	if err != nil || json.Unmarshal(raw, &deployment) != nil || !allowedBind(deployment.Bind) {
		slog.Error("rootdot deployment invalid")
		return func() {}
	}
	stat, err := os.Stat(deployment.TokenFile)
	if err != nil || !stat.Mode().IsRegular() || stat.Mode().Perm()&0077 != 0 {
		slog.Error("rootdot private token unavailable")
		return func() {}
	}
	token, err := os.ReadFile(deployment.TokenFile)
	secret := strings.TrimSpace(string(token))
	if err != nil || len(secret) < 32 || len(secret) > 256 || strings.IndexFunc(secret, func(r rune) bool { return !(r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z' || r >= '0' && r <= '9') }) >= 0 {
		slog.Error("rootdot token invalid")
		return func() {}
	}
	boot, err := os.ReadFile("/proc/sys/kernel/random/boot_id")
	if err != nil {
		slog.Error("rootdot boot identity unavailable")
		return func() {}
	}
	handler, err := New(deployment.DeviceID, Options{Now: time.Now, Trusted: SyncedThisBoot, BootID: strings.TrimSpace(string(boot))})
	if err != nil {
		slog.Error("rootdot identity invalid")
		return func() {}
	}
	ctx, cancel := context.WithCancel(parent)
	done := make(chan struct{})
	go func() {
		defer close(done)
		for ctx.Err() == nil {
			listener, err := net.Listen("tcp", deployment.Bind)
			if err == nil {
				server := newHTTPServer(handler, secret)
				stopped := make(chan struct{})
				go func() {
					select {
					case <-ctx.Done():
						_ = server.Close()
					case <-stopped:
					}
				}()
				slog.Info("rootdot native endpoint listening", "address", deployment.Bind)
				_ = server.Serve(listener)
				close(stopped)
			}
			select {
			case <-ctx.Done():
				return
			case <-time.After(3 * time.Second):
			}
		}
	}()
	return func() { cancel(); <-done }
}

// Absolute volume is safe to repeat, unlike a relative adjustment. This local
// adapter is staged with the standalone harness; deployment remains separate.
var setDeviceVolume = func(percent int) int {
	player := media.Get()
	player.Set((percent*media.VolumeSteps + 50) / 100)
	return (player.Volume()*100 + media.VolumeSteps/2) / media.VolumeSteps
}

func newHTTPServer(h *Handler, token string) *http.Server {
	return &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		reply := func(status int, value any) {
			w.Header().Set("Content-Type", "application/json")
			w.Header().Set("Cache-Control", "no-store")
			w.WriteHeader(status)
			_ = json.NewEncoder(w).Encode(value)
		}
		fail := func(status int, code string) {
			reply(status, map[string]any{"version": 1, "device_id": h.id, "status": "error", "code": code})
		}
		auth := r.Header.Values("Authorization")
		if len(auth) != 1 || subtle.ConstantTimeCompare([]byte(auth[0]), []byte("Bearer "+token)) != 1 {
			fail(401, "unauthorized")
			return
		}
		switch {
		case r.Method == "GET" && r.URL.RequestURI() == "/v1/capabilities":
			reply(200, map[string]any{"version": 1, "device_id": h.id, "mode": "native", "audio": true, "operations": Capabilities(), "delivery_guarantee": "native_schedule_only", "remote_ring_control": false})
		case r.Method == "GET" && r.URL.RequestURI() == "/v1/snapshot":
			snap, err := h.Snapshot(r.Context())
			if err != nil {
				fail(503, "storage_unavailable")
				return
			}
			reply(200, snap)
		case r.Method == "GET" && r.URL.RequestURI() == "/v1/health":
			reply(200, map[string]any{"version": 1, "device_id": h.id, "clock_valid": h.options.Trusted(), "alarm_ringing": alarm.Get().Ringing(), "timer_ringing": timer.Get().Ringing()})
		case r.Method == "POST" && r.URL.RequestURI() == "/v1/volume":
			if len(r.TransferEncoding) != 0 || r.ContentLength <= 0 || r.ContentLength > 4096 {
				fail(400, "invalid_framing")
				return
			}
			raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 4096))
			if err != nil {
				fail(400, "invalid_request")
				return
			}
			var request struct {
				Version   int    `json:"version"`
				DeviceID  string `json:"device_id"`
				CommandID string `json:"command_id"`
				Percent   *int   `json:"percent"`
			}
			decoder := json.NewDecoder(strings.NewReader(string(raw)))
			decoder.DisallowUnknownFields()
			if decoder.Decode(&request) != nil || request.Version != 1 || request.DeviceID != h.id || !idPattern.MatchString(request.CommandID) || request.Percent == nil || *request.Percent < 0 || *request.Percent > 100 {
				fail(400, "invalid_request")
				return
			}
			var extra any
			if decoder.Decode(&extra) != io.EOF {
				fail(400, "invalid_request")
				return
			}
			if r.Context().Err() != nil {
				return
			}
			applied := setDeviceVolume(*request.Percent)
			reply(200, map[string]any{"version": 1, "device_id": h.id, "status": "accepted", "command_id": request.CommandID, "requested_percent": *request.Percent, "percent": applied})
		case r.Method == "POST" && r.URL.RequestURI() == "/v1/execute":
			if len(r.TransferEncoding) != 0 || r.ContentLength <= 0 {
				fail(400, "invalid_framing")
				return
			}
			if r.ContentLength > MaxRequestBytes {
				fail(413, "size_limit")
				return
			}
			// Complete bounded reading before taking scheduler/store locks.
			raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, MaxRequestBytes))
			if err != nil {
				fail(400, "invalid_request")
				return
			}
			receipt, err := h.Execute(r.Context(), raw)
			if err != nil {
				var p *Problem
				if errors.As(err, &p) {
					fail(400, p.Code)
				} else {
					fail(503, "storage_unavailable")
				}
				return
			}
			reply(200, receipt)
		default:
			fail(404, "not_found")
		}
	}), ReadHeaderTimeout: 3 * time.Second, ReadTimeout: 5 * time.Second, WriteTimeout: 5 * time.Second, IdleTimeout: 10 * time.Second, MaxHeaderBytes: 8192}
}
