package config

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
)

func TestRootDotDurableFailureDoesNotLeakIntoLaterSave(t *testing.T) {
	path := filepath.Join(t.TempDir(), "state.json")
	st, _ := Load(path)
	unblock := failWrites(t, path)
	err := st.UpdateDurable(func(c *Config) error {
		c.RootDot = []byte(`{"receipt":"accepted"}`)
		c.Alarms.List = append(c.Alarms.List, Alarm{ID: "ghost", On: true})
		return nil
	})
	if err == nil {
		t.Fatal("failed write reported success")
	}
	if len(st.Get().RootDot) > 0 || len(st.Get().Alarms.List) > 0 {
		t.Fatal("failed changes leaked into memory")
	}
	unblock()
	if err := st.Set().NoneChosen(true); err != nil {
		t.Fatal(err)
	}
	again, _ := Load(path)
	if len(again.Get().Alarms.List) > 0 || len(again.Get().RootDot) > 0 {
		t.Fatal("unrelated save persisted failed command")
	}
}

func TestRootDotDirectorySyncFailureIsUncertainAndRetryFlushes(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "state.json")
	st, _ := Load(path)
	if err := os.Chmod(dir, 0o300); err != nil {
		t.Fatal(err)
	}
	defer os.Chmod(dir, 0o700)
	if f, err := os.Open(dir); err == nil {
		f.Close()
		t.Skip("directory readable despite permissions")
	}
	err := st.UpdateDurable(func(c *Config) error { c.RootDot = []byte(`{"receipt":"accepted"}`); return nil })
	if !errors.Is(err, ErrDurabilityUncertain) {
		t.Fatalf("wanted uncertain, got %v", err)
	}
	if len(st.Get().RootDot) == 0 {
		t.Fatal("renamed state was rolled back in memory")
	}
	if err := os.Chmod(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := st.UpdateDurable(func(*Config) error { return nil }); err != nil {
		t.Fatal(err)
	}
	again, err := Load(path)
	var got map[string]string
	if err == nil {
		err = json.Unmarshal(again.Get().RootDot, &got)
	}
	if err != nil || got["receipt"] != "accepted" {
		t.Fatalf("retry did not preserve receipt: %v", err)
	}
}

func TestRootDotGetCopiesRawLedger(t *testing.T) {
	st, _ := Load(filepath.Join(t.TempDir(), "state.json"))
	if err := st.UpdateDurable(func(c *Config) error { c.RootDot = []byte(`{"ok":true}`); return nil }); err != nil {
		t.Fatal(err)
	}
	c := st.Get()
	c.RootDot[0] = 'x'
	if st.Get().RootDot[0] != '{' {
		t.Fatal("Get shared mutable receipt bytes")
	}
}
