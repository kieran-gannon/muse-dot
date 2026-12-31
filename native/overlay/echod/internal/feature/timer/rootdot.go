package timer

import (
	"errors"
	"slices"
	"time"

	"github.com/HuskerMinion/techo5/echod/internal/config"
)

// RootDotCommit saves schedules and receipts together before publishing new
// timers to the running countdown. Unchanged timers keep their monotonic anchor.
// saveMu is also used by native saves, which snapshot only after taking it.
func (t *Timers) RootDotCommit(change func(*config.Config) error) error {
	t.saveMu.Lock()
	t.mu.Lock()
	if !t.restoreStarted {
		t.mu.Unlock()
		t.saveMu.Unlock()
		return errors.New("rootdot: native timers must be restored before commands")
	}
	now := time.Now()
	before := t.saved(now)
	var after []config.LocalTimer
	err := config.UpdateDurable(func(c *config.Config) error {
		c.Timers.Local = slices.Clone(before)
		if err := change(c); err != nil {
			return err
		}
		after = slices.Clone(c.Timers.Local)
		return nil
	})
	if config.DurableInstalled(err) {
		for id, held := range t.held {
			if held.local && !slices.ContainsFunc(after, func(v config.LocalTimer) bool { return v.ID == id }) {
				delete(t.held, id)
			}
		}
		waiting := make([]config.LocalTimer, 0)
		for _, item := range after {
			old := slices.IndexFunc(before, func(v config.LocalTimer) bool { return v.ID == item.ID })
			if _, held := t.held[item.ID]; held && old >= 0 && before[old] == item {
				continue
			}
			if !clockSet(now) {
				waiting = append(waiting, item)
				continue
			}
			held := &timer{name: item.Name, total: item.Total, left: item.Left, at: now, local: true}
			if !item.Finish.IsZero() {
				held.left, held.active = item.Finish.Sub(now), true
			}
			t.held[item.ID] = held
		}
		t.waiting = waiting
	}
	t.mu.Unlock()
	t.saveMu.Unlock()
	if config.DurableInstalled(err) {
		select {
		case t.woke <- struct{}{}:
		default:
		}
		t.show()
		t.publish()
		t.Changed.Emit(struct{}{})
	}
	return err
}
