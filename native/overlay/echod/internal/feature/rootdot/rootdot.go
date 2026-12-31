// Package rootdot applies acknowledged commands to TECHO5's actual local
// schedulers. It opens no sockets and starts no audio or model services.
package rootdot

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"regexp"
	"slices"
	"strings"
	"sync"
	"time"
	"unicode"

	"github.com/HuskerMinion/techo5/echod/internal/config"
	"github.com/HuskerMinion/techo5/echod/internal/feature/alarm"
	"github.com/HuskerMinion/techo5/echod/internal/feature/timer"
)

const MaxRequestBytes = 32 * 1024
const MaxLedgerBytes = 1024 * 1024
const MaxCommands = 1024

var idPattern = regexp.MustCompile(`^[A-Za-z0-9_.:-]{1,128}$`)
var unchanged = errors.New("unchanged observation")
var ErrCapacity = errors.New("rootdot: receipt ledger full; no command was accepted")

type Problem struct {
	Code    string `json:"code"`
	Message string `json:"message"`
}

func (p *Problem) Error() string            { return p.Code + ": " + p.Message }
func problem(code, message string) *Problem { return &Problem{code, message} }

type Request struct {
	Version   int             `json:"version"`
	CommandID string          `json:"command_id"`
	DeviceID  string          `json:"device_id"`
	Operation string          `json:"operation"`
	ExpiresAt time.Time       `json:"expires_at"`
	Payload   json.RawMessage `json:"payload"`
}

type Resource struct {
	ID           string    `json:"id"`
	Kind         string    `json:"kind"`
	Label        string    `json:"label"`
	State        string    `json:"state"`
	Revision     int       `json:"revision"`
	DueAt        time.Time `json:"due_at"`
	BootID       string    `json:"boot_id"`
	MonotonicDue *float64  `json:"monotonic_due"`
}

type Receipt struct {
	Version   int       `json:"version"`
	CommandID string    `json:"command_id"`
	DeviceID  string    `json:"device_id"`
	Status    string    `json:"status"`
	Resource  *Resource `json:"resource,omitempty"`
	Error     *Problem  `json:"error,omitempty"`
}

type saved struct {
	Request string  `json:"request"`
	Receipt Receipt `json:"receipt"`
}
type record struct {
	Resource    Resource `json:"resource"`
	Fingerprint string   `json:"fingerprint"`
}
type ledger struct {
	Version   int               `json:"version"`
	DeviceID  string            `json:"device_id"`
	Commands  map[string]saved  `json:"commands"`
	Resources map[string]record `json:"resources"`
}
type Snapshot struct {
	Version      int        `json:"version"`
	DeviceID     string     `json:"device_id"`
	ClockValid   bool       `json:"clock_valid"`
	Resources    []Resource `json:"resources"`
	Capabilities []string   `json:"capabilities"`
}

// Options require the caller to supply actual synchronization trust. A plausible
// year is not evidence of valid time. BootID identifies the boot, not a hostname.
type Options struct {
	Now     func() time.Time
	Trusted func() bool
	BootID  string
}
type Handler struct {
	mu      sync.Mutex
	id      string
	options Options
}

func New(deviceID string, options Options) (*Handler, error) {
	if !idPattern.MatchString(deviceID) || options.Now == nil || options.Trusted == nil || options.BootID == "" {
		return nil, errors.New("rootdot: explicit device identity, clock, trust source and boot ID required")
	}
	return &Handler{id: deviceID, options: options}, nil
}

// Capabilities intentionally refuse remote ring control in this first binding:
// native folded ringing and snooze need a separate atomic occurrence transaction.
func Capabilities() []string {
	return []string{"alarm.create", "alarm.cancel", "timer.start", "timer.cancel"}
}

func decodeObject(raw []byte, required, optional []string) (map[string]json.RawMessage, error) {
	var object map[string]json.RawMessage
	if err := json.Unmarshal(raw, &object); err != nil || object == nil {
		return nil, problem("invalid_request", "expected a JSON object")
	}
	for _, key := range required {
		if _, ok := object[key]; !ok {
			return nil, problem("invalid_request", "missing "+key)
		}
	}
	for key := range object {
		if !slices.Contains(required, key) && !slices.Contains(optional, key) {
			return nil, problem("invalid_request", "unknown field "+key)
		}
	}
	return object, nil
}

// uniqueJSON rejects duplicate keys, including inside payload objects. Identity
// fingerprints must not depend on a parser silently choosing the last key.
func uniqueJSON(d *json.Decoder) error {
	token, err := d.Token()
	if err != nil {
		return err
	}
	delim, collection := token.(json.Delim)
	if !collection {
		return nil
	}
	if delim != '{' && delim != '[' {
		return errors.New("unexpected closing delimiter")
	}
	seen := map[string]bool{}
	for d.More() {
		if delim == '{' {
			key, err := d.Token()
			if err != nil {
				return err
			}
			name, ok := key.(string)
			if !ok || seen[name] {
				return errors.New("duplicate object key")
			}
			seen[name] = true
		}
		if err := uniqueJSON(d); err != nil {
			return err
		}
	}
	_, err = d.Token()
	return err
}

func parse(raw []byte) (Request, string, error) {
	var request Request
	if len(raw) > MaxRequestBytes {
		return request, "", problem("request_too_large", "request exceeds 32 KiB")
	}
	d := json.NewDecoder(bytes.NewReader(raw))
	d.UseNumber()
	if err := uniqueJSON(d); err != nil {
		return request, "", problem("invalid_request", err.Error())
	}
	if _, err := d.Token(); err != io.EOF {
		return request, "", problem("invalid_request", "trailing JSON")
	}
	if _, err := decodeObject(raw, []string{"version", "command_id", "device_id", "operation", "expires_at", "payload"}, nil); err != nil {
		return request, "", err
	}
	if err := json.Unmarshal(raw, &request); err != nil {
		return request, "", problem("invalid_request", err.Error())
	}
	if request.Version != 1 {
		return request, "", problem("unsupported_version", "only version 1 is supported")
	}
	if !idPattern.MatchString(request.CommandID) || !idPattern.MatchString(request.DeviceID) || request.ExpiresAt.IsZero() {
		return request, "", problem("invalid_request", "invalid identity or expiry")
	}
	if _, err := decodeObject(request.Payload, nil, allKeys(request.Payload)); err != nil {
		return request, "", err
	}
	var value any
	d = json.NewDecoder(bytes.NewReader(raw))
	d.UseNumber()
	if err := d.Decode(&value); err != nil {
		return request, "", problem("invalid_request", err.Error())
	}
	canonical, err := json.Marshal(value)
	return request, string(canonical), err
}
func allKeys(raw []byte) []string {
	var m map[string]json.RawMessage
	_ = json.Unmarshal(raw, &m)
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	return keys
}

func load(raw json.RawMessage, id string) (ledger, error) {
	l := ledger{Version: 1, DeviceID: id, Commands: map[string]saved{}, Resources: map[string]record{}}
	if len(raw) > 0 {
		if err := json.Unmarshal(raw, &l); err != nil {
			return l, fmt.Errorf("rootdot ledger unreadable: %w", err)
		}
	}
	if l.Version != 1 || l.DeviceID != id || l.Commands == nil || l.Resources == nil {
		return l, errors.New("rootdot: ledger identity/schema mismatch")
	}
	return l, nil
}
func save(c *config.Config, l ledger) error {
	data, err := json.Marshal(l)
	if err != nil {
		return err
	}
	if len(data) > MaxLedgerBytes {
		return ErrCapacity
	}
	c.RootDot = data
	return nil
}
func domain(operation string) string {
	if strings.HasPrefix(operation, "timer.") {
		return "timer"
	}
	return "alarm"
}
func apply(kind string, change func(*config.Config, map[string]bool) error) error {
	if kind == "timer" {
		return timer.Get().RootDotCommit(func(c *config.Config) error { return change(c, nil) })
	}
	return alarm.Get().RootDotCommit(change)
}

func fingerprint(value any) string {
	b, _ := json.Marshal(value)
	hash := sha256.Sum256(b)
	return hex.EncodeToString(hash[:])
}
func (h *Handler) observe(c *config.Config, old record, ringing map[string]bool) record {
	r := old.Resource
	fp := "missing"
	found := false
	if r.Kind == "alarm" {
		for _, al := range c.Alarms.List {
			if al.ID == r.ID {
				found = true
				r.Label = al.Label
				if at, ok := al.OnDate(); ok {
					r.DueAt = at.UTC()
				}
				r.State = "inactive"
				if al.On {
					r.State = "scheduled"
					if c.Alarms.AllOff {
						r.State = "paused"
					}
				}
				if ringing[r.ID] {
					r.State = "ringing"
				}
				for _, s := range c.Alarms.Snoozed {
					if s.Key == "snooze:"+r.ID {
						r.State = "snoozed"
						r.DueAt = s.At.UTC()
					}
				}
				fp = fingerprint(struct {
					Alarm  config.Alarm
					AllOff bool
					State  string
					At     time.Time
				}{al, c.Alarms.AllOff, r.State, r.DueAt})
				break
			}
		}
	} else {
		for _, t := range c.Timers.Local {
			if t.ID == r.ID {
				found = true
				r.Label = t.Name
				r.State = "scheduled"
				// Native wall/monotonic conversion can introduce a few nanoseconds
				// without any schedule edit. Preserve the previously observed deadline
				// within 1 ms; total/name/paused changes still participate in the hash.
				if !t.Finish.IsZero() && !old.Resource.DueAt.IsZero() {
					delta := t.Finish.Sub(old.Resource.DueAt)
					if delta > -time.Millisecond && delta < time.Millisecond {
						t.Finish = old.Resource.DueAt
					}
				}
				r.DueAt = t.Finish.UTC()
				if t.Finish.IsZero() {
					r.State = "paused"
				}
				t.Finish = t.Finish.UTC() // timezone representation is not a timer edit
				fp = fingerprint(t)
				break
			}
		}
	}
	if !found && r.State != "cancelled" {
		r.State = "inactive"
	}
	if old.Fingerprint != "" && fp != old.Fingerprint {
		r.Revision++
	}
	return record{Resource: r, Fingerprint: fp}
}

func (h *Handler) Execute(ctx context.Context, raw []byte) (Receipt, error) {
	request, canonical, err := parse(raw)
	if err != nil {
		return Receipt{}, err
	}
	if request.DeviceID != h.id {
		return Receipt{}, problem("wrong_device", "command targets another device")
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	var receipt Receipt
	err = apply(domain(request.Operation), func(c *config.Config, ringing map[string]bool) error {
		if err := ctx.Err(); err != nil {
			return err
		}
		l, err := load(c.RootDot, h.id)
		if err != nil {
			return err
		}
		if previous, ok := l.Commands[request.CommandID]; ok {
			if previous.Request != canonical {
				return problem("id_conflict", "command ID already names another request")
			}
			receipt = previous.Receipt
			return nil // still flush: a previous rename may not have been durable
		}
		if len(l.Commands) >= MaxCommands {
			return ErrCapacity
		}
		receipt = Receipt{Version: 1, CommandID: request.CommandID, DeviceID: h.id, Status: "accepted"}
		var failure *Problem
		now := h.options.Now()
		switch {
		case !h.options.Trusted():
			failure = problem("clock_untrusted", "synchronization has not been verified")
		case !request.ExpiresAt.After(now):
			failure = problem("expired", "command expired before acceptance")
		case !slices.Contains(Capabilities(), request.Operation):
			failure = problem("unsupported_operation", "operation is not enabled by this native adapter")
		default:
			var resource Resource
			resource, failure = h.mutate(c, &l, request, ringing, now)
			if failure == nil {
				receipt.Resource = &resource
			}
		}
		if failure != nil {
			receipt.Status = "rejected"
			receipt.Error = failure
		}
		l.Commands[request.CommandID] = saved{canonical, receipt}
		return save(c, l)
	})
	if err != nil {
		return Receipt{}, err
	} // never leak an in-memory success on a failed flush
	return receipt, nil
}

func (h *Handler) mutate(c *config.Config, l *ledger, request Request, ringing map[string]bool, now time.Time) (Resource, *Problem) {
	var zero Resource
	if request.Operation == "alarm.create" || request.Operation == "timer.start" {
		key := "at"
		if request.Operation == "timer.start" {
			key = "seconds"
		}
		payload, err := decodeObject(request.Payload, []string{key}, []string{"label"})
		if err != nil {
			return zero, problem("invalid_request", err.Error())
		}
		label := ""
		if raw, ok := payload["label"]; ok {
			if err := json.Unmarshal(raw, &label); err != nil || bytes.Equal(bytes.TrimSpace(raw), []byte("null")) {
				return zero, problem("invalid_request", "label must be text")
			}
		}
		if len([]rune(label)) > 256 || strings.ContainsFunc(label, unicode.IsControl) {
			return zero, problem("invalid_request", "invalid label")
		}
		kind := domain(request.Operation)
		var at time.Time
		var duration time.Duration
		if kind == "alarm" {
			if err := json.Unmarshal(payload["at"], &at); err != nil || at.IsZero() || !at.After(now) {
				return zero, problem("invalid_request", "at must be a future RFC3339 instant")
			}
		} else {
			var seconds float64
			if err := json.Unmarshal(payload["seconds"], &seconds); err != nil || seconds < 1 || seconds > 86400 {
				return zero, problem("invalid_request", "seconds must be between 1 and 86400")
			}
			duration = time.Duration(seconds * float64(time.Second))
			at = now.Add(duration)
		}
		hash := sha256.Sum256([]byte(h.id + ":" + request.CommandID))
		id := kind + ":" + hex.EncodeToString(hash[:16])
		if kind == "timer" {
			id = "local:rootdot:" + hex.EncodeToString(hash[:16])
		}
		resource := Resource{ID: id, Kind: kind, Label: label, State: "scheduled", Revision: 1, DueAt: at.UTC(), BootID: h.options.BootID}
		if kind == "alarm" {
			local := at.In(time.Local)
			c.Alarms.List = append(c.Alarms.List, config.Alarm{ID: id, Hour: local.Hour(), Minute: local.Minute(), Date: local.Format(config.DateLayout), RootDotAt: at.UTC(), On: true})
			c.Alarms.List[len(c.Alarms.List)-1].Label = label
			c.Alarms.AllOff = false
		} else {
			c.Timers.Local = append(c.Timers.Local, config.LocalTimer{ID: id, Name: label, Total: duration, Finish: at})
		}
		rec := h.observe(c, record{Resource: resource}, ringing)
		l.Resources[id] = rec
		return rec.Resource, nil
	}
	payload, err := decodeObject(request.Payload, []string{"resource_id", "expected_revision"}, nil)
	if err != nil {
		return zero, problem("invalid_request", err.Error())
	}
	var id string
	var revision int
	if json.Unmarshal(payload["resource_id"], &id) != nil || json.Unmarshal(payload["expected_revision"], &revision) != nil {
		return zero, problem("invalid_request", "invalid resource ID or revision")
	}
	rec, ok := l.Resources[id]
	if !ok {
		return zero, problem("not_found", "resource is not managed by RootDot")
	}
	if rec.Resource.Kind != domain(request.Operation) {
		return zero, problem("wrong_kind", "resource has another kind")
	}
	rec = h.observe(c, rec, ringing)
	l.Resources[id] = rec
	if revision != rec.Resource.Revision {
		return zero, problem("revision_conflict", "resource changed; read a fresh snapshot")
	}
	if rec.Resource.State != "scheduled" && rec.Resource.State != "paused" {
		return zero, problem("resource_busy", "only scheduled or paused resources can be cancelled remotely")
	}
	if rec.Resource.Kind == "alarm" {
		c.Alarms.List = slices.DeleteFunc(c.Alarms.List, func(v config.Alarm) bool { return v.ID == id })
	} else {
		c.Timers.Local = slices.DeleteFunc(c.Timers.Local, func(v config.LocalTimer) bool { return v.ID == id })
	}
	rec.Resource.State = "cancelled"
	rec.Resource.Revision++
	rec.Fingerprint = "missing"
	l.Resources[id] = rec
	return rec.Resource, nil
}

func (h *Handler) Snapshot(ctx context.Context) (Snapshot, error) {
	h.mu.Lock()
	defer h.mu.Unlock()
	out := Snapshot{Version: 1, DeviceID: h.id, ClockValid: h.options.Trusted(), Resources: []Resource{}, Capabilities: Capabilities()}
	for _, kind := range []string{"alarm", "timer"} {
		err := apply(kind, func(c *config.Config, ringing map[string]bool) error {
			if err := ctx.Err(); err != nil {
				return err
			}
			l, err := load(c.RootDot, h.id)
			if err != nil {
				return err
			}
			before := fingerprint(l)
			for id, rec := range l.Resources {
				if rec.Resource.Kind == kind {
					rec = h.observe(c, rec, ringing)
					l.Resources[id] = rec
					out.Resources = append(out.Resources, rec.Resource)
				}
			}
			if fingerprint(l) == before {
				return unchanged
			}
			return save(c, l)
		})
		if err != nil && !errors.Is(err, unchanged) {
			return Snapshot{}, err
		}
	}
	slices.SortFunc(out.Resources, func(a, b Resource) int { return strings.Compare(a.ID, b.ID) })
	return out, nil
}

// Receipt flushes before returning an existing receipt, resolving uncertain
// rename/directory-sync outcomes without replaying the underlying mutation.
func (h *Handler) Receipt(ctx context.Context, id string) (*Receipt, error) {
	h.mu.Lock()
	defer h.mu.Unlock()
	var out *Receipt
	err := apply("alarm", func(c *config.Config, _ map[string]bool) error {
		if err := ctx.Err(); err != nil {
			return err
		}
		l, err := load(c.RootDot, h.id)
		if err != nil {
			return err
		}
		if item, ok := l.Commands[id]; ok {
			r := item.Receipt
			out = &r
		}
		return nil
	})
	if err != nil {
		return nil, err
	}
	return out, nil
}
