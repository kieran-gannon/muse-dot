package wakeword

import "os"

// /run is volatile. Without a marker the saved preferences apply.
func MuseLive() bool {
	_, err := os.Stat("/run/muse-live.enabled")
	return err == nil
}
