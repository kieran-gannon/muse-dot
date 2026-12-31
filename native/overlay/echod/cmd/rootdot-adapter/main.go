// rootdot-adapter is a local contract harness for the native binding. It starts
// neither hardware services nor a scheduler; installed echod owns those loops.
package main

import (
	"bufio"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"time"

	"github.com/HuskerMinion/techo5/echod/internal/config"
	"github.com/HuskerMinion/techo5/echod/internal/feature/rootdot"
	"github.com/HuskerMinion/techo5/echod/internal/feature/timer"
	"strings"
)

func main() {
	state := flag.String("state", "", "developer state JSON file (required)")
	id := flag.String("device-id", "", "explicit device identity (required)")
	trusted := flag.Bool("clock-trusted", false, "explicit developer-host clock assertion; never a Dot default")
	flag.Parse()
	if *state == "" || *id == "" {
		fmt.Fprintln(os.Stderr, "--state and --device-id required")
		os.Exit(2)
	}
	config.Use(*state)
	if err := config.LoadError(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	boot, err := os.ReadFile("/proc/sys/kernel/random/boot_id")
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	h, err := rootdot.New(*id, rootdot.Options{Now: time.Now, Trusted: func() bool { return *trusted }, BootID: strings.TrimSpace(string(boot))})
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	timer.Get().Restore(config.Get())
	scanner := bufio.NewScanner(os.Stdin)
	scanner.Buffer(make([]byte, 4096), rootdot.MaxRequestBytes+1)
	encoder := json.NewEncoder(os.Stdout)
	for scanner.Scan() {
		raw := scanner.Bytes()
		var control struct {
			Action    string `json:"action"`
			CommandID string `json:"command_id"`
		}
		_ = json.Unmarshal(raw, &control)
		var result any
		switch control.Action {
		case "snapshot":
			result, err = h.Snapshot(context.Background())
		case "receipt":
			result, err = h.Receipt(context.Background(), control.CommandID)
		default:
			result, err = h.Execute(context.Background(), raw)
		}
		if err != nil {
			code := "storage_unavailable"
			if p, ok := err.(*rootdot.Problem); ok {
				code = p.Code
			}
			result = map[string]any{"status": "error", "code": code, "message": err.Error()}
		}
		if err := encoder.Encode(result); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
	}
	if err := scanner.Err(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
