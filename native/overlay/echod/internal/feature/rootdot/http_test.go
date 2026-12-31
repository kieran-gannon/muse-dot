package rootdot

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestNativeHTTPAuthenticationAndDurableRetry(t *testing.T) {
	h, _, now, _ := setup(t)
	server := newHTTPServer(h, strings.Repeat("x", 32))
	body := string(request(t, now, "over-http", "alarm.create", map[string]any{"at": now.Add(time.Hour)}))
	call := func(auth string, path string, method string, raw string) *httptest.ResponseRecorder {
		req := httptest.NewRequest(method, path, strings.NewReader(raw))
		if auth != "" {
			req.Header.Set("Authorization", auth)
		}
		response := httptest.NewRecorder()
		server.Handler.ServeHTTP(response, req)
		return response
	}
	if r := call("", "/v1/execute", "POST", body); r.Code != 401 {
		t.Fatalf("unauthorized: %d", r.Code)
	}
	if s, err := h.Snapshot(t.Context()); err != nil || len(s.Resources) != 0 {
		t.Fatal("unauthorized mutated schedules")
	}
	var original Receipt
	for i := 0; i < 2; i++ {
		r := call("Bearer "+strings.Repeat("x", 32), "/v1/execute", "POST", body)
		var receipt Receipt
		if r.Code != 200 || json.Unmarshal(r.Body.Bytes(), &receipt) != nil || receipt.Status != "accepted" {
			t.Fatalf("receipt: %d %s", r.Code, r.Body.String())
		}
		if i == 0 {
			original = receipt
		} else if receipt.Resource.ID != original.Resource.ID {
			t.Fatal("duplicate schedule on retry")
		}
	}
	r := call("Bearer "+strings.Repeat("x", 32), "/v1/capabilities", "GET", "")
	var cap map[string]any
	_ = json.Unmarshal(r.Body.Bytes(), &cap)
	if cap["mode"] != "native" || cap["delivery_guarantee"] != "native_schedule_only" {
		t.Fatal("misleading capabilities")
	}
}

func TestNativeHTTPFramingAndClockRefusal(t *testing.T) {
	h, _, now, trusted := setup(t)
	*trusted = false
	server := newHTTPServer(h, strings.Repeat("x", 32))
	body := string(request(t, now, "clock", "alarm.create", map[string]any{"at": now.Add(time.Hour)}))
	req := httptest.NewRequest("POST", "/v1/execute", strings.NewReader(body))
	req.Header.Set("Authorization", "Bearer "+strings.Repeat("x", 32))
	r := httptest.NewRecorder()
	server.Handler.ServeHTTP(r, req)
	var receipt Receipt
	_ = json.Unmarshal(r.Body.Bytes(), &receipt)
	if r.Code != http.StatusOK || receipt.Status != "rejected" || receipt.Error.Code != "clock_untrusted" {
		t.Fatal(r.Body.String())
	}
	req = httptest.NewRequest("POST", "/v1/execute", strings.NewReader(body))
	req.Header.Set("Authorization", "Bearer "+strings.Repeat("x", 32))
	req.TransferEncoding = []string{"chunked"}
	r = httptest.NewRecorder()
	server.Handler.ServeHTTP(r, req)
	if r.Code != 400 {
		t.Fatal("chunking accepted")
	}
	req = httptest.NewRequest("POST", "/v1/execute", strings.NewReader(strings.Repeat("x", MaxRequestBytes+1)))
	req.Header.Set("Authorization", "Bearer "+strings.Repeat("x", 32))
	r = httptest.NewRecorder()
	server.Handler.ServeHTTP(r, req)
	if r.Code != 413 {
		t.Fatal("oversize accepted")
	}
	for _, bind := range []string{"0.0.0.0:8765", "192.0.2.1:8765", "rootdot:8765", "[::]:8765"} {
		if allowedBind(bind) {
			t.Fatal(bind)
		}
	}
	if !allowedBind("100.64.0.2:8765") || !allowedBind("127.0.0.1:8765") {
		t.Fatal("valid binding refused")
	}
}

func TestNativeVolumeBoundedAndAuthenticated(t *testing.T) {
	h, _, _, _ := setup(t)
	original := setDeviceVolume
	calls := 0
	setDeviceVolume = func(n int) int { calls++; return n }
	t.Cleanup(func() { setDeviceVolume = original })
	server := newHTTPServer(h, strings.Repeat("x", 32))
	for _, tc := range []struct {
		body, auth string
		code       int
	}{
		{`{"version":1,"device_id":"dot","command_id":"test-volume","percent":40}`, "", 401},
		{`{"version":1,"device_id":"dot","command_id":"test-volume","percent":101}`, "Bearer " + strings.Repeat("x", 32), 400},
		{`{"version":1,"device_id":"dot","command_id":"test-volume"}`, "Bearer " + strings.Repeat("x", 32), 400},
		{`{"version":1,"device_id":"dot","command_id":"test-volume","percent":40}`, "Bearer " + strings.Repeat("x", 32), 200},
	} {
		req := httptest.NewRequest("POST", "/v1/volume", strings.NewReader(tc.body))
		req.Header.Set("Authorization", tc.auth)
		result := httptest.NewRecorder()
		server.Handler.ServeHTTP(result, req)
		if result.Code != tc.code {
			t.Fatal(result.Code, result.Body.String())
		}
	}
	if calls != 1 {
		t.Fatal("invalid request changed volume", calls)
	}
}
