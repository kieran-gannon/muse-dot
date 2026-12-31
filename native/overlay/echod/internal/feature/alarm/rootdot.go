package alarm

import (
	"github.com/HuskerMinion/techo5/echod/internal/config"
)

// RootDotCommit holds the scheduler's edit gate while the adapter commits an
// alarm and its receipt. The callback must only inspect/mutate the supplied
// config: it must not call config.Get or other alarm methods under this lock.
// Ringing IDs are captured under mu so cancellation can explicitly refuse an
// in-progress ring rather than stopping an unrelated folded alarm.
func (a *Alarms) RootDotCommit(change func(*config.Config, map[string]bool) error) error {
	a.editMu.Lock()
	a.mu.Lock()
	ringing := map[string]bool{}
	if a.ringing != nil {
		ringing[a.ringing.Key] = true
		for _, f := range a.ringing.folded {
			ringing[f.key] = true
		}
	}
	a.mu.Unlock()
	err := config.UpdateDurable(func(c *config.Config) error { return change(c, ringing) })
	a.editMu.Unlock()
	if config.DurableInstalled(err) {
		a.allOn.Set(!config.Get().Alarms.AllOff)
		a.poke()
		a.Changed.Emit(struct{}{})
	}
	return err
}
