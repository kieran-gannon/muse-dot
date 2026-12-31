// On the Dot, expose only scheduling and absolute volume to one paired host.
package main

import (
	"bytes"
	"crypto/subtle"
	"io"
	"net"
	"net/http"
	"net/netip"
	"os"
	"strings"
	"time"
)

func main() {
	if len(os.Args) != 3 {
		panic("expected Dot and host Tailscale addresses")
	}
	for _, v := range os.Args[1:] {
		if !netip.MustParsePrefix("100.64.0.0/10").Contains(netip.MustParseAddr(v)) {
			panic("expected tailnet address")
		}
	}
	secret := func(path string) string {
		info, err := os.Stat(path)
		if err != nil || info.Mode().Perm()&0077 != 0 {
			panic("key permissions")
		}
		raw, err := os.ReadFile(path)
		v := strings.TrimSpace(string(raw))
		if err != nil || len(v) < 32 {
			panic("key unavailable")
		}
		return "Bearer " + v
	}
	key := secret("/data/rootdot/muse-controls/key")
	local := secret("/data/rootdot/device.token")
	client := http.Client{Timeout: 4 * time.Second, Transport: &http.Transport{}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	handler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		ip, _, _ := net.SplitHostPort(r.RemoteAddr)
		if ip != os.Args[2] || subtle.ConstantTimeCompare([]byte(r.Header.Get("Authorization")), []byte(key)) != 1 {
			w.WriteHeader(403)
			return
		}
		switch r.Method + " " + r.RequestURI {
		case "GET /v1/snapshot", "GET /v1/health", "POST /v1/execute", "POST /v1/volume":
		default:
			w.WriteHeader(404)
			return
		}
		if r.ContentLength < 0 || r.ContentLength > 4096 {
			w.WriteHeader(400)
			return
		}
		data, err := io.ReadAll(io.LimitReader(r.Body, 4097))
		if err != nil || len(data) > 4096 {
			w.WriteHeader(400)
			return
		}
		req, _ := http.NewRequestWithContext(r.Context(), r.Method, "http://127.0.0.1:8765"+r.RequestURI, bytes.NewReader(data))
		req.Header.Set("Authorization", local)
		req.Header.Set("Content-Type", "application/json")
		res, err := client.Do(req)
		if err != nil {
			w.WriteHeader(503)
			return
		}
		defer res.Body.Close()
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(res.StatusCode)
		io.Copy(w, io.LimitReader(res.Body, 2<<20))
	})
	server := http.Server{Addr: os.Args[1] + ":8765", Handler: handler, ReadTimeout: 5 * time.Second, WriteTimeout: 8 * time.Second, IdleTimeout: 5 * time.Second, MaxHeaderBytes: 8192}
	for {
		server.ListenAndServe()
		time.Sleep(3 * time.Second)
	}
}
