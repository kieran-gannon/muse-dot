package config

import (
	"errors"
	"fmt"
)

// ErrDurabilityUncertain means rename installed the new state but the directory
// could not be synced. Callers must not acknowledge success; retry the same ID.
var ErrDurabilityUncertain = errors.New("config: durability uncertain")

// DurableInstalled says a failed save nevertheless installed the new state.
func DurableInstalled(err error) bool { return err == nil || errors.Is(err, ErrDurabilityUncertain) }

// UpdateDurable commits related schedule/receipt changes as one document. Unlike
// UpdateChecked, no failure is reported as success. A retry rewrites and flushes
// the current document even when its receipt already exists.
func UpdateDurable(change func(*Config) error) error { return store().UpdateDurable(change) }

func (st *Store) UpdateDurable(change func(*Config) error) error {
	st.mu.Lock()
	defer st.mu.Unlock()
	before := deepCopy(st.c)
	if err := change(&st.c); err != nil {
		st.c = before
		return err
	}
	err := st.write()
	if err == nil {
		return nil
	}
	var installed afterRename
	if errors.As(err, &installed) {
		return fmt.Errorf("%w: %v", ErrDurabilityUncertain, err)
	}
	st.c = before
	return err
}
