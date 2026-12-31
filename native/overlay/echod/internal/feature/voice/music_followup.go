package voice

import "github.com/HuskerMinion/techo5/echod/internal/feature/media"

// Playing stays true while a voice turn temporarily suspends the music. Audible
// would become false during that pause and allow the next microphone to open.
var followUpMusicPlaying = func() bool {
	playing, _ := media.Get().Playing()
	return playing
}
