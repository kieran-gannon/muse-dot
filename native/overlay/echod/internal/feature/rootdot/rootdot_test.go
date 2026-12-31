package rootdot

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"testing"
	"time"

	"github.com/HuskerMinion/techo5/echod/internal/config"
	"github.com/HuskerMinion/techo5/echod/internal/feature/alarm"
	"github.com/HuskerMinion/techo5/echod/internal/feature/timer"
)

func setup(t *testing.T) (*Handler, string, time.Time, *bool) {
	t.Helper()
	for _, c := range timer.Get().List(time.Now()) {
		if c.Local {
			timer.Get().Cancel(c.ID)
		}
	}
	path := filepath.Join(t.TempDir(), "state.json")
	config.Use(path)
	timer.Get().Restore(config.Get())
	now := time.Now().UTC()
	trusted := true
	h, err := New("dot", Options{Now: func() time.Time { return now }, Trusted: func() bool { return trusted }, BootID: "test-boot"})
	if err != nil {
		t.Fatal(err)
	}
	return h, path, now, &trusted
}
func request(t *testing.T, now time.Time, id, op string, payload any) []byte {
	t.Helper()
	b, err := json.Marshal(map[string]any{"version": 1, "command_id": id, "device_id": "dot", "operation": op, "expires_at": now.Add(time.Minute), "payload": payload})
	if err != nil {
		t.Fatal(err)
	}
	return b
}
func create(t *testing.T, h *Handler, now time.Time, id string) Receipt {
	t.Helper()
	r, err := h.Execute(context.Background(), request(t, now, id, "alarm.create", map[string]any{"at": now.Add(time.Hour), "label": "Wake"}))
	if err != nil || r.Status != "accepted" {
		t.Fatalf("create: %+v %v", r, err)
	}
	return r
}

func TestNativeAlarmAndReceiptReloadTogether(t *testing.T) {
	h, path, now, _ := setup(t)
	r := create(t, h, now, "a")
	again, err := config.Load(path)
	if err != nil {
		t.Fatal(err)
	}
	c := again.Get()
	if len(c.Alarms.List) != 1 || c.Alarms.List[0].ID != r.Resource.ID {
		t.Fatal("native scheduler did not get alarm")
	}
	deadline, ok := c.Alarms.List[0].OnDate()
	if !ok || !deadline.Equal(now.Add(time.Hour)) {
		t.Fatalf("deadline rounded or timezone lost: %v", deadline)
	}
	l, err := load(c.RootDot, "dot")
	if err != nil || l.Commands["a"].Receipt.Status != "accepted" {
		t.Fatalf("receipt missing: %v", err)
	}
	config.Use(path)
	replay, err := h.Execute(context.Background(), request(t, now, "a", "alarm.create", map[string]any{"at": now.Add(time.Hour), "label": "Wake"}))
	if err != nil || replay.Resource.ID != r.Resource.ID || len(config.Get().Alarms.List) != 1 {
		t.Fatalf("retry: %+v %v", replay, err)
	}
}

func TestNativeScheduledCancellationIsDurableAndRetrySafe(t *testing.T) {
	h, path, now, _ := setup(t)
	r := create(t, h, now, "a")
	raw := request(t, now, "cancel", "alarm.cancel", map[string]any{"resource_id": r.Resource.ID, "expected_revision": 1})
	r, err := h.Execute(context.Background(), raw)
	if err != nil || r.Resource.State != "cancelled" {
		t.Fatalf("cancel: %+v %v", r, err)
	}
	config.Use(path)
	r, err = h.Execute(context.Background(), raw)
	if err != nil || r.Resource.State != "cancelled" || len(config.Get().Alarms.List) != 0 {
		t.Fatalf("cancel retry: %+v %v", r, err)
	}
}

func TestNativeFailedWriteHasNoGhostAlarmOrReceipt(t *testing.T) {
	h, path, now, _ := setup(t)
	if err := os.Mkdir(path+".tmp", 0o700); err != nil {
		t.Fatal(err)
	}
	_, err := h.Execute(context.Background(), request(t, now, "failed", "alarm.create", map[string]any{"at": now.Add(time.Hour)}))
	if err == nil {
		t.Fatal("save failure returned success")
	}
	if len(config.Get().Alarms.List) != 0 || len(config.Get().RootDot) != 0 {
		t.Fatal("failed write left in-memory changes")
	}
	if err := os.Remove(path + ".tmp"); err != nil {
		t.Fatal(err)
	}
	create(t, h, now, "other")
	config.Use(path)
	l, _ := load(config.Get().RootDot, "dot")
	if _, ok := l.Commands["failed"]; ok || len(config.Get().Alarms.List) != 1 {
		t.Fatal("later write saved failed command")
	}
}

func TestNativeExpiredAndUntrustedCommandsAreRejected(t *testing.T) {
	h, _, now, trusted := setup(t)
	*trusted = false
	r, err := h.Execute(context.Background(), request(t, now, "a", "alarm.create", map[string]any{"at": now.Add(time.Hour)}))
	if err != nil || r.Error.Code != "clock_untrusted" {
		t.Fatalf("trust: %+v %v", r, err)
	}
	*trusted = true
	r, err = h.Execute(context.Background(), request(t, now.Add(-time.Hour), "b", "alarm.create", map[string]any{"at": now.Add(time.Hour)}))
	if err != nil || r.Error.Code != "expired" {
		t.Fatalf("expiry: %+v %v", r, err)
	}
	if len(config.Get().Alarms.List) != 0 {
		t.Fatal("rejected alarm was installed")
	}
}

func TestNativeReceiptReplayWorksAfterClockLoss(t *testing.T) {
	h, _, now, trusted := setup(t)
	original := create(t, h, now, "a")
	*trusted = false
	r, err := h.Receipt(context.Background(), "a")
	if err != nil || r.Resource.ID != original.Resource.ID {
		t.Fatalf("receipt: %+v %v", r, err)
	}
}

func TestNativeLocalDeleteBeforeLostAckRetryDoesNotResurrect(t *testing.T) {
	h, _, now, _ := setup(t)
	r := create(t, h, now, "a")
	if err := alarm.Get().Delete(r.Resource.ID); err != nil {
		t.Fatal(err)
	}
	create(t, h, now, "a") // exact original command/receipt, not another alarm
	if len(config.Get().Alarms.List) != 0 {
		t.Fatal("retry resurrected locally deleted alarm")
	}
	s, err := h.Snapshot(context.Background())
	if err != nil || s.Resources[0].State != "inactive" || s.Resources[0].Revision != 2 {
		t.Fatalf("snapshot: %+v %v", s, err)
	}
}

func TestNativeLocalEditRejectsStaleRevision(t *testing.T) {
	h, _, now, _ := setup(t)
	r := create(t, h, now, "a")
	al := config.Get().Alarms.List[0]
	al.Minute = (al.Minute + 1) % 60
	if err := alarm.Get().Put(al); err != nil {
		t.Fatal(err)
	}
	if !config.Get().Alarms.List[0].RootDotAt.IsZero() {
		t.Fatal("local edit retained hidden exact deadline")
	}
	r, err := h.Execute(context.Background(), request(t, now, "c", "alarm.cancel", map[string]any{"resource_id": r.Resource.ID, "expected_revision": 1}))
	if err != nil || r.Error.Code != "revision_conflict" {
		t.Fatalf("stale: %+v %v", r, err)
	}
	if len(config.Get().Alarms.List) != 1 {
		t.Fatal("stale command deleted changed alarm")
	}
}

func TestNativeConcurrentDuplicateCreatesOneAlarm(t *testing.T) {
	h, _, now, _ := setup(t)
	raw := request(t, now, "a", "alarm.create", map[string]any{"at": now.Add(time.Hour)})
	var wg sync.WaitGroup
	errs := make(chan error, 8)
	for range 8 {
		wg.Go(func() { _, err := h.Execute(context.Background(), raw); errs <- err })
	}
	wg.Wait()
	close(errs)
	for err := range errs {
		if err != nil {
			t.Fatal(err)
		}
	}
	if len(config.Get().Alarms.List) != 1 {
		t.Fatal("duplicate native alarms")
	}
}

func TestNativeTimerAcceptedIntoActualCountdownAndCancellation(t *testing.T) {
	h, path, now, _ := setup(t)
	r, err := h.Execute(context.Background(), request(t, now, "timer", "timer.start", map[string]any{"seconds": 3600, "label": "Pasta"}))
	if err != nil || r.Status != "accepted" {
		t.Fatalf("timer: %+v %v", r, err)
	}
	list := timer.Get().List(time.Now())
	if len(list) != 1 || list[0].ID != r.Resource.ID || !list[0].Local || !list[0].Active {
		t.Fatalf("not in native countdown: %+v", list)
	}
	again, err := config.Load(path)
	if err != nil || len(again.Get().Timers.Local) != 1 {
		t.Fatalf("timer not durable: %v", err)
	}
	cancel, err := h.Execute(context.Background(), request(t, now, "cancel", "timer.cancel", map[string]any{"resource_id": r.Resource.ID, "expected_revision": 1}))
	if err != nil || cancel.Status != "accepted" || len(timer.Get().List(time.Now())) != 0 {
		t.Fatalf("timer cancellation: %+v %v", cancel, err)
	}
}

func TestNativeFailedTimerCommitDoesNotEnterCountdown(t *testing.T) {
	h, path, now, _ := setup(t)
	if err := os.Mkdir(path+".tmp", 0o700); err != nil {
		t.Fatal(err)
	}
	_, err := h.Execute(context.Background(), request(t, now, "timer", "timer.start", map[string]any{"seconds": 60}))
	if err == nil {
		t.Fatal("save failure returned success")
	}
	if len(timer.Get().List(time.Now())) != 0 || len(config.Get().Timers.Local) != 0 {
		t.Fatal("unsaved timer entered runtime")
	}
}

func TestNativeDifferentRequestConflictsWithoutMutation(t *testing.T) {
	h, _, now, _ := setup(t)
	create(t, h, now, "a")
	_, err := h.Execute(context.Background(), request(t, now, "a", "alarm.create", map[string]any{"at": now.Add(2 * time.Hour)}))
	var p *Problem
	if !errors.As(err, &p) || p.Code != "id_conflict" || len(config.Get().Alarms.List) != 1 {
		t.Fatalf("conflict: %v", err)
	}
}

func TestNativeMalformedJSONAndUnsupportedOperationsFailExplicitly(t *testing.T) {
	h, _, now, _ := setup(t)
	for _, raw := range []string{`{}`, `null`, `{"version":1,"version":1}`, `{} {}`, `{"payload":{"at":1,"at":2}}`} {
		if _, err := h.Execute(context.Background(), []byte(raw)); err == nil {
			t.Fatalf("accepted %s", raw)
		}
	}
	r, err := h.Execute(context.Background(), request(t, now, "stop", "alarm.stop", map[string]any{}))
	if err != nil || r.Error.Code != "unsupported_operation" {
		t.Fatalf("unsupported: %+v %v", r, err)
	}
}

func TestNativeCanceledContextDoesNotSave(t *testing.T) {
	h, _, now, _ := setup(t)
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := h.Execute(ctx, request(t, now, "a", "alarm.create", map[string]any{"at": now.Add(time.Hour)})); !errors.Is(err, context.Canceled) {
		t.Fatalf("context: %v", err)
	}
	if len(config.Get().Alarms.List) != 0 {
		t.Fatal("cancelled request saved alarm")
	}
}

func TestNativeConcurrentLocalAndRootDotTimersSurviveReload(t *testing.T) {
	h, path, now, _ := setup(t)
	var wg sync.WaitGroup
	errs := make(chan error, 8)
	for i := range 8 {
		wg.Go(func() { timer.Get().Start("Local", time.Hour) })
		wg.Go(func() {
			_, err := h.Execute(context.Background(), request(t, now, fmt.Sprintf("r-%d", i), "timer.start", map[string]any{"seconds": 3600}))
			errs <- err
		})
	}
	wg.Wait()
	close(errs)
	for err := range errs {
		if err != nil {
			t.Fatal(err)
		}
	}
	again, err := config.Load(path)
	if err != nil || len(again.Get().Timers.Local) != 16 || len(timer.Get().List(time.Now())) != 16 {
		t.Fatalf("concurrent local saves lost timers: %v", err)
	}
}

func TestNativeSeparateHandlersStillDeduplicate(t *testing.T) {
	h, _, now, _ := setup(t)
	other, err := New("dot", h.options)
	if err != nil {
		t.Fatal(err)
	}
	raw := request(t, now, "same", "alarm.create", map[string]any{"at": now.Add(time.Hour)})
	var wg sync.WaitGroup
	errs := make(chan error, 2)
	for _, handler := range []*Handler{h, other} {
		wg.Go(func() { _, err := handler.Execute(context.Background(), raw); errs <- err })
	}
	wg.Wait()
	close(errs)
	for err := range errs {
		if err != nil {
			t.Fatal(err)
		}
	}
	if len(config.Get().Alarms.List) != 1 {
		t.Fatal("two handler instances duplicated the alarm")
	}
}

func TestNativeUncertainCommitCannotReturnSuccess(t *testing.T) {
	h, path, now, _ := setup(t)
	dir := filepath.Dir(path)
	if err := os.Chmod(dir, 0o300); err != nil {
		t.Fatal(err)
	}
	defer os.Chmod(dir, 0o700)
	if f, err := os.Open(dir); err == nil {
		f.Close()
		t.Skip("directory readable despite permissions")
	}
	receipt, err := h.Execute(context.Background(), request(t, now, "a", "alarm.create", map[string]any{"at": now.Add(time.Hour)}))
	if !errors.Is(err, config.ErrDurabilityUncertain) || receipt.Status != "" {
		t.Fatalf("uncertain save leaked success: %+v %v", receipt, err)
	}
	if err := os.Chmod(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	resolved, err := h.Receipt(context.Background(), "a")
	if err != nil || resolved == nil || resolved.Status != "accepted" || len(config.Get().Alarms.List) != 1 {
		t.Fatalf("could not resolve receipt: %+v %v", resolved, err)
	}
}
